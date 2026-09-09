"""Indexed accounting reads; this module never imports or invokes replay."""

from sqlalchemy import case, func, select, tuple_
from sqlalchemy.exc import OperationalError

from ...accounts.types import Account, Portfolio
from ...errors import NotFound, NumericRangeError
from ...journal.normalization import json_text
from ..transaction import require_transaction
from .codec import read_posting
from .core_models import AccountRow, PortfolioRow, PostingRow, TransactionRow
from .journal_read import read_transactions
from .query_expressions import effective, last_posted, membership, page_bounds
from ...validation import calendar_date, integer
from ...queries.results import AccountActivity, BatchLookup, JournalRow, LotRecord, Page, Position, RootState
from . import journal_queries, lot_queries
from . import control_queries
from .reference_queries import validate_references
from .control_models import ReservationRow
from .reservation_read import active_reservations, read_reservation
from ...queries.contracts import Availability, AvailabilityRequest


class SQLiteQueries:
    def __init__(self, connection):
        self._connection = connection

    def _lookup(self, identities, rows, key):
        found = {getattr(row, key): row for row in rows}
        return BatchLookup(found, tuple(value for value in dict.fromkeys(identities) if value not in found))

    def list_portfolios(self, *, portfolio_ids=None, include_archived=True, limit=100, offset=0):
        require_transaction(self._connection)
        statement = select(PortfolioRow.__table__)
        if portfolio_ids is not None:
            statement = statement.where(membership(PortfolioRow.portfolio_id, portfolio_ids))
        if not include_archived:
            statement = statement.where(PortfolioRow.status == "ACTIVE")
        page_bounds(limit, offset)
        total = self._connection.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self._connection.execute(statement.order_by(PortfolioRow.code, PortfolioRow.portfolio_id).limit(limit).offset(offset)).mappings()
        return Page(tuple(Portfolio(row["portfolio_id"], row["code"], row["currency"], row["minor_unit"],
                                    row["status"], row["created_at"]) for row in rows), total, limit, offset)

    def _account_statement(self, portfolio_id, account_ids=None):
        statement = select(AccountRow.__table__, PortfolioRow.currency).join(
            PortfolioRow, AccountRow.portfolio_id == PortfolioRow.portfolio_id,
        ).where(AccountRow.portfolio_id == portfolio_id)
        return statement if account_ids is None else statement.where(membership(AccountRow.account_id, account_ids))

    def get_accounts(self, portfolio_id, account_ids):
        require_transaction(self._connection)
        account_ids = tuple(account_ids)
        rows = self._connection.execute(self._account_statement(portfolio_id, account_ids)).mappings()
        return self._lookup(account_ids, tuple(Account(**row) for row in rows), "account_id")

    def list_accounts(self, portfolio_id, *, category=None, code=None, limit=100, offset=0):
        require_transaction(self._connection)
        page_bounds(limit, offset)
        statement = self._account_statement(portfolio_id)
        if category is not None:
            statement = statement.where(AccountRow.category == category)
        if code is not None:
            statement = statement.where(AccountRow.code == code)
        total = self._connection.scalar(select(func.count()).select_from(statement.subquery()))
        rows = self._connection.execute(statement.order_by(AccountRow.code, AccountRow.account_id).limit(limit).offset(offset)).mappings()
        return Page(tuple(Account(**row) for row in rows), total, limit, offset)

    def get_transactions(self, portfolio_id, transaction_ids):
        require_transaction(self._connection)
        transaction_ids = tuple(transaction_ids)
        return self._lookup(transaction_ids, read_transactions(self._connection, portfolio_id, transaction_ids), "transaction_id")

    def get_transaction(self, portfolio_id, transaction_id):
        result = self.get_transactions(portfolio_id, (transaction_id,))
        if result.missing:
            raise NotFound("transaction does not exist in portfolio", transaction_id=transaction_id)
        return result.items[transaction_id]

    def get_postings(self, portfolio_id, posting_ids):
        require_transaction(self._connection)
        posting_ids = tuple(posting_ids)
        rows = self._connection.execute(select(PostingRow.__table__).where(
            PostingRow.portfolio_id == portfolio_id, membership(PostingRow.posting_id, posting_ids),
        )).mappings()
        return self._lookup(posting_ids, tuple(read_posting(row) for row in rows), "posting_id")

    def get_current_transactions(self, portfolio_id, root_transaction_ids):
        require_transaction(self._connection)
        root_transaction_ids = tuple(root_transaction_ids)
        table = TransactionRow.__table__
        roots = tuple(self._connection.scalars(select(table.c.transaction_id).where(
            table.c.portfolio_id == portfolio_id, table.c.transaction_id == table.c.root_transaction_id,
            membership(table.c.transaction_id, root_transaction_ids),
        )))
        ids = tuple(self._connection.scalars(select(table.c.transaction_id).where(
            table.c.portfolio_id == portfolio_id, membership(table.c.root_transaction_id, roots), effective(table),
        )))
        current = {row.root_transaction_id: row for row in read_transactions(self._connection, portfolio_id, ids)}
        return self._lookup(root_transaction_ids, tuple(RootState(root, "ACTIVE" if root in current else "REVERSED",
                                                                  current.get(root)) for root in roots), "root_transaction_id")

    def list_journal(self, portfolio_id=None, *, portfolio_ids=None, include_reversed=False, root_transaction_ids=None,
                     transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                     date_from=None, date_to=None, limit=100, offset=0):
        require_transaction(self._connection)
        scope = journal_queries.portfolio_scope(portfolio_id, portfolio_ids)
        return journal_queries.list_journal(self._connection, scope, include_reversed=include_reversed,
            root_transaction_ids=root_transaction_ids, transaction_ids=transaction_ids, account_ids=account_ids,
            instrument_codes=instrument_codes, event_codes=event_codes, date_from=date_from, date_to=date_to,
            limit=limit, offset=offset)

    def journal_summary(self, portfolio_id=None, *, portfolio_ids=None, include_reversed=False, root_transaction_ids=None,
                        transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                        date_from=None, date_to=None):
        require_transaction(self._connection)
        scope = journal_queries.portfolio_scope(portfolio_id, portfolio_ids)
        return journal_queries.journal_summary(self._connection, scope, include_reversed=include_reversed,
            root_transaction_ids=root_transaction_ids, transaction_ids=transaction_ids, account_ids=account_ids,
            instrument_codes=instrument_codes, event_codes=event_codes, date_from=date_from, date_to=date_to)

    def list_history(self, portfolio_id, root_transaction_id, *, limit=100, offset=0):
        require_transaction(self._connection)
        page_bounds(limit, offset)
        root = self.get_transaction(portfolio_id, root_transaction_id)
        if root.root_transaction_id != root_transaction_id:
            raise NotFound("identity does not identify a root transaction")
        table = TransactionRow.__table__
        statement = select(table.c.transaction_id).where(table.c.portfolio_id == portfolio_id,
                                                        table.c.root_transaction_id == root_transaction_id)
        total = self._connection.scalar(select(func.count()).select_from(statement.subquery()))
        ids = tuple(self._connection.scalars(statement.order_by(table.c.record_order).limit(limit).offset(offset)))
        return Page(read_transactions(self._connection, portfolio_id, ids), total, limit, offset)

    def has_history(self, portfolio_id, *, include_reservations=False, include_audit=False):
        require_transaction(self._connection)
        from .control_models import AuditRow, ReservationRow
        models = [TransactionRow]
        if include_reservations:
            models.append(ReservationRow)
        if include_audit:
            models.append(AuditRow)
        return any(self._connection.execute(select(model.portfolio_id).where(model.portfolio_id == portfolio_id).limit(1)).first()
                   is not None for model in models)

    def account_balances(self, portfolio_id, *, account_ids=None, as_of=None):
        require_transaction(self._connection)
        balances = {row["account_id"]: 0 for row in self._connection.execute(
            self._account_statement(portfolio_id, account_ids),
        ).mappings()}
        table = TransactionRow.__table__
        legs = select(PostingRow.account_id, PostingRow.amount_minor).join(
            table, PostingRow.transaction_id == table.c.transaction_id,
        ).where(PostingRow.portfolio_id == portfolio_id)
        if account_ids is not None:
            legs = legs.where(membership(PostingRow.account_id, balances.keys()))
        if as_of is not None:
            legs = legs.where(table.c.business_date <= calendar_date(as_of), effective(table))
        source = legs.subquery()
        try:
            totals = dict(self._connection.execute(select(source.c.account_id, func.sum(source.c.amount_minor)).group_by(
                source.c.account_id,
            )).all())
        except OperationalError as exc:
            if "integer overflow" not in str(exc.orig):
                raise
            # Gross physical history may exceed int64 while its net is valid.
            # Exact streaming accumulation handles cancellation without replay.
            totals = {}
            for account, amount in self._connection.execute(legs):
                totals[account] = totals.get(account, 0) + amount
        balances.update({account: integer(amount, "account balance") for account, amount in totals.items()})
        return balances

    def state_token(self, portfolio_id):
        """Opaque snapshot identity for caller-owned business preview workflows."""
        from hashlib import sha256
        from .control_models import StoreStateRow
        require_transaction(self._connection)
        portfolio = self._connection.scalar(select(PortfolioRow.state_token).where(PortfolioRow.portfolio_id == portfolio_id))
        if portfolio is None:
            raise NotFound('portfolio does not exist', portfolio_id=portfolio_id)
        state = self._connection.execute(select(StoreStateRow.store_epoch, StoreStateRow.engine_version)).one()
        return sha256(json_text((portfolio_id, portfolio, *state)).encode()).hexdigest()

    def max_sequence(self, portfolio_id):
        require_transaction(self._connection)
        return self._connection.scalar(select(func.coalesce(func.max(TransactionRow.sequence), 0)).where(
            TransactionRow.portfolio_id == portfolio_id,
        ))

    def find_sources(self, portfolio_id, sources):
        require_transaction(self._connection)
        sources = tuple(dict.fromkeys(sources))
        members = func.json_each(json_text([(item.namespace, item.key) for item in sources])).table_valued("value")
        pairs = select(func.json_extract(members.c.value, "$[0]"), func.json_extract(members.c.value, "$[1]"))
        identities = tuple(self._connection.scalars(select(TransactionRow.transaction_id).where(
            TransactionRow.portfolio_id == portfolio_id, TransactionRow.transaction_id == TransactionRow.root_transaction_id,
            (tuple_(TransactionRow.source_namespace, TransactionRow.source_key).in_(pairs)
             | tuple_(TransactionRow.legacy_source_namespace, TransactionRow.legacy_source_key).in_(pairs)),
        )))
        rows = read_transactions(self._connection, portfolio_id, identities)
        found = {source: row for row in rows for source in (row.source, row.legacy_source)
                 if source is not None and source in sources}
        return BatchLookup(found, tuple(item for item in sources if item not in found))

    def account_activity(self, portfolio_id, *, account_ids=None, date_from=None, date_to=None,
                         transaction_ids=None, current_only=True):
        require_transaction(self._connection)
        accounts = self._account_statement(portfolio_id, account_ids)
        balances = {row["account_id"]: AccountActivity(row["account_id"], 0, 0, 0)
                    for row in self._connection.execute(accounts).mappings()}
        table = TransactionRow.__table__
        statement = select(
            PostingRow.account_id,
            func.sum(case((PostingRow.amount_minor > 0, PostingRow.amount_minor), else_=0)),
            func.sum(case((PostingRow.amount_minor < 0, -PostingRow.amount_minor), else_=0)),
            func.sum(PostingRow.amount_minor),
            func.count(),
        ).join(table, PostingRow.transaction_id == table.c.transaction_id).where(PostingRow.portfolio_id == portfolio_id)
        if account_ids is not None:
            statement = statement.where(membership(PostingRow.account_id, balances.keys()))
        if current_only:
            statement = statement.where(effective(table))
        if transaction_ids is not None:
            statement = statement.where(membership(table.c.transaction_id, transaction_ids))
        if date_from is not None:
            statement = statement.where(table.c.business_date >= calendar_date(date_from))
        if date_to is not None:
            statement = statement.where(table.c.business_date <= calendar_date(date_to))
        try:
            for account, debit, credit, net, posting_count in self._connection.execute(statement.group_by(PostingRow.account_id)):
                balances[account] = AccountActivity(account, integer(debit, "debit"), integer(credit, "credit"), integer(net, "net"), posting_count)
        except OperationalError as exc:
            if "integer overflow" in str(exc.orig):
                raise NumericRangeError("account aggregate exceeds the supported integer range") from exc
            raise
        return tuple(balances.values())

    def list_lots(self, portfolio_id, *, account_ids=None, instrument_codes=None, include_closed=False, limit=100, offset=0):
        require_transaction(self._connection)
        return lot_queries.list_lots(self._connection, portfolio_id, account_ids=account_ids,
                                     instrument_codes=instrument_codes, include_closed=include_closed, limit=limit, offset=offset)

    def get_lots(self, portfolio_id, lot_ids):
        require_transaction(self._connection)
        lot_ids = tuple(dict.fromkeys(lot_ids))
        current = {lot.lot_id: LotRecord(lot.lot_id, "CURRENT" if lot.quantity else "FULLY_CONSUMED", lot, None)
                   for lot in lot_queries.all_lots(self._connection, portfolio_id, lot_ids=lot_ids, include_closed=True)}
        inactive = tuple(identity for identity in lot_ids if identity not in current)
        if inactive:
            rows = self._connection.execute(select(PostingRow.__table__).join(
                TransactionRow, PostingRow.transaction_id == TransactionRow.transaction_id,
            ).where(PostingRow.portfolio_id == portfolio_id, membership(PostingRow.lot_id, inactive)).order_by(
                TransactionRow.record_order,
            )).mappings()
            for row in rows:
                current[row["lot_id"]] = LotRecord(row["lot_id"], "INACTIVE", None, read_posting(row))
        return BatchLookup(current, tuple(identity for identity in lot_ids if identity not in current))

    def positions(self, portfolio_id, *, account_ids=None, instrument_codes=None):
        require_transaction(self._connection)
        grouped = {}
        for lot in lot_queries.all_lots(self._connection, portfolio_id, account_ids=account_ids, instrument_codes=instrument_codes):
            values = grouped.setdefault((lot.account_id, lot.instrument_code), [0] * 6)
            for index, value in enumerate((lot.quantity, max(lot.quantity, 0), min(lot.quantity, 0),
                                           lot.amount_minor, lot.fee_minor, lot.cost_minor)):
                values[index] += value
        return tuple(Position(account, instrument, *(integer(value, "position aggregate") for value in values))
                     for (account, instrument), values in sorted(grouped.items()))

    def consumptions(self, portfolio_id, *, closing_transaction_ids=None, closing_root_transaction_ids=None,
                     opening_transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                     date_from=None, date_to=None, limit=100, offset=0):
        require_transaction(self._connection)
        return lot_queries.consumptions(self._connection, portfolio_id, closing_transaction_ids=closing_transaction_ids,
            closing_root_transaction_ids=closing_root_transaction_ids, opening_transaction_ids=opening_transaction_ids,
            account_ids=account_ids, instrument_codes=instrument_codes, event_codes=event_codes,
            date_from=date_from, date_to=date_to, limit=limit, offset=offset)

    def list_reservations(self, portfolio_id, *, reservation_ids=None, account_ids=None, statuses=None,
                          instrument_codes=None, limit=100, offset=0):
        require_transaction(self._connection)
        return control_queries.list_reservations(self._connection, portfolio_id, reservation_ids=reservation_ids,
            account_ids=account_ids, statuses=statuses, instrument_codes=instrument_codes, limit=limit, offset=offset)

    def consumption_totals(self, portfolio_id, *, closing_transaction_ids=None, closing_root_transaction_ids=None,
                           opening_transaction_ids=None, account_ids=None, instrument_codes=None, event_codes=None,
                           date_from=None, date_to=None):
        require_transaction(self._connection)
        return lot_queries.consumption_totals(self._connection, portfolio_id,
            closing_transaction_ids=closing_transaction_ids, closing_root_transaction_ids=closing_root_transaction_ids,
            opening_transaction_ids=opening_transaction_ids, account_ids=account_ids, instrument_codes=instrument_codes,
            event_codes=event_codes, date_from=date_from, date_to=date_to)

    def consumption_totals_by_transaction(self, portfolio_id, transaction_ids):
        require_transaction(self._connection)
        transactions = self.get_transactions(portfolio_id, tuple(transaction_ids))
        totals = lot_queries.consumption_totals(self._connection, portfolio_id, by_transaction=True,
                                               closing_transaction_ids=tuple(transactions.items))
        from ...queries.results import ConsumptionTotals
        return BatchLookup({key: totals.get(key, ConsumptionTotals(0, 0, 0, 0, 0, 0, 0))
                            for key in transactions.items}, transactions.missing)

    def get_reservations(self, portfolio_id, reservation_ids):
        require_transaction(self._connection)
        reservation_ids = tuple(dict.fromkeys(reservation_ids))
        rows = self._connection.execute(select(ReservationRow.__table__).where(
            ReservationRow.portfolio_id == portfolio_id, membership(ReservationRow.reservation_id, reservation_ids),
        )).mappings()
        return self._lookup(reservation_ids, tuple(read_reservation(row) for row in rows), "reservation_id")

    def find_reservation_sources(self, portfolio_id, sources):
        require_transaction(self._connection)
        return control_queries.find_reservation_sources(self._connection, portfolio_id, sources)

    def availability(self, portfolio_id, requests):
        require_transaction(self._connection)
        requests = tuple(dict.fromkeys(requests))
        account_ids = tuple(dict.fromkeys(item.account_id for item in requests))
        balances = self.account_balances(portfolio_id, account_ids=account_ids)
        quantity_accounts = tuple(dict.fromkeys(item.account_id for item in requests if item.instrument_code is not None))
        positions = ({(item.account_id, item.instrument_code): item for item in self.positions(portfolio_id, account_ids=quantity_accounts)}
                     if quantity_accounts else {})
        amounts, quantities = {}, {}
        for reservation in active_reservations(self._connection, portfolio_id):
            if reservation.kind == "AMOUNT":
                amounts[reservation.account_id] = amounts.get(reservation.account_id, 0) + reservation.amount_minor
            else:
                key = reservation.account_id, reservation.instrument_code
                quantities[key] = quantities.get(key, 0) + reservation.quantity
        results, missing = {}, []
        for request in requests:
            if request.account_id not in balances:
                missing.append(request)
                continue
            position = positions.get((request.account_id, request.instrument_code))
            net = position.net_quantity if position else 0
            positive = position.positive_open_quantity if position else 0
            balance = balances[request.account_id]
            amount = integer(amounts.get(request.account_id, 0), "reserved amount")
            quantity = integer(quantities.get((request.account_id, request.instrument_code), 0), "reserved quantity")
            results[request] = Availability(request.account_id, request.instrument_code, balance, net, positive, amount,
                quantity, integer(balance-amount, "available amount"), integer(net-quantity, "available quantity"))
        return BatchLookup(results, tuple(missing))

    def list_audit(self, portfolio_id, *, entity_kind=None, entity_ids=None, command=None, include_imported=False, limit=100, offset=0):
        require_transaction(self._connection)
        return control_queries.list_audit(self._connection, portfolio_id, entity_kind=entity_kind, entity_ids=entity_ids,
                                         command=command, include_imported=include_imported, limit=limit, offset=offset)

    def validate_references(self, references):
        require_transaction(self._connection)
        return validate_references(self._connection, references)
