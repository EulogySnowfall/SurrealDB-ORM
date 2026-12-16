"""The SurrealQL snippets of ``docs/upgrading-to-surrealdb-4.md``, read as statements.

Not a test module. Every fenced ``surql`` block of the upgrade guide is run on
the pinned SurrealDB 4.x server by ``tests/test_v040_integration.py``, each in
a database of its own, so the guide never shows a statement the server answers
differently. The format is checked without a server by
``tests/test_v040_unit.py``.

Format of a block: one statement per line, ending with ``;``. A trailing
``--`` comment on that line may say what the server answers:

- ``-- refused: <text>``: the statement fails and its error contains ``<text>``;
- ``-- returns: <value>``: the statement succeeds and returns ``<value>``
  (``NONE``, or a JSON literal), optionally followed by `` (...)`` prose;
- anything else: free prose; the statement must succeed.

Lines holding only a comment, and blank lines, are not statements.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "upgrading-to-surrealdb-4.md"

#: A fenced block, at the start of a line or indented inside a list item.
_BLOCK_RE = re.compile(r"^[ ]*```surql\n(.*?)^[ ]*```", re.DOTALL | re.MULTILINE)
_COMMENT = " -- "
_NO_VALUE = object()


@dataclass(frozen=True)
class GuideStatement:
    """One statement of a guide block and what the guide says the server answers."""

    sql: str
    refused: str | None = None
    returns: Any = _NO_VALUE

    @property
    def checks_value(self) -> bool:
        """Whether the guide states the value the statement returns."""
        return self.returns is not _NO_VALUE


def guide_text() -> str:
    """The upgrade guide, as committed."""
    return GUIDE.read_text(encoding="utf-8")


def surql_blocks(text: str | None = None) -> list[str]:
    """The body of every fenced ``surql`` block, in order."""
    return _BLOCK_RE.findall(guide_text() if text is None else text)


def _value(text: str) -> Any:
    literal = text.split(" (", 1)[0].strip()
    return None if literal == "NONE" else json.loads(literal)


def parse_block(block: str) -> list[GuideStatement]:
    """Read one block into its statements.

    Raises:
        ValueError: If a statement line does not end with ``;`` (the guide
            would then hold a statement the integration test cannot map to one
            result).
    """
    statements: list[GuideStatement] = []
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        code, _, comment = stripped.partition(_COMMENT)
        code = code.rstrip()
        if not code.endswith(";") or code.count(";") != 1:
            raise ValueError(f"one statement per line, ending with ';': {line!r}")
        comment = comment.strip()
        if comment.startswith("refused:"):
            statements.append(GuideStatement(code, refused=comment.removeprefix("refused:").strip()))
        elif comment.startswith("returns:"):
            statements.append(GuideStatement(code, returns=_value(comment.removeprefix("returns:"))))
        else:
            statements.append(GuideStatement(code))
    return statements
