---
status: accepted
---

# Use SQLAlchemy with a caller-owned connection and transaction

Use SQLAlchemy 2.0 ORM and Core for persistence. Declarative mappings
own physical tables and constraints; short-lived ORM sessions handle ordinary
persistence. Core handles explicit aggregate queries and bulk projection writes.
Keep SQLite-specific SQL for triggers, connection configuration and controlled
explicit bulk maintenance. Domain values and public results are immutable Python values,
independent of ORM mappings. SDK sessions and mapped entities remain private.

The public transaction host is a SQLAlchemy `Connection`. The application owns
the engine, connection lifetime and outer transaction. SDK operations bind their
own short-lived session to that exact connection and use operation savepoints.
They never commit or roll back the application's transaction. A caller's pending
ORM session must be flushed explicitly before SDK access; the SDK neither uses
nor flushes that session. Business persistence may use ORM,
provided it uses the same connection and one transaction owner.

SQLite configuration must ensure a real database transaction exists before any
savepoint, including on Python 3.11. SQLAlchemy's logical autobegin alone is not
sufficient. Use explicit BEGIN with driver transaction control disabled; consumers
serialize writes with BEGIN IMMEDIATE. Reject SDK writes outside a real caller
transaction. Never conceal an existing sqlite3 connection inside a second pool.

Keep append-only constraints in the database. The SDK engine enables
`recursive_triggers` on every connection so SQLite's implicit deletion during
`INSERT OR REPLACE` also invokes the immutable-row guards. Applications that
supply another engine must enable this setting together with foreign keys.
Use explicit eager batch reads;
returning an SDK DTO cannot trigger lazy database access.
