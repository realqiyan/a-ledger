# Public SDK contracts

`from a_ledger import Ledger` constructs the SDK over an open SQLAlchemy SQLite
Connection with foreign keys enabled. The facade exposes four capabilities:

| Capability | Public operations |
| --- | --- |
| accounts | create_portfolio, create_account, update_labels, archive_portfolio, delete_empty_portfolio |
| journal | preview, execute, get_command_result |
| reservations | reserve_amount, reserve_quantity, consume, release, validate |
| queries | Batch identity lookups, journal/history paging, balances, activity, positions, lots, consumptions, reservations, availability, audit and reference validation |

Typed command values live in `a_ledger.domain`; query contracts live in
`a_ledger.queries.interface` and detached results in `a_ledger.queries.results`.
`a_ledger.schema` exposes install, inspect, validate, rebuild_projection and
renew_store_epoch for explicit maintenance. `a_ledger.calculation` exposes pure
historical calculation. Consumers never import private storage or ORM mappings.

## Journal writes

A `JournalBatch` contains a portfolio, `CommandKey`, and ordered `Post`, `Replace`
or `Reverse` actions. A Post carries `SourceIdentity` and `TransactionInput`;
replacements and reversals name the exact transaction being superseded.
`PostingInput` carries integer amounts, signed quantities, optional scaled price,
and explicit `LotPolicy`. Rounding, fee basis, fee inclusion and lot selections
are caller choices. Posting amounts sum to zero in the portfolio currency.

Preview and execute share one historical computation engine. Execute accepts
`expected=preview.guard`; it verifies portfolio state, reservation state, restored
store epoch, request digest and the exact target inside the write transaction.
Changed state requires a fresh preview. Completed identical command retries
return their original result before freshness checks; conflicting key reuse fails.
Archived reserved command identities cannot be reused or represented as unused.

The caller starts a real outer SQLite transaction and owns commit/rollback.
Each SDK mutation uses a savepoint for operation-level atomicity. Application
receipts and SDK writes share that exact connection. Sessions stay inside storage.

## Queries

`list_journal` and `journal_summary` share portfolio, event, business-date,
instrument, account and transaction identity filters. `get_transactions`, `get_postings`,
`get_current_transactions` and `validate_references` resolve explicit identities.
`list_history` exposes immutable exact versions, correction links and history notes.

`account_balances` aggregates posting amounts. `account_activity` reports debit,
credit, net change and posting_count. `positions`, `list_lots`, `get_lots`,
`consumptions`, `consumption_totals` and `consumption_totals_by_transaction` use the
validated lot projections. Ordinary paging does not replay historical accounting.

`state_token` supports application preview signatures. `has_history` includes
reversed facts when guarding an empty-account restart. `find_sources` resolves
source identity. Reservation reads include batch availability and source lookups.
`list_audit(include_imported=True)` makes retained original evidence accessible.
Detailed signatures and return types are maintained in the public Protocol and
value modules, avoiding a second copy of executable contracts here.

## Storage validation

Install is explicit; startup validates the supported schema. Restore validates a
separate copy, accounting invariants and application references, then renews the
store epoch. Full validation verifies v1 audit digests and correlates completed
receipts with their request keys, portfolio and ordered items or reservation
inputs. Reading a single result performs the same identity checks. Legacy-only
command keys stay reserved and have no replayable result. A fully consumed lot
must retain neither an unallocated amount nor a fee. Digest-bound approvals apply only to their recorded exact identities.
