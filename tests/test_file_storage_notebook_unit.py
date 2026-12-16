"""
AC-14: ``examples/18_file_storage.ipynb`` is committed without outputs.

The example notebooks are API tours: the expected output of each cell sits in a
trailing comment and the notebook is executed on a copy, never saved with its
outputs. This checks the committed file: valid nbformat 4 JSON, every code cell
unexecuted and valid Python under IPython's top-level ``await``, the 4.x
wording first and the ``FULL`` default as the first warning, each public entry
point shown, buckets on the ``memory`` backend only, a bucket without a backend
(SurrealDB 4.x's global bucket) only rendered, never executed, and the
notebook's buckets removed by its last cell.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest

NOTEBOOK = Path(__file__).resolve().parents[1] / "examples" / "18_file_storage.ipynb"


@pytest.fixture(scope="module")
def notebook() -> dict[str, Any]:
    assert NOTEBOOK.is_file(), f"missing {NOTEBOOK}"
    data: dict[str, Any] = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    return data


def _code_cells(notebook: dict[str, Any]) -> list[dict[str, Any]]:
    return [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]


def _source(cell: dict[str, Any]) -> str:
    source = cell["source"]
    return source if isinstance(source, str) else "".join(source)


def test_notebook_is_nbformat_4_with_code_cells(notebook: dict[str, Any]) -> None:
    assert notebook["nbformat"] == 4
    assert _code_cells(notebook)


def test_every_code_cell_is_committed_without_outputs(notebook: dict[str, Any]) -> None:
    for cell in _code_cells(notebook):
        assert cell["outputs"] == [], cell.get("id")
        assert cell["execution_count"] is None, cell.get("id")


def test_every_code_cell_parses_with_top_level_await(notebook: dict[str, Any]) -> None:
    flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
    for cell in _code_cells(notebook):
        compile(_source(cell), f"<cell {cell.get('id')}>", "exec", flags=flags)


def test_first_cell_says_stable_on_4x_then_full(notebook: dict[str, Any]) -> None:
    first = _source(notebook["cells"][0])
    assert notebook["cells"][0]["cell_type"] == "markdown"
    # File storage is stable on SurrealDB 4.x: no experimental label, no server flag.
    assert "experimental" not in first.lower()
    assert "--allow-experimental" not in first
    assert "SurrealDB 4" in first
    warnings = first[first.index("**Requirements and warnings**") :]
    full = warnings.index("is `FULL`")
    # The FULL default is still the first warning, before the transaction one.
    assert "transactional" in warnings[full:]
    assert "transactional" not in warnings[:full]


@pytest.mark.parametrize(
    "call",
    [
        "DefineBucket(",
        "AlterBucket(",
        "RemoveBucket(",
        "parse_define_bucket(",
        "FileRef.parse(",
        "client.file_put(",
        "client.file_get(",
        "client.file_list(",
        ".upload_file(",
        ".download_file(",
        ".file_info(",
        ".delete_file(",
        "overwrite=False",
        "except FileExistsError",
        "DefineEvent(",
        "$action INSIDE",
    ],
)
def test_notebook_shows_each_entry_point(notebook: dict[str, Any], call: str) -> None:
    assert any(call in _source(cell) for cell in _code_cells(notebook))


def test_buckets_use_the_memory_backend_only(notebook: dict[str, Any]) -> None:
    for cell in _code_cells(notebook):
        for backend in re.findall(r"backend=\"([^\"]*)\"", _source(cell)):
            assert backend == "memory", cell.get("id")


def test_last_cell_removes_the_notebook_buckets(notebook: dict[str, Any]) -> None:
    last = _source(_code_cells(notebook)[-1])
    assert "for name in BUCKETS:" in last
    assert "RemoveBucket(name).forwards()" in last


def _bucket_calls_without_backend(tree: ast.AST) -> list[tuple[ast.Call, ast.AST | None, ast.AST | None]]:
    """Each ``DefineBucket(...)`` / ``AlterBucket(...)`` call with no ``backend=``, with its parent and grandparent."""
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    found = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("DefineBucket", "AlterBucket")
            and not any(keyword.arg == "backend" for keyword in node.keywords)
        ):
            parent = parents.get(node)
            found.append((node, parent, parents.get(parent) if parent is not None else None))
    return found


def test_a_global_bucket_is_only_rendered(notebook: dict[str, Any]) -> None:
    """A bucket without ``backend=`` is the 4.x global bucket: shown with ``print(....forwards())``, never executed.

    The test server has no ``SURREAL_GLOBAL_BUCKET``, so executing ``DEFINE BUCKET b BACKEND 'global://'``
    fails there with ``No global bucket has been configured``.
    """
    flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
    shown = 0
    for cell in _code_cells(notebook):
        tree = compile(_source(cell), f"<cell {cell.get('id')}>", "exec", flags=flags)
        for call, parent, grandparent in _bucket_calls_without_backend(tree):
            where = f"cell {cell.get('id')}, line {call.lineno}"
            # DefineBucket("b").forwards() ...
            assert isinstance(parent, ast.Attribute) and parent.attr == "forwards", where
            forwards_call = grandparent
            assert isinstance(forwards_call, ast.Call) and not forwards_call.args, where
            # ... directly inside print(...), nothing else.
            printed = [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
                and forwards_call in node.args
            ]
            assert printed, where
            shown += 1
    assert shown, "the notebook shows the global bucket form (DefineBucket without backend=)"
