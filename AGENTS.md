# Architecture constraints

Read `CONTEXT.md` for terminology, `docs/sdk-interface-design.md` for public
contracts, and `docs/ledger-data-model.md` for persistence and references.
Read `docs/ledger-page-design.md` for query composition and
`docs/options-booking-design.md` for source booking ownership. Accepted enduring
decisions are recorded in `docs/adr/`.

## Core principles and scope

- **KISS / DRY / YAGNI**: Choose the simplest readable solution that solves the problem correctly and optimize only with evidence. Centralize duplicate implementations of the same rule in the owning module, without merging logic that changes for different reasons. Implement only current requirements; introduce abstractions or adapters only when a real extension or replacement need exists.
- Change code only for explicit requirements, existing contracts or demonstrated issues. Reject patch-style fixes; use the smallest sufficient solution. Keep small changes within the existing structure, remove dead code within the change scope, and when replacing internal interfaces migrate all callers and tests together and remove obsolete entry points.
- Verify synthetic counterexamples against real call paths, interface contracts or representative data so their premises hold in the target environment. When reviewing or investigating issues, state the trigger, reachability, expected behavior, actual behavior and impact, distinguishing new regressions from pre-existing issues.
- Normalize external data at boundaries so core logic accepts only the agreed format. Fail fast on missing required fields or contract violations; do not guess fallback values or add redundant compatibility paths.

## Module and ownership boundaries

Keep a-ledger application-neutral. It owns accounting facts, historical replay,
lot computation, reservations, and its persistence. Applications own their
business commands, instrument rules, broker integration, APIs, and UI.
Organize accounts, journal, reservations, and queries as capabilities within one
accounting context. Applications store non-accounting business data themselves
and associate it through external identifiers; do not use SDK JSON metadata as
an application database. Preserve archived business evidence and its explicit references.
Add missing general accounting/query capabilities to the SDK; implement business
extensions by composing public APIs and translating explicit inputs. Keep source
parsing, matching policy, and application orchestration in the consuming app.
Keep the four core entities: Portfolio, Account, JournalTransaction, and Posting.
Represent correction history through root, reversal, and replacement transaction
references. Keep business references explicit about root, exact transaction, or
exact posting; access them through SDK interfaces, without cross-owner SQL joins
or foreign keys. Business-local tables may enforce their own relationships.
Ledger page records and accounting values come from SDK queries. Compose business
details in the application by explicit references; absent business metadata must
not hide otherwise valid ledger rows unless a business filter was requested.

Use one public historical accounting write path and one set of lot computation
rules for posting, corrections, and previews. Keep low-level posting persistence
internal. Preserve explicit caller choices for rounding, fees, and cost policies.

Split modules by the complete capability and invariants they own. Keep interfaces
small and hide orchestration and storage details behind them. Consumers access
ledger data through public SDK interfaces; table layouts are implementation
details. SDK changes that affect consumers must be validated with active downstream consumers (such as `a-trader`).

## Transactions and data preservation

The caller owns the SQLAlchemy Connection and outer SQLite transaction. Keep ORM
mappings and sessions private to storage; domain values and SDK results remain
independent of SQLAlchemy. Use ORM for persistence and Core for explicit batch
queries and aggregates. SDK writes require
an active transaction; use savepoints for operation-level failure atomicity.
Commit and rollback of the outer transaction remain the caller's responsibility.
Validate preview state and the exact correction target in the mutation transaction.
Require a fresh preview after journal or reservation changes in its portfolio;
completed identical command retries return the original result.

Keep immutable history, correction links, identities, idempotency records, and
application associations intact. Validate restores on a backed-up copy while
writes are paused, before switching. Interface changes do not
authorize dropping data or recreating missing history from current balances.

## Verification

Every Python source and test file in a-ledger must be at most 500 physical lines.
Split by responsibility; do not compress formatting or add forwarding fragments
to satisfy the limit. Enforce this boundary in automated checks.

Exercise accounting behavior and concrete risks through public interfaces; do not test the wording or layout of prompts, docs or skills. During refactors, verify new code against the existing test suite first and do not weaken existing tests to mask behavior changes. Verify integer results,
caller-specific policies, replay, idempotency, corrections, reservations, and
shared-transaction rollback. Storage changes also require restore and integrity
verification. Use synthetic fixtures for tests and reproducible benchmarks, with no real external side effects.

Provide batch reads, filtering, and aggregates for consumer use cases. Ordinary
paged reads must not trigger a complete historical replay. Measure query costs
before introducing additional application read projections.

Existing digest-bound historical notes are immutable audit evidence. Preserve
exact affected identities and the original approvals during reads and restores;
never invent missing inputs or extend an approval to another transaction.
Normal startup supports the current schema only and never repairs history.

## Documentation

- Update affected docs in place with code changes, removing obsolete text and keeping links valid. Do not add patch docs, phase plans, acceptance logs, test-count ledgers or troubleshooting diaries.
- Keep `README.md` focused on product positioning, setup and a minimal example; do not update user docs for internal details or changes unless needed.
