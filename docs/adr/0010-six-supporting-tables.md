---
status: accepted
---

# Six supporting tables

Keep reservations, lot balances, consumptions, command receipts, audit events and
store state around the four accounting entities. Store typed lot selections in
Posting; derive balances from postings. Lot projections support ordinary reads
without replay. Preserve immutable original audit evidence and reserved command
identities. The [data model](../ledger-data-model.md) defines ownership and
reference rules; public values remain independent of ORM and JSON storage.

## Retained history and migration approvals

The migration audit entry records approvals for exact original transactions.
Full validation and projection rebuild compare the complete set of annotated
originals with the complete set of approved IDs. Checking only the records
that survived would accept an image that lost all annotations. A reversal
carrying a note must point back to that same original and use its exact reason.
No approval transfers to a replacement.

Audit queries and history maintenance decode the same versioned payload.
SDK_MIGRATED evidence verifies its canonical digest even with an empty list of
approved gaps. Reading a page validates only the returned payloads. Comparing
all identities and replaying transactions belong to explicit maintenance.
