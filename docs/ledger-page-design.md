# Ledger page reads

Both applications use SDK queries for journal rows and accounting values.
Application repositories enrich them with business details by explicit root,
transaction or posting references. Keep current and exact-history navigation
separate; the original order/source detail remains pinned to its exact facts.

Use `list_journal` for paging and `journal_summary` with identical filters for
counts and totals. Use `account_activity` for debit/credit/net and posting counts,
`account_balances` for balances, and batch consumptions/positions for lot values.
Resolve account and transaction identifiers in batches; ordinary reads never
replay the entire journal or execute SQL against SDK-owned tables.

Business-only filters first resolve the eligible reference set in the application,
then pass it to the SDK. Without such a filter, a missing business detail must not
hide a valid ledger row. Display the ledger fact with available history notes and
make unavailable business navigation explicit. Read related values in a consistent
transaction. Measure query costs with synthetic repeatable fixtures before adding
application accounting projections.
