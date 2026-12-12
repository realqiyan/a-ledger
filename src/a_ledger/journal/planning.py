"""Resolve identities and correction effects before any journal mutation."""

from dataclasses import asdict, dataclass, replace
from uuid import NAMESPACE_URL, uuid5

from ..errors import IdentityConflict, InvalidInput, NotFound, ScopeMismatch, SourceConflict, TargetChanged
from ..domain.records import PostingRecord, TransactionRecord
from ..serialization import digest
from .state import to_replay
from ..domain.projection import ReplayTransaction
from .results import CreatedTransaction, ItemResult, PostingIdentity, PreviewEffect
from ..domain.journal import JournalBatch, Post, Replace, Reverse


@dataclass(frozen=True, slots=True)
class JournalPlan:
    appended: tuple[TransactionRecord, ...]
    source_digests: dict[str, str]
    effective: tuple[ReplayTransaction, ...]
    items: tuple[ItemResult, ...]
    effects: tuple[PreviewEffect, ...]


def resolve_lots(facts, portfolio_id, source, prior=None):
    postings = []
    for posting in facts.postings:
        policy = posting.lot
        if policy and policy.operation in {"OPEN", "NET"}:
            prior_id = (prior or {}).get(posting.posting_key)
            if prior_id and policy.lot_id and prior_id != policy.lot_id:
                raise IdentityConflict("correction cannot change stable lot identity", posting_key=posting.posting_key)
            lot_id = prior_id or policy.lot_id or str(uuid5(NAMESPACE_URL, "a-ledger:source-lot:" + digest(
                (portfolio_id, source.namespace, source.key, posting.posting_key),
            )))
            posting = replace(posting, lot=replace(policy, lot_id=lot_id))
        postings.append(posting)
    return replace(facts, postings=tuple(postings))


def posted_record(transaction_id, root_id, portfolio_id, source, facts, ordering_key,
                  new_id, recorded_at, *, replaces=None, reason=""):
    return TransactionRecord(
        transaction_id, portfolio_id, root_id, "POSTED", None, replaces, source,
        facts.event_code, facts.business_date, facts.occurred_at, facts.sequence, ordering_key,
        reason, recorded_at, tuple(PostingRecord(
            new_id(), portfolio_id, transaction_id, item.posting_key, ordinal, item.account_id,
            item.amount_minor, item.instrument_code, item.quantity_delta, item.price, item.lot, None,
        ) for ordinal, item in enumerate(facts.postings)),
    )


def reversal_record(original, new_id, recorded_at, reason):
    transaction_id = new_id()
    return replace(
        original, transaction_id=transaction_id, kind="REVERSAL",
        reverses_transaction_id=original.transaction_id, replaces_transaction_id=None,
        event_code="REVERSAL", reason=reason, recorded_at=recorded_at, legacy_source=None,
        postings=tuple(replace(
            item, posting_id=new_id(), transaction_id=transaction_id, amount_minor=-item.amount_minor,
            quantity_delta=-item.quantity_delta, lot=None, reverses_posting_id=item.posting_id,
        ) for item in original.postings),
    )


def created(record):
    return CreatedTransaction(record.transaction_id, record.kind, tuple(
        PostingIdentity(item.posting_key, item.ordinal, item.posting_id) for item in record.postings
    ))


def plan(batch: JournalBatch, snapshot, new_id, recorded_at: str) -> JournalPlan:
    effective = {item.transaction_id: item for item in snapshot.effective}
    all_records = {item.transaction_id: item for item in snapshot.transactions}
    sources = {(item.source.namespace, item.source.key): item for item in snapshot.transactions
               if item.transaction_id == item.root_transaction_id}
    for record in snapshot.transactions:
        if record.transaction_id == record.root_transaction_id and record.legacy_source:
            key = record.legacy_source.namespace, record.legacy_source.key
            if key in sources and sources[key].transaction_id != record.transaction_id:
                raise IdentityConflict("legacy source collides with another root")
            sources[key] = record
    known_ordering = {item.ordering_key for item in sources.values()}
    historical_lots = {}
    lot_owners = {}
    for record in snapshot.transactions:
        for posting in record.postings:
            if posting.lot and posting.lot.lot_id:
                historical_lots.setdefault(record.root_transaction_id, {})[posting.posting_key] = posting.lot.lot_id
                lot_owners[posting.lot.lot_id] = record.root_transaction_id, posting.posting_key
    touched_roots, appended, items, effects, source_digests = set(), [], [], [], {}
    for action in batch.actions:
        if isinstance(action, Post):
            original = sources.get((action.source.namespace, action.source.key))
            if original and original.history_note:
                raise SourceConflict("source retained with incomplete historical input; use current exact correction target",
                                     source=action.source, history_note=original.history_note)
            prior = ({item.posting_key: item.lot.lot_id for item in original.postings if item.lot and item.lot.lot_id}
                     if original else None)
            try:
                facts = resolve_lots(action.facts, batch.portfolio_id, action.source, prior)
            except IdentityConflict as exc:
                raise SourceConflict("source already records a different lot identity", source=action.source) from exc
            input_digest = digest(asdict(facts))
            if original:
                if (snapshot.source_digests | source_digests)[original.transaction_id] != input_digest:
                    raise SourceConflict("source already records different original facts", source=action.source)
                root_id = original.root_transaction_id
                additions = ()
                status = "SOURCE_ALREADY_RECORDED"
            else:
                if snapshot.status != "ACTIVE":
                    raise InvalidInput("archived portfolio cannot accept new facts")
                root_id = new_id()
                order = "source:" + digest((batch.portfolio_id, action.source.namespace, action.source.key))
                if order in known_ordering:
                    raise IdentityConflict("source ordering identity collides with an existing root")
                known_ordering.add(order)
                original = posted_record(root_id, root_id, batch.portfolio_id, action.source, facts,
                                         order, new_id, recorded_at)
                additions = (original,)
                sources[action.source.namespace, action.source.key] = original
                source_digests[root_id] = input_digest
                effective[root_id] = original
                status = "CREATED"
        else:
            target = all_records.get(action.target_transaction_id)
            if target is None:
                raise NotFound("target transaction does not exist in portfolio", transaction_id=action.target_transaction_id)
            if target.transaction_id not in effective or target.kind != "POSTED":
                raise TargetChanged("exact target is no longer effective", transaction_id=target.transaction_id)
            root_id = target.root_transaction_id
            original = all_records[root_id]
            reversal = reversal_record(target, new_id, recorded_at, action.reason)
            additions = (reversal,)
            del effective[target.transaction_id]
            if isinstance(action, Replace):
                facts = resolve_lots(action.facts, batch.portfolio_id, target.source, historical_lots.get(root_id))
                replacement = posted_record(new_id(), root_id, batch.portfolio_id, target.source, facts,
                                            target.ordering_key, new_id, recorded_at,
                                            replaces=target.transaction_id, reason=action.reason)
                additions += (replacement,)
                effective[replacement.transaction_id] = replacement
            status = "CREATED"
        if root_id in touched_roots:
            raise InvalidInput("a batch can act on each root or source only once", root_transaction_id=root_id)
        touched_roots.add(root_id)
        for record in additions:
            for posting in record.postings:
                if posting.account_id not in snapshot.account_ids:
                    raise ScopeMismatch("posting account does not belong to the portfolio", account_id=posting.account_id)
                if posting.lot and posting.lot.lot_id:
                    owner = record.root_transaction_id, posting.posting_key
                    if lot_owners.setdefault(posting.lot.lot_id, owner) != owner:
                        raise IdentityConflict("lot identity belongs to another historical posting")
        appended.extend(additions)
        items.append(ItemResult(action.item_key, status, root_id, original.transaction_id,
                                tuple(created(record) for record in additions)))
        effects.append(PreviewEffect(action.item_key, type(action).__name__.upper(),
                                     None if isinstance(action, Post) and additions else root_id, status))
    return JournalPlan(tuple(appended), source_digests,
                       tuple(to_replay(record, snapshot.currency) for record in effective.values()),
                       tuple(items), tuple(effects))
