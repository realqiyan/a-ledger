"""SQLite invariants that must survive accidental ORM entity mutation."""


def guard(name: str, table: str, condition: str, message: str, *, action: str = "INSERT") -> str:
    return (
        f"CREATE TRIGGER {name} BEFORE {action} ON {table} WHEN {condition} "
        f"BEGIN SELECT RAISE(ABORT, '{message}'); END"
    )


TRIGGERS = {
    f"{table}_{action.lower()}_immutable": guard(
        f"{table}_{action.lower()}_immutable", table, "1", f"{table} is immutable", action=action,
    )
    for table in ("ledger_journal_transactions", "ledger_postings", "ledger_command_receipts", "ledger_audit_events")
    for action in ("UPDATE", "DELETE")
}


def add(name, table, condition, message, *, action="INSERT"):
    TRIGGERS[name] = guard(name, table, condition, message, action=action)


add(
    "ledger_transaction_root_guard", "ledger_journal_transactions",
    "NEW.transaction_id<>NEW.root_transaction_id AND NOT EXISTS ("
    "SELECT 1 FROM ledger_journal_transactions r WHERE r.transaction_id=NEW.root_transaction_id "
    "AND r.root_transaction_id=r.transaction_id AND r.portfolio_id=NEW.portfolio_id "
    "AND r.kind='POSTED' AND r.ordering_key=NEW.ordering_key AND r.record_order<NEW.record_order)",
    "invalid root or historical ordering key",
)
add(
    "ledger_transaction_target_guard", "ledger_journal_transactions",
    "NEW.transaction_id<>NEW.root_transaction_id AND NOT EXISTS ("
    "SELECT 1 FROM ledger_journal_transactions t "
    "WHERE t.transaction_id=COALESCE(NEW.reverses_transaction_id,NEW.replaces_transaction_id) "
    "AND t.root_transaction_id=NEW.root_transaction_id AND t.portfolio_id=NEW.portfolio_id "
    "AND t.kind='POSTED' AND t.record_order<NEW.record_order)",
    "correction target must be a preceding POSTED in the same root",
)
add(
    "ledger_transaction_replacement_guard", "ledger_journal_transactions",
    "NEW.replaces_transaction_id IS NOT NULL AND NOT EXISTS ("
    "SELECT 1 FROM ledger_journal_transactions r WHERE r.reverses_transaction_id=NEW.replaces_transaction_id "
    "AND r.root_transaction_id=NEW.root_transaction_id AND r.portfolio_id=NEW.portfolio_id "
    "AND r.kind='REVERSAL' AND r.record_order<NEW.record_order)",
    "replacement requires a preceding reversal of its exact target",
)
add(
    "ledger_posting_reversal_guard", "ledger_postings",
    "EXISTS (SELECT 1 FROM ledger_journal_transactions t WHERE t.transaction_id=NEW.transaction_id "
    "AND t.kind='REVERSAL') AND NOT EXISTS ("
    "SELECT 1 FROM ledger_postings p JOIN ledger_journal_transactions t "
    "ON t.reverses_transaction_id=p.transaction_id WHERE t.transaction_id=NEW.transaction_id "
    "AND p.posting_id=NEW.reverses_posting_id AND p.portfolio_id=NEW.portfolio_id "
    "AND p.account_id=NEW.account_id AND p.posting_key=NEW.posting_key AND p.ordinal=NEW.ordinal "
    "AND p.amount_minor=-NEW.amount_minor AND p.quantity_delta=-NEW.quantity_delta "
    "AND p.instrument_code IS NEW.instrument_code AND p.price_scaled IS NEW.price_scaled "
    "AND p.price_scale IS NEW.price_scale)",
    "reversal posting must exactly negate its target posting",
)

POLICY_FIELDS = ("lot_operation", "lot_id", "fee_minor", "rounding", "fee_rounding", "fee_basis", "cost_includes_fee")
NO_POLICY = " AND ".join(f"NEW.{field} IS NULL" for field in POLICY_FIELDS)
HAS_POLICY = " AND ".join(f"NEW.{field} IS NOT NULL" for field in POLICY_FIELDS if field != "lot_id")
add(
    "ledger_posting_policy_guard", "ledger_postings",
    "NOT EXISTS (SELECT 1 FROM ledger_journal_transactions t WHERE t.transaction_id=NEW.transaction_id AND ("
    f"((t.kind='REVERSAL' OR length(t.history_note)>0 OR NEW.quantity_delta=0) AND {NO_POLICY} "
    "AND NEW.lot_selections_json='{\"format\":1,\"items\":[]}') OR "
    f"(t.kind='POSTED' AND t.history_note='' AND NEW.quantity_delta<>0 AND {HAS_POLICY} "
    "AND ((NEW.lot_operation IN ('OPEN','NET') AND NEW.lot_id IS NOT NULL AND length(NEW.lot_id)>0) "
    "OR (NEW.lot_operation='CLOSE' AND NEW.lot_id IS NULL))))) "
    "OR (NEW.reverses_posting_id IS NOT NULL AND EXISTS ("
    "SELECT 1 FROM ledger_journal_transactions t WHERE t.transaction_id=NEW.transaction_id AND t.kind='POSTED'))",
    "posting kind and lot policy fields disagree",
)
add(
    "ledger_posting_lot_owner_guard", "ledger_postings",
    "NEW.lot_id IS NOT NULL AND EXISTS (SELECT 1 FROM ledger_postings p "
    "JOIN ledger_journal_transactions old_t ON old_t.transaction_id=p.transaction_id "
    "JOIN ledger_journal_transactions new_t ON new_t.transaction_id=NEW.transaction_id "
    "WHERE p.lot_id=NEW.lot_id AND (old_t.root_transaction_id<>new_t.root_transaction_id "
    "OR p.posting_key<>NEW.posting_key OR p.portfolio_id<>NEW.portfolio_id))",
    "lot identity belongs to another logical posting",
)
add(
    "ledger_posting_stable_lot_guard", "ledger_postings",
    "NEW.lot_id IS NOT NULL AND EXISTS (SELECT 1 FROM ledger_postings p "
    "JOIN ledger_journal_transactions old_t ON old_t.transaction_id=p.transaction_id "
    "JOIN ledger_journal_transactions new_t ON new_t.transaction_id=NEW.transaction_id "
    "WHERE old_t.root_transaction_id=new_t.root_transaction_id AND p.posting_key=NEW.posting_key "
    "AND p.lot_id IS NOT NULL AND p.lot_id<>NEW.lot_id)",
    "correction cannot change the stable lot identity",
)

RESERVATION_ORIGINAL_FIELDS = (
    "reservation_id", "portfolio_id", "account_id", "kind", "source_namespace", "source_key",
    "input_digest", "amount_minor", "supplemental_availability_minor", "instrument_code", "quantity", "created_at",
)
add(
    "ledger_reservation_transition_guard", "ledger_reservations",
    "OLD.status<>'ACTIVE' OR NEW.status NOT IN ('CONSUMED','RELEASED') OR "
    + " OR ".join(f"NEW.{field} IS NOT OLD.{field}" for field in RESERVATION_ORIGINAL_FIELDS),
    "reservation transition or original authorization is immutable", action="UPDATE",
)
add("ledger_reservation_delete_guard", "ledger_reservations", "1",
    "reservation history is immutable", action="DELETE")
add(
    "ledger_receipt_legacy_guard", "ledger_command_receipts",
    "NEW.legacy_audit_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM ledger_audit_events a "
    "WHERE a.audit_id=NEW.legacy_audit_id AND a.portfolio_id=NEW.portfolio_id "
    "AND a.action='LEGACY_RECORD_IMPORTED')",
    "legacy receipt must reference its imported archive",
)
