"""Executable boundaries for the accounting SDK."""

import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
import subprocess
import sys

import pytest


PACKAGE = Path(__file__).parents[1] / "src" / "a_ledger"


def _dependencies():
    modules = {
        ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts).removesuffix(".__init__"): path
        for path in PACKAGE.rglob("*.py")
    }
    for name, path in modules.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield name, alias.name
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name("." * node.level + (node.module or ""), package)
                for alias in node.names:
                    child = f"{base}.{alias.name}"
                    yield name, child if child in modules else base


def test_sdk_imports_are_acyclic_including_local_and_type_only_imports():
    graph = {}
    for name, target in _dependencies():
        if name != target and target.partition(".")[0] == "a_ledger":
            graph.setdefault(name, set()).add(target)
    TopologicalSorter(graph).prepare()


def test_domain_and_capabilities_do_not_import_orm_mappings_or_sessions():
    capabilities = {"domain", "accounts", "journal", "reservations", "queries"}
    failures = []
    for name, target in _dependencies():
        package = name.partition(".")[2].partition(".")[0]
        if package not in capabilities:
            continue
        if target.partition(".")[0] == "sqlalchemy" or target.endswith("_models"):
            failures.append((name, target))
        if package == "domain" and {"storage", "service"}.intersection(target.split(".")):
            failures.append((name, target))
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


def test_storage_and_pure_accounting_do_not_depend_on_service_assembly():
    def layer(module):
        if module in {"a_ledger", "a_ledger.facade", "a_ledger.schema", "a_ledger.sqlite"}:
            return "entry"
        if module.endswith(".service"):
            return "service"
        if module.startswith("a_ledger.storage"):
            return "storage"
        return "accounting"

    graph = {}
    for source, target in _dependencies():
        if target.partition(".")[0] != "a_ledger":
            continue
        caller, dependency = layer(source), layer(target)
        if caller != dependency:
            graph.setdefault(caller, set()).add(dependency)
            if caller == "accounting" or (caller == "storage" and dependency != "accounting"):
                pytest.fail(f"Unexpected dependency {source} -> {target}")
    TopologicalSorter(graph).prepare()
