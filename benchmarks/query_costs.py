"""Reproducible synthetic query costs, independent of application databases."""

from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import random
import sqlite3
import statistics
import time
from unittest.mock import patch

import sqlalchemy
import a_ledger

from a_ledger.journal import CommandKey, JournalBatch, LotPolicy, Post, PostingInput, Replace, SourceIdentity, TransactionInput
from a_ledger.facade import Ledger
from a_ledger.schema import install
from a_ledger.sqlite import create_sqlite_engine, write_transaction


def source_fingerprint():
    """Bind measurements to the loaded code, including uncommitted development."""
    package = Path(a_ledger.__file__).resolve().parent
    digest = sha256()
    paths = sorted(path for path in package.rglob("*")
                   if path.is_file() and path.suffix in {".py", ".json"})
    for path in paths:
        relative = path.relative_to(package).as_posix().encode()
        contents = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(contents).to_bytes(8, "big"))
        digest.update(contents)
    return {"algorithm": "sha256-length-prefixed-path-and-content-v1", "files": len(paths),
            "sdk_sha256": digest.hexdigest(), "benchmark_sha256": sha256(Path(__file__).read_bytes()).hexdigest()}


def actions(root_count, seed):
    randomizer = random.Random(seed)
    start = datetime(2026, 1, 1, 9, tzinfo=UTC)
    result = []
    for index in range(root_count):
        instant = start + timedelta(seconds=index)
        day = instant.date().isoformat()
        if index % 20 in (0, 1):
            opening = index % 20 == 0
            quantity = 3 if opening else -2
            amount = 101 + index % 33 if opening else -150 - index % 33
            policy = LotPolicy("OPEN" if opening else "CLOSE", 1, "FLOOR", "FLOOR", "REMAINING", False)
            postings = (
                PostingInput("security", "stock", amount, f"SYNTHETIC:{index//20%10}", quantity, lot=policy),
                PostingInput("fee", "fee", 1), PostingInput("cash", "cash", -amount-1),
            )
            event = "TRADE"
        else:
            amount = randomizer.randint(-1000, 1000)
            postings = (PostingInput("cash", "cash", amount), PostingInput("capital", "capital", -amount))
            event = "CAPITAL_FLOW"
        key = f"source:{index:09}"
        result.append(Post(key, SourceIdentity("benchmark", key), TransactionInput(
            event, day, instant.isoformat(), postings,
        )))
    return tuple(result)


def measure(connection, callback, samples):
    statements = []
    native = connection.connection.driver_connection
    native.set_trace_callback(lambda statement: statements.append(statement))
    try:
        callback()
    finally:
        native.set_trace_callback(None)
    timings = []
    for _ in range(samples):
        start = time.perf_counter()
        callback()
        timings.append((time.perf_counter()-start)*1000)
    timings.sort()
    return {
        "samples": samples,
        "p50_ms": round(statistics.median(timings), 3),
        "p95_ms": round(timings[math.ceil(len(timings)*0.95)-1], 3),
        "sqlite_statements": len(statements),
        "data_selects": sum(statement.lstrip().upper().startswith("SELECT") for statement in statements),
    }


def scenario(root_count, fraction, samples, seed):
    commands = actions(root_count, seed)
    engine = create_sqlite_engine()
    with engine.connect() as connection:
        ledger = Ledger(connection)
        journal = ledger.journal
        with write_transaction(connection):
            install(connection)
            accounts = ledger.accounts
            accounts.create_portfolio("p", code="benchmark", currency="CNY")
            for account, category in (("cash", "ASSET"), ("stock", "ASSET"), ("fee", "EXPENSE"), ("capital", "EQUITY")):
                accounts.create_account(account, portfolio_id="p", code=account, category=category)
            start = time.perf_counter()
            result = journal.execute(JournalBatch("p", CommandKey("benchmark", "seed"), commands))
            seed_ms = (time.perf_counter()-start)*1000
        roots = tuple(item.root_transaction_id for item in result.items)
        count = int(root_count*fraction)
        correction_ms = 0
        if count:
            corrections = []
            for command, root in zip(commands[:count], roots[:count], strict=True):
                postings = list(command.facts.postings)
                postings[0] = replace(postings[0], amount_minor=postings[0].amount_minor+1)
                postings[-1] = replace(postings[-1], amount_minor=postings[-1].amount_minor-1)
                corrections.append(Replace(command.item_key, root, replace(command.facts, postings=tuple(postings)), "synthetic correction"))
            correction = JournalBatch("p", CommandKey("benchmark", "correct"), tuple(corrections))
            with connection.begin():
                preview = journal.preview(correction)
            with write_transaction(connection):
                start = time.perf_counter()
                journal.execute(correction, expected=preview.guard)
                correction_ms = (time.perf_counter()-start)*1000
        queries = ledger.queries
        results = {}
        with connection.begin(), patch("a_ledger.journal.service.replay", side_effect=AssertionError("ordinary query invoked replay")):
            for size in (20, 100):
                results[f"journal_page_{size}"] = measure(connection, lambda: queries.list_journal("p", limit=size), samples)
            for size in (0, 1, 500, 10000):
                candidates = roots[:size] + tuple(f"missing:{index}" for index in range(max(0, size-len(roots))))
                results[f"candidate_roots_{size}"] = measure(connection,
                    lambda: queries.list_journal("p", root_transaction_ids=candidates, limit=20), samples)
            results["account_balances"] = measure(connection, lambda: queries.account_balances("p"), samples)
            results["positions"] = measure(connection, lambda: queries.positions("p"), samples)
            results["consumptions_page"] = measure(connection, lambda: queries.consumptions("p", limit=100), samples)
        report = {
            "roots": root_count, "correction_fraction": fraction, "corrected_roots": count,
            "seed_write_ms": round(seed_ms, 3), "correction_execute_ms": round(correction_ms, 3),
            "ordinary_query_replays": 0, "queries": results,
        }
    engine.dispose()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roots", type=int, nargs="+", default=[1000])
    parser.add_argument("--correction-fractions", type=float, nargs="+", default=[0, 0.1, 0.5])
    parser.add_argument("--samples", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if any(value < 1 for value in args.roots) or args.samples < 2 or any(not 0 <= value <= 1 for value in args.correction_fractions):
        parser.error("roots must be positive, samples >=2, correction fractions in [0,1]")
    report = {
        "format": 1, "dataset": "90-percent-capital-10-percent-lots", "database": ":memory:", "seed": args.seed,
        "python": platform.python_version(), "platform": platform.platform(), "sqlite": sqlite3.sqlite_version,
        "sqlalchemy": sqlalchemy.__version__, "source": source_fingerprint(), "scenarios": [],
    }
    for roots in args.roots:
        for fraction in args.correction_fractions:
            result = scenario(roots, fraction, args.samples, args.seed)
            report["scenarios"].append(result)
            print(f"roots={roots} corrections={fraction:g}: page20 p95={result['queries']['journal_page_20']['p95_ms']}ms", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    main()
