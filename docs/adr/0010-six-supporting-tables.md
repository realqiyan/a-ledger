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
