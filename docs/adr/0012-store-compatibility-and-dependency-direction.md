---
status: accepted
---

# Keep storage compatibility below lifecycle orchestration

A journal snapshot needs to recognize the schema and replay engine before
planning a command. Full schema validation itself reads snapshots. Importing
version constants from the lifecycle module therefore closed a cycle, even
when a function-local import postponed it until validation.

Keep the supported version pair and its predicate with the store state mapping.
Installation uses those same constants. Inspection also checks the singleton
and restore epoch. Command planning still raises SchemaMismatch for an absent
or incompatible state. The public constants remain available via
`a_ledger.schema`. A separate version service or caller-supplied policy would
add a choice for which the SDK supports only one answer.

The dependency direction is schema maintenance → history validation → journal
reads → storage models. The capability boundary tests resolve explicit imports
including relative, nested and type-only imports. Shared value definitions and
pure replay rules can be used by persistence without depending on services.

Inspection compares SQLite's reflected defaults and foreign key actions with
the declarations that create the tables. An identical set of columns and
relationships can still change future writes if an input acquires a new
default or deletion begins to cascade. Quoted SQL values keep their internal
whitespace. The SDK returns its inspected table inventory on successful
validation so a consumer can identify its own tables without inspecting the
same connection a second time.
