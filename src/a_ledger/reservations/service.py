"""Admission and whole-reservation settlement on the caller's transaction."""

from dataclasses import asdict, replace
import json

from ..errors import CorruptHistory, InvalidInput, NotFound, ReservationConflict, ScopeMismatch, SourceConflict
from ..journal.normalization import digest
from ..domain.projection import AccountingProjection
from ..domain.journal import CommandKey, SourceIdentity
from ..queries.interface import Queries
from ..storage.transaction import require_transaction
from ..storage.sqlite.base import identity, now
from ..storage.sqlite.reservation_repository import reservation_operation
from ..storage.sqlite.lot_queries import all_lots
from ..storage.sqlite.receipts import audit, find, save
from ..storage.sqlite.reservation_read import active_reservations
from ..validation import identifier, integer
from .rules import validate_coverage
from .types import ReservationRecord


def result_from_receipt(row):
    try:
        data = json.loads(row["result_json"])
        return ReservationRecord(**{**data, "source": SourceIdentity(**data["source"])})
    except (ValueError, TypeError, KeyError) as exc:
        raise CorruptHistory("invalid stored reservation receipt") from exc


class Reservations:
    def __init__(self, connection, queries: Queries):
        self._connection = connection
        self._queries = queries

    def _portfolio(self, store, portfolio_id):
        row = store.accounts.portfolio(portfolio_id)
        if row is None:
            raise NotFound("portfolio does not exist", portfolio_id=portfolio_id)
        return row

    def _payload(self, operation_name, portfolio_id, command, **values):
        identifier(portfolio_id, "portfolio identity")
        if not isinstance(command, CommandKey):
            raise InvalidInput("reservation operation requires a command identity")
        return {"format": 1, "capability": "reservations", "operation": operation_name,
                "portfolio_id": portfolio_id, "command": asdict(command), **values}

    def reserve_amount(self, *, portfolio_id, account_id, amount_minor, source, command,
                       supplemental_availability_minor=0):
        integer(amount_minor, "reservation amount", minimum=1)
        integer(supplemental_availability_minor, "supplemental availability", minimum=0)
        return self._reserve(portfolio_id, account_id, source, command, "AMOUNT", amount_minor=amount_minor,
                             supplemental_availability_minor=supplemental_availability_minor)

    def reserve_quantity(self, *, portfolio_id, account_id, instrument_code, quantity, source, command, eligible_lot_ids=None):
        integer(quantity, "reservation quantity", minimum=1)
        identifier(instrument_code, "instrument identity")
        eligible = None if eligible_lot_ids is None else tuple(sorted(set(eligible_lot_ids)))
        if eligible is not None:
            for lot_id in eligible:
                identifier(lot_id, "eligible lot identity")
        return self._reserve(portfolio_id, account_id, source, command, "QUANTITY",
                             quantity=quantity, instrument_code=instrument_code, eligible_lot_ids=eligible)

    def _reserve(self, portfolio_id, account_id, source, command, kind, *, amount_minor=None,
                 supplemental_availability_minor=0, quantity=None, instrument_code=None, eligible_lot_ids=None):
        identifier(account_id, "account identity")
        if not isinstance(source, SourceIdentity):
            raise InvalidInput("reservation requires a source identity")
        inputs = dict(account_id=account_id, source=asdict(source), kind=kind, amount_minor=amount_minor,
                      supplemental_availability_minor=supplemental_availability_minor, quantity=quantity,
                      instrument_code=instrument_code, eligible_lot_ids=eligible_lot_ids)
        payload = self._payload("RESERVE", portfolio_id, command, **inputs)
        with reservation_operation(self._connection) as store:
            receipt = find(self._connection, portfolio_id, command, request_digest=digest(payload), capability="reservations")
            if receipt is not None:
                return result_from_receipt(receipt)
            portfolio = self._portfolio(store, portfolio_id)
            existing = store.find_source(portfolio_id, source)
            if existing is not None:
                if existing[1] != digest(inputs):
                    raise SourceConflict("reservation source already has different authorization inputs")
                result = existing[0]
            else:
                if portfolio.status != "ACTIVE":
                    raise InvalidInput("archived portfolio cannot admit reservations")
                account = store.accounts.account(account_id)
                if account is None or account.portfolio_id != portfolio_id:
                    raise ScopeMismatch("reservation account does not belong to portfolio")
                active = active_reservations(self._connection, portfolio_id)
                if kind == "AMOUNT":
                    reserved = sum(item.amount_minor for item in active if item.account_id == account_id and item.kind == kind)
                    balance = self._queries.account_balances(portfolio_id, account_ids=(account_id,))[account_id]
                    available = balance + supplemental_availability_minor - reserved
                    requested = amount_minor
                else:
                    reserved = sum(item.quantity for item in active if item.account_id == account_id
                                   and item.kind == kind and item.instrument_code == instrument_code)
                    lots = all_lots(self._connection, portfolio_id, account_ids=(account_id,),
                                    instrument_codes=(instrument_code,), lot_ids=eligible_lot_ids)
                    available = sum(item.quantity for item in lots) - reserved
                    requested = quantity
                if available < requested:
                    raise ReservationConflict("reservation exceeds available amount or signed quantity",
                                              account_id=account_id, available=available, requested=requested)
                result = ReservationRecord(
                    reservation_id=identity(), portfolio_id=portfolio_id, account_id=account_id, kind=kind,
                    status="ACTIVE", source=source,
                    amount_minor=amount_minor, supplemental_availability_minor=supplemental_availability_minor,
                    instrument_code=instrument_code, quantity=quantity, created_at=now(), updated_at=now(),
                    consumed_amount_minor=None, consumed_quantity=None,
                )
                store.add(result, digest(inputs))
                audit(self._connection, portfolio_id, "RESERVATION_CREATED", "RESERVATION", result.reservation_id,
                      command, asdict(result))
            save(self._connection, portfolio_id, command, "reservations", payload, asdict(result))
            return result

    def consume(self, *, portfolio_id, reservation_id, command, consumed_amount_minor=None, consumed_quantity=None):
        for name, value in (("consumed amount", consumed_amount_minor), ("consumed quantity", consumed_quantity)):
            if value is not None:
                integer(value, name, minimum=0)
        return self._settle(portfolio_id, reservation_id, command, "CONSUMED", consumed_amount_minor, consumed_quantity, "")

    def release(self, *, portfolio_id, reservation_id, command, reason):
        if not isinstance(reason, str):
            raise InvalidInput("release reason must be text")
        return self._settle(portfolio_id, reservation_id, command, "RELEASED", None, None, reason)

    def _settle(self, portfolio_id, reservation_id, command, status, amount, quantity, reason):
        identifier(reservation_id, "reservation identity")
        payload = self._payload(status, portfolio_id, command, reservation_id=reservation_id,
                                consumed_amount_minor=amount, consumed_quantity=quantity, reason=reason)
        with reservation_operation(self._connection) as store:
            receipt = find(self._connection, portfolio_id, command, request_digest=digest(payload), capability="reservations")
            if receipt is not None:
                return result_from_receipt(receipt)
            self._portfolio(store, portfolio_id)
            row = store.get(reservation_id)
            if row is None:
                raise NotFound("reservation does not exist", reservation_id=reservation_id)
            if row.portfolio_id != portfolio_id:
                raise ScopeMismatch("reservation belongs to another portfolio")
            if row.status != "ACTIVE":
                raise ReservationConflict("reservation is already terminal; use the original command for a retry")
            if status == "CONSUMED":
                if row.kind == "AMOUNT" and (amount is None or quantity is not None):
                    raise InvalidInput("amount reservation requires consumed_amount_minor only")
                if row.kind == "QUANTITY" and (quantity is None or amount is not None):
                    raise InvalidInput("quantity reservation requires consumed_quantity only")
            result = replace(row, status=status, consumed_amount_minor=amount, consumed_quantity=quantity, updated_at=now())
            store.settle(result)
            audit(self._connection, portfolio_id, "RESERVATION_" + status, "RESERVATION", reservation_id,
                  command, asdict(result), reason)
            save(self._connection, portfolio_id, command, "reservations", payload, asdict(result))
            return result

    def validate(self, portfolio_id):
        require_transaction(self._connection)
        projection = AccountingProjection(self._queries.account_balances(portfolio_id), (),
                                           all_lots(self._connection, portfolio_id), ())
        validate_coverage(active_reservations(self._connection, portfolio_id), projection)
