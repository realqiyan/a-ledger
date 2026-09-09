# a-ledger

`a-ledger` is an application-neutral double-entry accounting context.
It owns accounting facts, lot accounting, and reservations; calling applications
own business workflows, rules, records, and their associations with ledger facts.

## Language

**Ledger**:
The application-neutral record of balanced accounting transactions and their
correction history.
_Avoid_: Book, books

**Portfolio**:
A named, single-currency scope that owns accounts, transactions, and
reservations.

**Account**:
A named ledger account that belongs to exactly one portfolio and one currency
and is classified by an AccountCategory.

**AccountCategory**:
One of `ASSET`, `LIABILITY`, `EQUITY`, `INCOME`, or `EXPENSE`.

**Money**:
An amount expressed as integer minor units of a currency; never a float.

**Posting**:
One account leg of a transaction, with a signed integer amount where a positive
amount is a debit and a negative amount is a credit.
_Avoid_: Entry, line

**Transaction**:
A recorded, immutable set of postings whose amounts sum to zero, carrying an
identity, classification, and accounting time.
_Avoid_: Entry, voucher

**Root Transaction**:
The first transaction in a correction history; its identity also identifies the
whole history, including after replacement or reversal.

**Effective Transaction**:
A non-reversal transaction that has not been reversed. A root's history has at
most one effective transaction and none after a final reversal.

**Posting Key**:
The caller-assigned identity of a logical leg within one root's accounting
history; each recorded occurrence of that leg has a separate Posting identity.

**External Ledger Reference**:
An association from application-owned business data to a Portfolio, Account,
root or specific Transaction, Posting, Lot, or Reservation by its public identity.

**Source Identity**:
The calling application's identification of one originating accounting fact,
scoped by Portfolio and Source Namespace; corrections keep that origin.

**Idempotency Key**:
A caller-assigned key used within a defined scope to repeat the same request
without another effect; reusing it for different facts is a conflict.

**Command Identity**:
The Portfolio, command namespace and key identifying one requested accounting
operation, which may contain several actions. Distinct from the source identity
of an originating fact.

**Source Namespace**:
The calling application's namespace that owns an idempotency key.

**Event Code**:
The calling application's semantic label for a transaction (e.g.
`CAPITAL_FLOW`); opaque to the ledger.

**Lot**:
An identifiable quantity of an instrument held in an account, acquired by one
transaction and consumed in whole or in part by later ones.

**Lot Allocation**:
An explicit instruction selecting which lot or lots a quantity posting consumes.

**Lot Operation**:
An explicit `OPEN`, `CLOSE`, or `NET` directive on a quantity posting; NET consumes
opposite-side lots first and opens any remaining quantity.

**Lot Event**:
A derived acquisition or consumption effect on a lot, expressed as quantity and
cost changes. Recorded accounting facts and their lot instructions determine it.

**Reservation**:
Mutable authorization state that sets aside an amount or a quantity; not an
accounting entry.
_Avoid_: Hold, 冻结

**Reversal**:
A linked correction transaction that exactly negates an original posted
transaction.

**Replacement**:
A reversal of an original transaction immediately followed by a new transaction
that supersedes it.

**Audit Event**:
An immutable record of a ledger action, for inspection rather than accounting.
