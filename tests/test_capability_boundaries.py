"""Executable boundaries for the accounting SDK."""

import ast
from pathlib import Path
import subprocess
import sys

import pytest


PACKAGE = Path(__file__).parents[1] / "src" / "a_ledger"


def test_domain_and_capabilities_do_not_import_orm_mappings_or_sessions():
    failures = []
    for package in ("domain", "accounts", "journal", "reservations", "queries"):
        for path in (PACKAGE / package).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if module.startswith("sqlalchemy") or module.endswith("_models"):
                        failures.append(f"{path.relative_to(PACKAGE)}:{node.lineno}: {module}")
                    if package == "domain" and ("storage" in module.split(".") or "service" in module.split(".")):
                        failures.append(f"{path.relative_to(PACKAGE)}:{node.lineno}: domain depends on {module}")
                elif isinstance(node, ast.Import):
                    if any(alias.name.startswith("sqlalchemy") for alias in node.names):
                        failures.append(f"{path.relative_to(PACKAGE)}:{node.lineno}: sqlalchemy")
    assert failures == []


@pytest.mark.parametrize("entry", [
    "a_ledger.storage.sqlite.account_repository", "a_ledger.storage.sqlite.receipts",
    "a_ledger.storage.sqlite.reservation_repository", "a_ledger.queries.interface",
])
def test_independent_imports_do_not_depend_on_facade_import_order(entry):
    result = subprocess.run([sys.executable, "-c", f"import {entry}"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_query_contract_and_storage_implementation_have_identical_named_parameters():
    from inspect import signature
    from a_ledger.queries.interface import Queries
    from a_ledger.storage.sqlite.queries import SQLiteQueries
    for name in Queries.__dict__:
        if name.startswith("_"):
            continue
        expected = signature(getattr(Queries, name)).parameters
        actual = signature(getattr(SQLiteQueries, name)).parameters
        assert expected == actual, name


def test_every_python_source_and_test_stays_within_500_lines():
    roots = (PACKAGE, PACKAGE.parents[1] / 'tests')
    oversized = [(str(path), len(path.read_text().splitlines()))
                 for root in roots for path in root.rglob('*.py')
                 if len(path.read_text().splitlines()) > 500]
    assert oversized == []
