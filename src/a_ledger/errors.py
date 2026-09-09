from types import MappingProxyType


class LedgerError(ValueError):
    """Raised when a ledger invariant would be violated."""

    code = "ledger_error"

    def __init__(self, message: str, **context):
        self.context = MappingProxyType(dict(context))
        super().__init__(message)


class InvalidInput(LedgerError):
    code = "invalid_input"


class UnbalancedTransaction(LedgerError):
    code = "unbalanced_transaction"


class NumericRangeError(LedgerError):
    code = "numeric_range"


class NotFound(LedgerError):
    code = "not_found"


class ScopeMismatch(LedgerError):
    code = "scope_mismatch"


class SourceConflict(LedgerError):
    code = "source_conflict"


class IdempotencyConflict(LedgerError):
    code = "idempotency_conflict"


class TargetChanged(LedgerError):
    code = "target_changed"


class PreviewStale(LedgerError):
    code = "preview_stale"


class ReservationConflict(LedgerError):
    code = "reservation_conflict"


class TransactionRequired(LedgerError):
    code = "transaction_required"


class StorageBusy(LedgerError):
    code = "storage_busy"


class SchemaMismatch(LedgerError):
    code = "schema_mismatch"


class ProjectionUnavailable(LedgerError):
    code = "projection_unavailable"


class CorruptHistory(LedgerError):
    code = "corrupt_history"


class LegacyCommandUnavailable(LedgerError):
    code = "legacy_command_unavailable"


class IdentityConflict(LedgerError):
    code = "identity_conflict"


class InsufficientLotsError(LedgerError):
    def __init__(self, entry_id: str, posting_key: str, quantity: int, unavailable_quantity: int):
        self.entry_id = entry_id
        self.posting_key = posting_key
        self.quantity = quantity
        self.unavailable_quantity = unavailable_quantity
        super().__init__(f"entry {entry_id} closes {quantity} but {unavailable_quantity} has no available lot")
