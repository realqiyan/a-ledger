---
status: accepted
---

# Require a fresh preview when accounting state changes

Q11 accepts rejecting stale preview submissions instead of silently applying them
to newer facts. A correction or reversal identifies the exact target transaction;
the SDK checks that it remains effective. Changes to the previewed portfolio's
journal or reservations invalidate the preview because they can change downstream
costs or availability even when the target transaction itself is unchanged.

The application freezes business inputs and owns preview expiry, business checks,
and invalidation after restore or connection replacement. The SDK exposes opaque
state evidence and validates it inside the same caller-owned write transaction as
the mutation. This evidence is concurrency control, not another accounting entity
or user-visible version. Proposed concrete contracts and physical storage are in
[the SDK interface design](../sdk-interface-design.md) and
[the data model](../ledger-data-model.md), pending overall design review.

An already completed command retried with the same key and inputs returns its
original result; stale-preview checks must not turn that successful retry into a
new mutation or a conflict. Reusing a command key with different inputs conflicts.
Business records, ledger writes, orders, and reservation handling commit or roll
back together under the caller's transaction.

Preserve a-trader's fill sequence: post the fact, then consume the reservation
inside that transaction. Do not reject the intermediate state by counting the
unconsumed reservation twice. Historical corrections still validate outstanding
reservations. This decision does not add an interactive preview requirement to
ordinary automated fills.

## Command identity

One immutable command request binds the capability, portfolio and operation
key to the exact UTF-8 text used for the digest. Preview, retry lookup and
receipt insertion use that same encoding. Re-encoding the payload at each
step would make agreement depend on independent code paths and on the input
remaining unchanged. The v1 journal payload omits the capability field. The
reservation payload includes it. Changing either format requires a separate
compatibility decision.

The encoding primitives are independent of persistence and journal services.
The receipt adapter owns both v1 request formats and restores typed results.
Audit writes hash the exact canonical text they store. Verification of archived
evidence still parses and canonicalizes the original payload under its recorded
format.
