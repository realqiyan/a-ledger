# Ledger data model and business references

## Four accounting entities

```mermaid
erDiagram
    PORTFOLIO ||--o{ ACCOUNT : owns
    PORTFOLIO ||--o{ JOURNAL_TRANSACTION : records
    JOURNAL_TRANSACTION ||--|{ POSTING : contains
    ACCOUNT ||--o{ POSTING : receives
    JOURNAL_TRANSACTION o|--o{ JOURNAL_TRANSACTION : correction_history
```

Portfolio defines currency and minor unit. Account defines its portfolio,
accounting category and display labels. JournalTransaction stores event code,
business date, occurrence, deterministic sequence, source and correction links.
Posting stores account, balanced integer amount, signed quantity, optional
instrument and scaled price, and typed lot policy/selections.

A root identifies a logical accounting event. Exact transaction IDs identify
immutable versions; exact posting IDs identify facts within those versions.
Replacement appends a reversal and replacement connected to the root. A reversal
without replacement leaves the root without a current transaction. Original
versions remain queryable and never acquire replacement business details.

## Six supporting tables

| Table | Purpose |
| --- | --- |
| ledger_reservations | Amount/quantity claims and their terminal state |
| ledger_lot_balances | Rebuildable lot identities, remaining quantities and costs |
| ledger_lot_consumptions | Rebuildable closing-to-opening attribution |
| ledger_command_receipts | Durable command identity, digest and original result |
| ledger_audit_events | Immutable accounting actions, reasons and retained evidence |
| ledger_store_state | Supported schema/engine generation and restore epoch |

Selections belong to Posting. Balances are aggregates of postings. No separate
selection, balance-cache or conversion-record table is required. SQLAlchemy ORM
mappings and constraints in private storage define physical fields; Core implements
batch queries and aggregates. No consumer depends on these layouts.

## Business associations

Applications store instruments, orders, source text, terms, fees/rates, annotations
and command receipts in application tables. An association declares its meaning:

| Reference | Meaning and lifecycle |
| --- | --- |
| root_transaction_id | Follow a logical event through corrections; resolve its current version via SDK |
| transaction_id | Pin the exact booked facts; never silently retarget after correction |
| posting_id | Pin one exact line; validate its portfolio and owning transaction |
| external business key | Owned and deduplicated by the application; no implicit SDK business schema |

One business object may reference multiple explicit ledger facts, and a ledger
fact may have multiple application annotations. Business-local relations may use
foreign keys. Cross-owner foreign keys and SQL joins are forbidden. Create and
validate references through public SDK operations inside the shared transaction.
Never attach arbitrary business state to SDK JSON metadata.

Read ledger rows and totals first, batch-load business details by exact identifiers,
and compose in the application. Absent details do not hide accounting rows unless
a business filter was requested. Apply pagination and summary to the same filter.

## Immutable historical evidence

Already retained source identities, reserved command keys, original payloads and
history notes remain part of the current database. Some already-reversed originals
carry exact, digest-bound approvals for incomplete inputs; their complete
replacements supply effective accounting. Validate those notes and approvals on
startup and restore. They never authorize fabrication or another incomplete write.
