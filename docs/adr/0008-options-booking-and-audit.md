---
status: accepted
---

# Unify a-options booking and retain verification as historical audit

Q12 removes the independent a-options verification workflow. Imports and manual
entries use the same business booking service; differences use ledger corrections
or reversals. Remove current verification states, confirmation/revocation actions,
verification counters and filters, and verification-driven version updates.
Preserve existing verification records as queryable business audit material.

Q13 removes system-managed execution splitting and allocation. The user reported
no splitting cases during the two-month pilot and chose manual preparation before
entry if this is needed later. Each new normalized booking source is handled as a
whole for one portfolio and one root transaction. The application does not compute
allocation shares, coverage, or splitting remainders. Independently prepared rows
require distinct, retry-stable source identities.

Keep processed sources, idempotency records, exact accounting references, existing
allocation relationships, and recorded release snapshots. Legacy many-to-many
relationships remain queryable audit evidence; do not force them into the new
input cardinality or infer missing history. Historical receipts must not reactivate
removed verification or allocation commands.

This removes business workflows, not accounting validation. SDK lot consumption,
FIFO, explicit lot selection, and fee/rounding policies remain accounting concerns.
Source parsing, duplicate identification, and business orchestration remain in
a-options; no broker matching or verification capability moves into a-ledger.

The trade-off is less automatic handling of split or partially matched source
material in exchange for fewer workflows and mutable states. The operational
design lives in [options-booking-design.md](../options-booking-design.md).
Q15 also permits booking preview values when source fees or times are missing.
Business notes retain the missing fields, adopted values, and their basis; later
updates use the same correction path. The normal preview submission suffices,
without another verification workflow. This does not relax accounting invariants.
Q14 accepts using application-owned source records for business idempotency.
Unposted sources without a successful association may be deleted. After successful
posting or association with existing accounting, the application prevents deletion
and may archive the source instead. Corrections and reversals do not remove this
protection. Check durable processing history rather than the existence of a current
effective transaction; enforce deletion and posting decisions in the application's
write transaction. Source deletion does not cascade into independent audit history.
Business source deduplication complements SDK command and accounting idempotency;
it does not require another copy of the source data or SDK access to business tables.
Preview submission consistency is accepted in
[ADR 0009](0009-preview-submission-consistency.md).
