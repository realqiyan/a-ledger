# Reproducible query costs

Run against the development SDK:

```sh
.venv/bin/python benchmarks/query_costs.py --roots 1000 10000 100000 \
  --correction-fractions 0 0.1 0.5 --samples 20 --output /tmp/ledger-query-costs.json
```

The deterministic synthetic facts use seed 42, 90% capital flows and 10% paired
acquisitions/disposals across ten instruments. Correction batches change amounts
without changing quantity availability. Each scenario starts with a fresh
in-memory SQLite store. No application database is opened. Dataset shape, versions
and environment accompany timing results. New reports also hash every loaded SDK
Python/JSON file and the benchmark script, binding measurements to uncommitted
development code as well as installed releases. Earlier baseline reports without
these fields remain historical measurements; their source identity is not inferred.
Physical SDK identities remain opaque.

Tracing occurs separately from timed samples and counts every SQLite statement,
including connection checks. `data_selects` counts data SELECTs separately. A
replay call during any ordinary query fails the benchmark. This is a development
baseline, not a production latency promise or a comparison against the old apps.
Consumer benchmarks and migration preservation gates remain required for release.
