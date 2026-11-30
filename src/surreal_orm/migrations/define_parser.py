"""
Parser for SurrealDB DEFINE statements returned by INFO commands.

Parses the string representations of DEFINE TABLE, DEFINE FIELD,
DEFINE INDEX, and DEFINE ACCESS statements into structured data
compatible with the migration state classes (FieldState, IndexState, etc.).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from surreal_sdk.utils import unescape_record_id

from ..surreal_function import SurrealFunc, _surreal_func_from_server
from ..utils import parse_surql_string
from .state import (
    ApiState,
    BucketState,
    EventState,
    FieldState,
    GraphQLConfigState,
    IndexState,
    normalize_bucket_backend,
)

# Keywords that delimit clauses in a DEFINE FIELD statement.
# Order matters: longer keywords first to avoid partial matches.
# PERMISSIONS is not one: the clause is cut off first (_cut_field_permissions),
# so an expression naming a field ``permissions`` is not cut short either.
_FIELD_KEYWORDS = [
    "REFERENCE",
    "FLEXIBLE",
    "READONLY",
    "COMMENT",
    "DEFAULT",
    "ASSERT",
    "VALUE",
    "TYPE",
]

# Where a field's PERMISSIONS clause starts: the keyword, then FULL, NONE or
# FOR — the only three ways the clause can begin. A field *named*
# ``permissions`` in a VALUE or ASSERT expression is not followed by one.
_FIELD_PERMISSIONS_START = re.compile(r"PERMISSIONS\s+(?:FULL|NONE|FOR)\b", re.IGNORECASE)

# The four actions a table PERMISSIONS clause can govern, in the order
# SurrealDB reports them.
_PERMISSION_ACTIONS = ("select", "create", "update", "delete")

# Keywords that delimit clauses in a DEFINE TABLE statement.
_TABLE_KEYWORDS = [
    "SCHEMAFULL",
    "SCHEMALESS",
    "CHANGEFEED",
    "PERMISSIONS",
    "COMMENT",
    "TYPE",
    "AS",
    "DROP",
]


# Type names that take parameters in angle brackets: ``array<string>``,
# ``option<record<user>>``, ``set<int, 10>``, ``geometry<point>``. Only a
# ``<`` written right after one of them opens a bracket.
_GENERIC_TYPES = frozenset(
    {"array", "set", "option", "record", "geometry", "either", "references", "range", "table", "future", "function", "file"}
)

# Type names a cast can start with: ``<string> $value``, ``<array<int>> $v``.
_CAST_TYPES = _GENERIC_TYPES | frozenset(
    {
        "any",
        "bool",
        "bytes",
        "datetime",
        "decimal",
        "duration",
        "float",
        "int",
        "none",
        "null",
        "number",
        "object",
        "point",
        "regex",
        "string",
        "uuid",
    }
)

# Characters after which an operand is expected: a ``/`` there opens a regex
# literal (``= /x/``, ``(/x/``), never a division.
_REGEX_AFTER = frozenset("=([{,:!<>+-|&?")

# Words after which an operand is expected, so a ``/`` there opens a regex
# literal (``VALUE / a/``, ``WHERE name = /x/``).
_OPERAND_KEYWORDS = frozenset(
    {
        "AND",
        "ASSERT",
        "CONTAINS",
        "DEFAULT",
        "ELSE",
        "IF",
        "IN",
        "INSIDE",
        "IS",
        "NOT",
        "OR",
        "RETURN",
        "THEN",
        "VALUE",
        "WHERE",
    }
)

_IDENTIFIER_CHARS = re.compile(r"\w", re.ASCII)


def _quoted_end(text: str, start: int) -> int:
    """Return the index just past the string or identifier quoted at *start*.

    A single-quoted, double-quoted or backtick-quoted token closes at its own
    quote character; a backslash escapes the character after it, as SurrealDB
    reports them. An unterminated one runs to the end of the text.
    """
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == quote:
            return i + 1
        else:
            i += 1
    return len(text)


def _word_before(text: str, end: int) -> str:
    """Return the identifier ending right before *end* (empty when none)."""
    i = end
    while i > 0 and _IDENTIFIER_CHARS.match(text[i - 1]):
        i -= 1
    return text[i:end]


def _operand_expected(text: str, i: int) -> bool:
    """Whether an operand, not an operator, is expected at index *i*.

    True at the start of the text, after an operator or an opening bracket,
    and after a keyword such as ``WHERE`` or ``ASSERT``.
    """
    j = i
    while j > 0 and text[j - 1].isspace():
        j -= 1
    if j == 0:
        return True
    previous = text[j - 1]
    if previous in _REGEX_AFTER:
        return True
    word = _word_before(text, j)
    if not word:
        return False
    k = j - len(word)
    # `$where` or `a.if` is a name, not a keyword
    return word.upper() in _OPERAND_KEYWORDS and (k == 0 or text[k - 1] not in "$.:")


def _regex_literal_end(text: str, start: int) -> int:
    """Return the index just past the regex literal opening at *start*.

    Read as SurrealDB 3.x's lexer reads it: a backslash escapes the next
    character, whatever it is. So ``\\/`` is an escaped slash, and in
    ``/a\\\\/`` the second backslash is escaped and the final ``/`` closes
    the literal (3.x accepts that pattern and prints it back as is).

    Returns:
        The index after the closing ``/``, or -1 when the literal never closes
    """
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == "/":
            return i + 1
        else:
            i += 1
    return -1


def _opens_regex_literal(text: str, i: int) -> bool:
    """Whether the ``/`` at *i* opens a regex literal rather than dividing.

    SurrealDB reports a division as `` / ``, with whitespace on both sides.
    So a ``/`` where an operand is expected is a pattern (``= /x/``,
    ``VALUE / a/``), and so is one followed by anything but whitespace.
    """
    following = text[i + 1 : i + 2]
    return _operand_expected(text, i) or bool(following and not following.isspace())


def _type_bracket_end(text: str, start: int) -> int:
    """Return the index just past the type brackets opening at *start*.

    A ``<`` opens type brackets in two places only: right after a type name
    that takes parameters (``array<string>``), and as a cast, a ``<`` followed
    at once by a type name (``<string> $value``, ``<array<int>> $value``).
    Anywhere else it is an operator (``$value < 10``, ``<-edge``), and so is
    every ``>`` outside type brackets (``$value > 0``, ``->edge``).

    Returns:
        The index after the matching ``>``, or -1 when *start* is an operator
    """
    if _word_before(text, start).lower() not in _GENERIC_TYPES:
        cast_type = re.match(r"[a-z]+", text[start + 1 :])
        if cast_type is None or cast_type.group(0).lower() not in _CAST_TYPES:
            return -1
        if start > 0 and not _operand_expected(text, start):
            return -1
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch in "'\"`":
            i = _quoted_end(text, i)
            continue
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
            if depth == 0:
                return i + 1
        elif not (ch.isalnum() or ch in " \t\n_,|:.-{}[]"):
            # Not something a type is written with: `$`, `(`, `=`, `;`
            return -1
        i += 1
    return -1


def _top_level(text: str) -> Iterator[int]:
    """Yield the index of every character of *text* at the top level.

    The one SurrealQL scanner of this module. A character is at the top level
    when it sits outside any string or quoted identifier (single, double or
    backtick quotes, with backslash escapes), regex literal (``/…/``), type
    brackets (``array<…>``, a ``<type>`` cast) and ``()``, ``[]`` or ``{}``
    pair. The brackets themselves are not yielded.

    A ``<`` or ``>`` used as an operator is yielded like any other character:
    counting it as a bracket left ``ASSERT $value > 0`` open, which hid every
    clause after it (#273).

    Args:
        text: The text to scan

    Yields:
        Indices into *text*, in increasing order
    """
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in "'\"`":
            i = _quoted_end(text, i)
            continue
        if ch == "/" and _opens_regex_literal(text, i):
            end = _regex_literal_end(text, i)
            if end != -1:
                i = end
                continue
        elif ch == "<":
            end = _type_bracket_end(text, i)
            if end != -1:
                i = end
                continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth == 0:
            yield i
        i += 1


def _extract_clauses(body: str, keywords: list[str]) -> dict[str, str]:
    """Extract keyword-delimited clauses from a DEFINE statement body.

    Scans the body string left-to-right, splitting on recognized keywords.
    Each keyword's value extends until the next keyword or end-of-string.

    Args:
        body: The statement body after ``DEFINE FIELD name ON table``
              or ``DEFINE TABLE name``.
        keywords: Ordered list of recognized keywords.

    Returns:
        Dict mapping keyword (uppercase) to its value string (stripped).
        Boolean keywords like READONLY/FLEXIBLE have an empty string value.
    """
    clauses: dict[str, str] = {}
    remaining = body.strip()

    while remaining:
        remaining = remaining.strip()
        if not remaining:
            break

        matched = False
        for kw in keywords:
            if remaining.upper().startswith(kw):
                after = remaining[len(kw) :]
                # Must be followed by whitespace, end-of-string, or be a boolean keyword
                if after == "" or after[0] in (" ", "\t", "\n"):
                    # Find where the next keyword starts
                    value, rest = _consume_until_keyword(after.strip(), keywords)
                    clauses[kw] = value.strip()
                    remaining = rest
                    matched = True
                    break

        if not matched:
            # Skip unknown token
            parts = remaining.split(None, 1)
            remaining = parts[1] if len(parts) > 1 else ""

    return clauses


def _consume_until_keyword(text: str, keywords: list[str]) -> tuple[str, str]:
    """Consume text until the next recognized keyword boundary.

    Only a keyword at the top level of the text counts (see
    :func:`_top_level`), so ``string::concat(first_name, ' ', last_name)``,
    ``array<string>``, ``"it's"`` or ``/^[A-Za-z' -]+$/`` is not split, while
    ``$value > 0 COMMENT 'positive'`` is.

    Returns:
        (consumed_value, remaining_text)
    """
    for i in _top_level(text):
        # Only where a clause could actually start: after whitespace. Without
        # the left-hand check a keyword appearing inside an expression ended
        # the clause — `PERMISSIONS FOR select WHERE meta.type != NONE` was cut
        # at `type`, leaving the condition as `meta.` and the table type as
        # `!= none`.
        if i == 0 or text[i - 1] in (" ", "\t", "\n"):
            upper_rest = text[i : i + 16].upper()
            for kw in keywords:
                if upper_rest.startswith(kw):
                    after_kw = text[i + len(kw) :]
                    if after_kw == "" or after_kw[0] in (" ", "\t", "\n"):
                        return text[:i], text[i:]

    return text, ""


def _cut_field_permissions(body: str) -> str:
    """Cut a DEFINE FIELD body before its PERMISSIONS clause.

    ``FieldState`` does not model field permissions, and SurrealDB always
    reports the clause last. Its ``WHERE`` conditions name fields unescaped —
    ``FOR select WHERE type = 'public'`` — and the clause splitter cuts on any
    field keyword, so ``type`` there was read as a TYPE clause of
    ``= 'public', …``. The diff then saw a changed field on every run (#195).

    Only a clause start at the top level counts (see :func:`_top_level`): a
    quote or a bracket inside a regex literal such as ``/^[^"]+$/`` does not
    hide it (#273).

    Args:
        body: The statement body after ``DEFINE FIELD name ON table``

    Returns:
        The body up to the PERMISSIONS clause; all of it when there is none
    """
    for i in _top_level(body):
        if (i == 0 or body[i - 1] in (" ", "\t", "\n")) and _FIELD_PERMISSIONS_START.match(body, i):
            return body[:i]
    return body


def parse_define_field(statement: str) -> FieldState:
    """Parse a DEFINE FIELD statement into a FieldState.

    Examples::

        parse_define_field("DEFINE FIELD email ON users TYPE string")
        parse_define_field(
            "DEFINE FIELD full_name ON users TYPE string "
            "VALUE string::concat(first_name, ' ', last_name)"
        )

    Args:
        statement: Full DEFINE FIELD statement string (with or without
                   trailing semicolon).

    Returns:
        Populated FieldState instance.
    """
    stmt = statement.strip().rstrip(";").strip()

    # Extract field name and table from the prefix
    # Format: DEFINE FIELD [IF NOT EXISTS|OVERWRITE] <name> ON [TABLE] <table> ...
    match = re.match(
        r"DEFINE\s+FIELD\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s+ON\s+(?:TABLE\s+)?(\S+)\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE FIELD statement: {statement!r}")

    field_name = match.group(1)
    # table_name = match.group(2)  # Not stored in FieldState
    body = _cut_field_permissions(match.group(3))

    clauses = _extract_clauses(body, _FIELD_KEYWORDS)

    field_type = clauses.get("TYPE", "any")
    field_type_lower = field_type.lower()
    nullable = field_type_lower.startswith("option<") or "| null" in field_type_lower or field_type_lower.startswith("none |")

    # Normalize: unwrap option<T> to T (the nullable flag carries the info)
    if field_type_lower.startswith("option<") and field_type.endswith(">"):
        field_type = field_type[7:-1].strip()
    # SurrealDB 3.0: nullable fields reported as "none | T" instead of "option<T>"
    elif field_type_lower.startswith("none |"):
        field_type = field_type[6:].strip()
    flexible = "FLEXIBLE" in clauses
    readonly = "READONLY" in clauses
    encrypted = False

    # Parse VALUE clause
    value_expr = clauses.get("VALUE") or None
    if value_expr and "crypto::argon2::generate" in value_expr:
        encrypted = True
        value_expr = None  # Don't store the crypto expression as a computed value

    # Parse DEFAULT clause
    default = _parse_default_value(clauses.get("DEFAULT"))

    # Parse ASSERT clause
    assertion = clauses.get("ASSERT") or None

    # Parse COMMENT clause — single-quoted, or double-quoted when it holds an
    # apostrophe, with backslash escapes either way
    raw_comment = clauses.get("COMMENT")
    comment = parse_surql_string(raw_comment) if raw_comment else None

    # Parse REFERENCE clause (SurrealDB 3.0)
    reference = "REFERENCE" in clauses
    on_delete: str | None = None
    if reference:
        ref_body = clauses.get("REFERENCE", "").strip()
        # Extract ON DELETE strategy: ON DELETE CASCADE|REJECT|UNSET|IGNORE|THEN ...
        od_match = re.search(r"\bON\s+DELETE\s+(\w+)", ref_body, re.IGNORECASE)
        if od_match:
            on_delete = od_match.group(1).upper()

    return FieldState(
        name=field_name,
        field_type=field_type,
        nullable=nullable,
        default=default,
        assertion=assertion,
        encrypted=encrypted,
        flexible=flexible,
        readonly=readonly,
        value=value_expr,
        reference=reference,
        on_delete=on_delete,
        comment=comment,
    )


def _parse_default_value(raw: str | None) -> Any:
    """Parse a DEFAULT clause value into a Python object.

    A quoted text becomes a ``str``; an unquoted expression such as
    ``time::now()`` becomes a :class:`~surreal_orm.SurrealFunc`, so the two
    are rendered back differently and a text is never replayed as SurrealQL.
    """
    if raw is None or raw == "":
        return None

    raw = raw.strip()

    # None / NONE / NULL
    if raw.upper() in ("NONE", "NULL"):
        return None

    # Boolean
    if raw.lower() == "true":
        return True
    if raw.lower() == "false":
        return False

    # Quoted string, escapes decoded
    if len(raw) >= 2 and raw[0] in "'\"" and raw[-1] == raw[0]:
        return parse_surql_string(raw)

    # Integer
    try:
        return int(raw)
    except ValueError:
        pass

    # Float
    try:
        return float(raw)
    except ValueError:
        pass

    # Function call or expression (e.g., time::now()). Carried as a
    # SurrealFunc so it is re-emitted as an expression, while every plain str
    # is rendered back as a quoted text.
    return _default_expression(raw)


def _default_expression(raw: str) -> SurrealFunc:
    """Wrap an unquoted DEFAULT expression the server reported.

    ``SurrealFunc`` refuses a few keyword-and-semicolon shapes meant for
    hand-written values. This text is the server's own definition, already
    accepted by it, so it is carried as-is when that check would refuse it,
    through :func:`~surreal_orm.surreal_function._surreal_func_from_server`.

    Args:
        raw: The expression, as the server echoes it

    Returns:
        The expression, marked as such
    """
    try:
        return SurrealFunc(raw)
    except ValueError:
        # Written back as ``_surreal_func_from_server(...)``, so a migration
        # file generated from it does not run the refused check on import.
        return _surreal_func_from_server(raw)


def parse_define_table(statement: str) -> dict[str, Any]:
    """Parse a DEFINE TABLE statement into a dict.

    Returns a dict with keys compatible with TableState:
    ``name``, ``schema_mode``, ``table_type``, ``changefeed``,
    ``permissions``.

    Args:
        statement: Full DEFINE TABLE statement string.

    Returns:
        Dict with parsed table properties.
    """
    stmt = statement.strip().rstrip(";").strip()

    match = re.match(
        r"DEFINE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE TABLE statement: {statement!r}")

    table_name = match.group(1)
    body = match.group(2)

    clauses = _extract_clauses(body, _TABLE_KEYWORDS)

    # Schema mode
    schema_mode = "SCHEMAFULL"
    if "SCHEMALESS" in clauses:
        schema_mode = "SCHEMALESS"
    elif "SCHEMAFULL" in clauses:
        schema_mode = "SCHEMAFULL"

    # Table type from TYPE clause (e.g., TYPE NORMAL, TYPE RELATION)
    table_type = "normal"
    relation_in: str | None = None
    relation_out: str | None = None
    enforced = False
    if "TYPE" in clauses:
        raw_type = clauses["TYPE"].strip()
        upper_type = raw_type.upper()
        if upper_type.startswith("RELATION"):
            table_type = "relation"
            # Parse IN/OUT/ENFORCED from the rest of the TYPE clause
            rel_body = raw_type[len("RELATION") :].strip()
            in_match = re.search(r"\bIN\s+(.+?)(?:\s+OUT\b|\s+ENFORCED\b|$)", rel_body, re.IGNORECASE)
            if in_match:
                relation_in = in_match.group(1).strip()
            out_match = re.search(r"\bOUT\s+(.+?)(?:\s+ENFORCED\b|$)", rel_body, re.IGNORECASE)
            if out_match:
                relation_out = out_match.group(1).strip()
            if "ENFORCED" in rel_body.upper():
                enforced = True
        elif upper_type == "ANY":
            table_type = "any"
        else:
            table_type = upper_type.lower()

    # Changefeed
    changefeed = clauses.get("CHANGEFEED") or None
    if changefeed:
        changefeed = changefeed.split()[0]  # Just the duration part

    # Permissions
    permissions = _parse_permissions(clauses.get("PERMISSIONS"))

    # Comment — single-quoted, or double-quoted when it holds an apostrophe,
    # with backslash escapes either way
    raw_comment = clauses.get("COMMENT")
    comment = parse_surql_string(raw_comment) if raw_comment else None

    # Materialized view (AS SELECT ... or AS (SELECT ...))
    # We re-extract from the raw body because _extract_clauses may split on
    # ``AS`` tokens inside the view query itself (e.g. ``count() AS total``).
    view_query: str | None = None
    as_match = re.search(
        r"\bAS\s+(?:\(\s*)?(SELECT\b.+)",
        body,
        re.IGNORECASE | re.DOTALL,
    )
    if as_match:
        vq = as_match.group(1).strip()
        # Strip trailing parenthesis from AS (SELECT ...) form
        if vq.endswith(")"):
            vq = vq[:-1].strip()
        view_query = vq

    return {
        "name": table_name,
        "schema_mode": schema_mode,
        "table_type": table_type,
        "changefeed": changefeed,
        "permissions": permissions,
        "view_query": view_query,
        "relation_in": relation_in,
        "relation_out": relation_out,
        "enforced": enforced,
        "comment": comment,
    }


def _split_permission_groups(raw: str) -> list[str]:
    """Split a PERMISSIONS clause into its ``FOR ...`` groups.

    Scanning rather than matching a regex, so that a ``FOR`` inside a string,
    a regex literal or a parenthesised sub-expression does not start a new
    group, and a double-quoted ``"it's"`` does not open a string that runs to
    the end of the clause (#273). The regex this replaced also backtracked
    quadratically on a long run of ``FOR`` tokens.

    Args:
        raw: The clause body, without the ``PERMISSIONS`` keyword

    Returns:
        One string per group, each still starting with ``FOR``
    """
    groups: list[str] = []
    start: int | None = None

    for i in _top_level(raw):
        # A group starts at a `FOR` token: preceded by nothing, a separator or
        # whitespace, and followed by whitespace.
        if (
            raw[i : i + 3].upper() == "FOR"
            and (i == 0 or raw[i - 1] in " \t\n,")
            and i + 3 < len(raw)
            and raw[i + 3] in " \t\n"
        ):
            if start is not None:
                groups.append(raw[start:i])
            start = i

    if start is not None:
        groups.append(raw[start:])

    return groups


def _parse_permissions(raw: str | None) -> dict[str, str]:
    """Parse a PERMISSIONS clause into a dict of action → rule.

    A rule is either a condition expression or one of the keywords ``FULL`` /
    ``NONE``, kept uppercase so the renderer can tell them apart from an
    expression — ``FOR select WHERE FULL`` is not the same statement as
    ``FOR select FULL``: the first evaluates ``FULL`` as a field reference,
    gets ``NONE``, and denies.

    Handles formats like:
    - ``FULL`` → {"select": "FULL", "create": "FULL", ...}
    - ``NONE`` → {"select": "NONE", "create": "NONE", ...}
    - ``FOR select WHERE $auth.id = id, FOR create, update, delete NONE``
    """
    if raw is None or raw == "":
        return {}

    raw = raw.strip()
    if raw.upper() == "FULL":
        return dict.fromkeys(_PERMISSION_ACTIONS, "FULL")
    if raw.upper() == "NONE":
        return dict.fromkeys(_PERMISSION_ACTIONS, "NONE")

    permissions: dict[str, str] = {}
    for group in _split_permission_groups(raw):
        # Drop the leading FOR and the comma that separated this group from the
        # next one — it belongs to the clause, not to the expression.
        body = group[3:].strip().rstrip(",").strip()
        if not body:
            continue

        # Either `<actions> WHERE <condition>` or `<actions> FULL|NONE`.
        split = re.split(r"\s+WHERE\s+", body, maxsplit=1, flags=re.IGNORECASE)
        if len(split) == 2:
            actions_str, rule = split[0], split[1].strip()
        else:
            head, _, last = body.rpartition(" ")
            if last.upper() not in ("FULL", "NONE"):
                continue
            actions_str, rule = head, last.upper()

        for action in re.split(r"[,\s]+", actions_str.strip()):
            action = action.strip().lower()
            if action:
                permissions[action] = rule

    return permissions


def parse_define_index(statement: str) -> IndexState:
    """Parse a DEFINE INDEX statement into an IndexState.

    Handles standard, UNIQUE, FULLTEXT ANALYZER (with optional BM25 / HIGHLIGHTS),
    and HNSW vector index definitions.

    Args:
        statement: Full DEFINE INDEX statement string.

    Returns:
        Populated IndexState instance.
    """
    stmt = statement.strip().rstrip(";").strip()

    match = re.match(
        r"DEFINE\s+INDEX\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s+ON\s+(?:TABLE\s+)?(\S+)\s+(?:FIELDS|COLUMNS)\s+(.+)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE INDEX statement: {statement!r}")

    index_name = match.group(1)
    rest = match.group(3).strip()

    # Keywords that delimit the fields list from index-type flags
    _INDEX_KEYWORDS = [
        "UNIQUE",
        "FULLTEXT",
        "SEARCH",  # backward compat with v2.x definitions
        "HNSW",
        "DIMENSION",
        "DIST",
        "TYPE",
        "EFC",
        "BM25",
        "HIGHLIGHTS",
        "CONCURRENTLY",
        "COMMENT",
    ]

    # Find where the fields list ends by looking for the first keyword
    # at a proper word boundary (both before and after the keyword).
    upper_rest = rest.upper()
    fields_end = len(rest)
    for kw in _INDEX_KEYWORDS:
        pos = 0
        while pos < len(upper_rest):
            idx = upper_rest.find(kw, pos)
            if idx == -1:
                break
            # Check word boundary before the keyword
            before_ok = idx == 0 or upper_rest[idx - 1] in (" ", "\t", "\n", ",")
            # Check word boundary after the keyword
            after_idx = idx + len(kw)
            after_ok = after_idx >= len(upper_rest) or upper_rest[after_idx] in (" ", "\t", "\n", "(")
            if before_ok and after_ok and idx < fields_end:
                fields_end = idx
                break
            pos = idx + 1

    fields_str = rest[:fields_end].strip().rstrip(",")
    fields = [f.strip() for f in fields_str.split(",") if f.strip()]

    flags_str = rest[fields_end:]

    # Strip COMMENT clause before keyword detection so that comment
    # text like 'COMMENT "Uses HNSW for speed"' doesn't cause false
    # matches on keywords like UNIQUE, BM25, or HNSW.
    flags_str = re.sub(r"""COMMENT\s+(?:"[^"]*"|'[^']*')""", "", flags_str, flags=re.IGNORECASE)

    upper_flags = flags_str.upper()

    # ── Standard flags ──────────────────────────────────────────────
    unique = "UNIQUE" in upper_flags

    # ── Full-text search ────────────────────────────────────────────
    search_analyzer: str | None = None
    # SurrealDB 3.0 uses FULLTEXT ANALYZER; accept SEARCH ANALYZER for v2.x compat
    search_match = re.search(r"(?:FULLTEXT|SEARCH)\s+ANALYZER\s+(\S+)", flags_str, re.IGNORECASE)
    if search_match:
        search_analyzer = search_match.group(1)

    bm25: tuple[float, float] | bool | None = None
    bm25_match = re.search(r"BM25\s*\(\s*([\d.]+)\s*,\s*([\d.]+)\s*\)", flags_str, re.IGNORECASE)
    if bm25_match:
        bm25 = (float(bm25_match.group(1)), float(bm25_match.group(2)))
    elif "BM25" in upper_flags:
        bm25 = True

    highlights = "HIGHLIGHTS" in upper_flags

    # ── HNSW vector index ───────────────────────────────────────────
    hnsw = "HNSW" in upper_flags

    # Vector-specific parameters are only meaningful for HNSW indexes.
    dimension: int | None = None
    dist: str | None = None
    vector_type: str | None = None
    efc: int | None = None
    m_val: int | None = None

    if hnsw:
        dim_match = re.search(r"DIMENSION\s+(\d+)", flags_str, re.IGNORECASE)
        if dim_match:
            dimension = int(dim_match.group(1))

        dist_match = re.search(r"DIST\s+(\S+)", flags_str, re.IGNORECASE)
        if dist_match:
            dist = dist_match.group(1).upper()

        type_match = re.search(r"\bTYPE\s+(\S+)", flags_str, re.IGNORECASE)
        if type_match:
            vector_type = type_match.group(1).upper()

        efc_match = re.search(r"EFC\s+(\d+)", flags_str, re.IGNORECASE)
        if efc_match:
            efc = int(efc_match.group(1))

        m_match = re.search(r"\bM\s+(\d+)", flags_str, re.IGNORECASE)
        if m_match:
            m_val = int(m_match.group(1))

    concurrently = "CONCURRENTLY" in upper_flags

    return IndexState(
        name=index_name,
        fields=fields,
        unique=unique,
        search_analyzer=search_analyzer,
        bm25=bm25,
        highlights=highlights,
        hnsw=hnsw,
        dimension=dimension,
        dist=dist,
        vector_type=vector_type,
        efc=efc,
        m=m_val,
        concurrently=concurrently,
    )


def parse_define_access(statement: str) -> dict[str, Any]:
    """Parse a DEFINE ACCESS statement into a dict.

    Returns a dict with keys compatible with AccessState:
    ``name``, ``table``, ``signup_fields``, ``signin_where``,
    ``duration_token``, ``duration_session``, ``access_type``,
    ``duration_grant``.

    Supports both ``TYPE RECORD`` (user auth) and ``TYPE BEARER``
    (machine-to-machine API keys, SurrealDB 3.0+).

    Args:
        statement: Full DEFINE ACCESS statement string.

    Returns:
        Dict with parsed access properties.
    """
    stmt = statement.strip().rstrip(";").strip()

    # Try TYPE BEARER first (simpler, no SIGNUP/SIGNIN)
    bearer_match = re.match(
        r"DEFINE\s+ACCESS\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s+ON\s+DATABASE\s+TYPE\s+BEARER\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if bearer_match:
        access_name = bearer_match.group(1)
        body = bearer_match.group(2).strip()

        duration_grant = "30d"
        duration_session = "1h"

        grant_match = re.search(
            r"DURATION\s+FOR\s+GRANT\s+(\S+)\s*,\s*FOR\s+SESSION\s+(\S+)",
            body,
            re.IGNORECASE,
        )
        if grant_match:
            duration_grant = grant_match.group(1).rstrip(",")
            duration_session = grant_match.group(2)

        return {
            "name": access_name,
            "table": "",
            "signup_fields": {},
            "signin_where": "",
            "duration_token": "",
            "duration_session": duration_session,
            "access_type": "BEARER",
            "duration_grant": duration_grant,
        }

    # Try TYPE RECORD
    match = re.match(
        r"DEFINE\s+ACCESS\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s+ON\s+DATABASE\s+TYPE\s+RECORD\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE ACCESS statement: {statement!r}")

    access_name = match.group(1)
    body = match.group(2).strip()

    # Extract SIGNUP clause — content inside balanced parentheses
    signup_fields: dict[str, str] = {}
    table = ""
    signup_match = re.search(r"SIGNUP\s*\(", body, re.IGNORECASE)
    if signup_match:
        start = signup_match.end()
        content = _extract_balanced_parens(body, start - 1)
        # Parse: CREATE <table> SET field1 = $expr1, field2 = $expr2
        create_match = re.match(r"CREATE\s+(\S+)\s+SET\s+(.*)", content, re.IGNORECASE | re.DOTALL)
        if create_match:
            table = create_match.group(1)
            sets_str = create_match.group(2)
            for part in _split_set_clauses(sets_str):
                eq_idx = part.find("=")
                if eq_idx != -1:
                    field_name = part[:eq_idx].strip()
                    field_expr = part[eq_idx + 1 :].strip()
                    signup_fields[field_name] = field_expr

    # Extract SIGNIN clause
    signin_where = ""
    signin_match = re.search(r"SIGNIN\s*\(", body, re.IGNORECASE)
    if signin_match:
        content = _extract_balanced_parens(body, signin_match.end() - 1)
        # Parse: SELECT * FROM <table> WHERE <condition>
        where_match = re.search(r"WHERE\s+(.*)", content, re.IGNORECASE | re.DOTALL)
        if where_match:
            signin_where = where_match.group(1).strip()

    # Extract DURATION clause
    duration_token = "15m"
    duration_session = "12h"
    duration_match = re.search(
        r"DURATION\s+FOR\s+TOKEN\s+(\S+)\s*,\s*FOR\s+SESSION\s+(\S+)",
        body,
        re.IGNORECASE,
    )
    if duration_match:
        duration_token = duration_match.group(1)
        duration_session = duration_match.group(2)

    return {
        "name": access_name,
        "table": table,
        "signup_fields": signup_fields,
        "signin_where": signin_where,
        "duration_token": duration_token,
        "duration_session": duration_session,
        "access_type": "RECORD",
        "duration_grant": None,
    }


def _extract_balanced_parens(text: str, start: int) -> str:
    """Extract content inside balanced parentheses starting at ``text[start]``.

    Args:
        text: Full text.
        start: Index of the opening ``(``.

    Returns:
        Content between the outermost parentheses (exclusive).
    """
    if text[start] != "(":
        raise ValueError(f"Expected '(' at position {start}, got {text[start]!r}")

    depth = 0
    i = start
    while i < len(text):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
        i += 1

    return text[start + 1 :]


def _split_set_clauses(sets_str: str) -> list[str]:
    """Split SET clause assignments respecting parentheses.

    ``"email = $email, password = crypto::argon2::generate($password)"``
    → ``["email = $email", "password = crypto::argon2::generate($password)"]``
    """
    parts: list[str] = []
    depth = 0
    current: list[str] = []

    for ch in sets_str:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
            continue
        current.append(ch)

    if current:
        parts.append("".join(current).strip())

    return parts


def parse_define_analyzer(statement: str) -> dict[str, Any]:
    """Parse a DEFINE ANALYZER statement into a dict.

    Returns a dict with keys compatible with ``AnalyzerState``:
    ``name``, ``tokenizers``, ``filters``.

    Examples::

        parse_define_analyzer(
            "DEFINE ANALYZER my_analyzer TOKENIZERS blank, class "
            "FILTERS lowercase, snowball(english)"
        )
        # → {"name": "my_analyzer",
        #    "tokenizers": ["blank", "class"],
        #    "filters": ["lowercase", "snowball(english)"]}

    Args:
        statement: Full DEFINE ANALYZER statement string.

    Returns:
        Dict with parsed analyzer properties.
    """
    stmt = statement.strip().rstrip(";").strip()

    match = re.match(
        r"DEFINE\s+ANALYZER\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE ANALYZER statement: {statement!r}")

    analyzer_name = match.group(1)
    body = match.group(2).strip()

    tokenizers: list[str] = []
    filters: list[str] = []

    # Extract TOKENIZERS clause
    tok_match = re.search(r"TOKENIZERS\s+(.+?)(?:\s+FILTERS\b|\s+COMMENT\b|$)", body, re.IGNORECASE)
    if tok_match:
        raw = tok_match.group(1).strip()
        tokenizers = [t.strip() for t in raw.split(",") if t.strip()]

    # Extract FILTERS clause (may contain parenthesized args like snowball(english))
    filt_match = re.search(r"FILTERS\s+(.+?)(?:\s+COMMENT\b|$)", body, re.IGNORECASE)
    if filt_match:
        filters = _split_set_clauses(filt_match.group(1).strip())

    return {
        "name": analyzer_name,
        "tokenizers": tokenizers,
        "filters": filters,
    }


# ``DEFINE BUCKET`` and its optional modifier; the name follows.
_BUCKET_HEAD = re.compile(r"DEFINE\s+BUCKET\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?", re.IGNORECASE)

# A bare bucket name: anything up to whitespace (a name that is not an
# identifier comes in backticks).
_BUCKET_BARE_NAME = re.compile(r"[^\s`'\"]+")

# A clause keyword of DEFINE BUCKET, as a whole word.
_BUCKET_KEYWORD = re.compile(r"(READONLY|BACKEND|PERMISSIONS|COMMENT)(?=\s|$)", re.IGNORECASE)

# Where a bucket's permission expression ends: a top-level COMMENT followed by
# its string. ``$file.comment`` or ``'COMMENT x'`` is not one.
_BUCKET_COMMENT_START = re.compile(r"COMMENT\s+['\"]", re.IGNORECASE)


def _bucket_string(text: str, statement: str) -> tuple[str, str]:
    """Read the quoted string at the start of *text* (a BACKEND or COMMENT value).

    Returns:
        (value, remaining text)

    Raises:
        ValueError: *text* does not start with a closed string (E22)
    """
    if not text or text[0] not in "'\"":
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
    end = _quoted_end(text, 0)
    literal = text[:end]
    if len(literal) < 2 or literal[-1] != literal[0]:
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
    return parse_surql_string(literal), text[end:]


def _bucket_permission_rule(text: str, statement: str) -> tuple[str, str]:
    """Read ``FULL``, ``NONE`` or ``WHERE <expr>`` at the start of *text*.

    The expression runs to a top-level ``COMMENT '…'`` or the end; quotes,
    brackets and regex literals are skipped (:func:`_top_level`), so a
    ``COMMENT`` inside a string does not cut it.

    Returns:
        (``"FULL"`` / ``"NONE"`` / the expression without ``WHERE``, remaining text)

    Raises:
        ValueError: no rule, or an empty expression (E22)
    """
    keyword = re.match(r"(FULL|NONE)(?=\s|$)", text, re.IGNORECASE)
    if keyword:
        return keyword.group(1).upper(), text[keyword.end() :]
    where = re.match(r"WHERE(?=\s|$)", text, re.IGNORECASE)
    if not where:
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
    expression = text[where.end() :]
    cut = len(expression)
    for i in _top_level(expression):
        if i > 0 and expression[i - 1].isspace() and _BUCKET_COMMENT_START.match(expression, i):
            cut = i
            break
    rule = expression[:cut].strip()
    if not rule:
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
    return rule, expression[cut:]


def parse_define_bucket(statement: str) -> BucketState:
    """Parse a DEFINE BUCKET statement into a BucketState.

    Experimental: follows SurrealDB's experimental ``files`` capability.
    Buckets exist only on a server started with ``--allow-experimental=files``.

    Reads what ``INFO FOR DB`` reports under ``buckets`` — clauses in the
    order ``READONLY BACKEND PERMISSIONS COMMENT``, ``PERMISSIONS FULL`` when
    none was given, a comment holding ``'`` in double quotes — and what
    :class:`~surreal_orm.migrations.operations.DefineBucket` writes. Also
    accepted: ``OVERWRITE`` / ``IF NOT EXISTS``, the clauses in any order, a
    bare or backticked name (unescaped), either quote style. No
    ``PERMISSIONS`` clause reads as ``"FULL"``; a ``WHERE`` rule is kept as
    written, without the keyword. ``BACKEND 'global://'`` (the global bucket)
    and no ``BACKEND`` clause both read as ``None``.

    Examples::

        parse_define_bucket(
            "DEFINE BUCKET avatars BACKEND 'memory' "
            "PERMISSIONS WHERE $action INSIDE ['get', 'head'] COMMENT \"it's\""
        )
        # → BucketState(name="avatars", backend="memory", readonly=False,
        #               permissions="$action INSIDE ['get', 'head']", comment="it's")

    Args:
        statement: Full DEFINE BUCKET statement string.

    Returns:
        Populated BucketState instance.

    Raises:
        ValueError: *statement* is not a DEFINE BUCKET statement, or holds text
            this parser does not know
    """
    stmt = statement.strip()
    if stmt.endswith(";"):
        stmt = stmt[:-1].rstrip()
    head = _BUCKET_HEAD.match(stmt)
    if not head:
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
    rest = stmt[head.end() :]
    if rest.startswith("`"):
        end = _quoted_end(rest, 0)
        if end < 2 or rest[end - 1] != "`":
            raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
        name = unescape_record_id(rest[:end])
    else:
        bare = _BUCKET_BARE_NAME.match(rest)
        if not bare:
            raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
        end = bare.end()
        name = bare.group(0)
    rest = rest[end:]
    if rest and not rest[0].isspace():
        raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")

    state = BucketState(name=name)
    rest = rest.strip()
    while rest:
        clause = _BUCKET_KEYWORD.match(rest)
        if not clause:
            raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
        keyword = clause.group(1).upper()
        rest = rest[clause.end() :].lstrip()
        if keyword == "READONLY":
            state.readonly = True
        elif keyword == "PERMISSIONS":
            # The rule ends at whitespace or at the end, by construction
            state.permissions, rest = _bucket_permission_rule(rest, statement)
        else:
            value, rest = _bucket_string(rest, statement)
            if rest and not rest[0].isspace():
                raise ValueError(f"Not a DEFINE BUCKET statement: {statement!r}")
            if keyword == "BACKEND":
                state.backend = normalize_bucket_backend(value)
            else:
                state.comment = value
        rest = rest.strip()
    return state


def parse_define_event(statement: str) -> EventState:
    """Parse a DEFINE EVENT statement into an EventState.

    Examples::

        parse_define_event(
            "DEFINE EVENT audit_create ON users "
            "WHEN $event = 'CREATE' "
            "THEN (CREATE audit_log SET table = 'users', action = 'create')"
        )

    Args:
        statement: Full DEFINE EVENT statement string.

    Returns:
        Populated EventState instance.
    """
    stmt = statement.strip().rstrip(";").strip()

    match = re.match(
        r"DEFINE\s+EVENT\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(\S+)\s+ON\s+(?:TABLE\s+)?(\S+)\s*(.*)",
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE EVENT statement: {statement!r}")

    event_name = match.group(1)
    table_name = match.group(2)
    body = match.group(3).strip()

    # Extract WHEN clause — everything between WHEN and THEN
    when_match = re.search(r"\bWHEN\s+(.+?)\s+THEN\b", body, re.IGNORECASE | re.DOTALL)
    when = when_match.group(1).strip() if when_match else ""

    # Extract THEN clause — content inside parentheses after THEN
    then_match = re.search(r"\bTHEN\s*\(", body, re.IGNORECASE)
    then = ""
    if then_match:
        then = _extract_balanced_parens(body, then_match.end() - 1)
    else:
        # THEN without parens (single statement)
        then_alt = re.search(r"\bTHEN\s+(.+?)(?:\s+COMMENT\b|$)", body, re.IGNORECASE | re.DOTALL)
        if then_alt:
            then = then_alt.group(1).strip()

    return EventState(
        name=event_name,
        table=table_name,
        when=when,
        then=then,
    )


def parse_define_api(statement: str) -> ApiState:
    """Parse a DEFINE API statement into an ApiState (SurrealDB 3.0+).

    Handles both the current SurrealDB 3.0 syntax (quoted path, ``FOR method``,
    ``THEN { ... }``) and the legacy syntax used in earlier betas (unquoted path,
    ``METHOD``, ``THEN (...)``).

    Examples::

        parse_define_api(
            'DEFINE API "/users/list" FOR get '
            'THEN { SELECT * FROM users; }'
        )

    Args:
        statement: Full DEFINE API statement string.

    Returns:
        Populated ApiState instance.
    """
    stmt = statement.strip().rstrip(";").strip()

    # Match both quoted and unquoted API names
    match = re.match(
        r'DEFINE\s+API\s+(?:IF\s+NOT\s+EXISTS\s+|OVERWRITE\s+)?(?:"([^"]+)"|(\S+))\s*(.*)',
        stmt,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        raise ValueError(f"Cannot parse DEFINE API statement: {statement!r}")

    api_name = match.group(1) or match.group(2)
    body = match.group(3).strip()

    # Extract FOR clause — SurrealDB 3.0 uses FOR for HTTP methods
    method: str | None = None
    for_match = re.search(r"\bFOR\s+(get|post|put|patch|delete)\b", body, re.IGNORECASE)
    if for_match:
        method = for_match.group(1).lower()

    # Legacy: Extract METHOD clause (older beta syntax)
    if method is None:
        method_match = re.search(r"\bMETHOD\s+(GET|POST|PUT|PATCH|DELETE)\b", body, re.IGNORECASE)
        if method_match:
            method = method_match.group(1).lower()

    # Extract THEN clause — try curly braces first (SurrealDB 3.0), then parens (legacy)
    handler = ""
    then_brace = re.search(r"\bTHEN\s*\{", body, re.IGNORECASE)
    if then_brace:
        handler = _extract_balanced_braces(body, then_brace.end() - 1)
    else:
        then_paren = re.search(r"\bTHEN\s*\(", body, re.IGNORECASE)
        if then_paren:
            handler = _extract_balanced_parens(body, then_paren.end() - 1)
        else:
            then_alt = re.search(
                r"\bTHEN\s+(.+?)(?:\s+COMMENT\b|\s+PERMISSIONS\b|$)",
                body,
                re.IGNORECASE | re.DOTALL,
            )
            if then_alt:
                handler = then_alt.group(1).strip()

    # Extract MIDDLEWARE clause
    middleware: list[str] = []
    mw_match = re.search(
        r"\bMIDDLEWARE\s+(.+?)(?:\s+THEN\b|\s+PERMISSIONS\b|\s+COMMENT\b|$)",
        body,
        re.IGNORECASE,
    )
    if mw_match:
        middleware = [m.strip() for m in mw_match.group(1).split(",") if m.strip()]

    # Extract PERMISSIONS clause
    permissions: str | None = None
    perm_match = re.search(
        r"\bPERMISSIONS\s+(.+?)(?:\s+COMMENT\b|$)",
        body,
        re.IGNORECASE | re.DOTALL,
    )
    if perm_match:
        permissions = perm_match.group(1).strip()

    return ApiState(
        name=api_name,
        method=method,
        handler=handler,
        middleware=middleware,
        permissions=permissions,
    )


def _extract_balanced_braces(text: str, start: int) -> str:
    """Extract content between balanced curly braces starting at *start*."""
    depth = 0
    i = start
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i].strip().rstrip(";").strip()
        i += 1
    return text[start + 1 :].strip().rstrip(";").strip()


def parse_define_config_graphql(statement: str) -> GraphQLConfigState:
    """
    Parse a ``DEFINE CONFIG GRAPHQL`` statement (SurrealDB 3.0+).

    Examples::

        DEFINE CONFIG GRAPHQL TABLES AUTO FUNCTIONS AUTO;
        DEFINE CONFIG GRAPHQL TABLES INCLUDE users, orders FUNCTIONS NONE;
        DEFINE CONFIG GRAPHQL TABLES EXCLUDE audit_log FUNCTIONS AUTO;

    Returns:
        A :class:`GraphQLConfigState` with parsed modes and table/function lists.
    """
    stmt = statement.strip().rstrip(";").strip()

    # Extract TABLES clause
    tables_mode = "AUTO"
    tables_list: list[str] = []
    tables_match = re.search(
        r"\bTABLES\s+(AUTO|NONE|INCLUDE|EXCLUDE)(?:\s+(.+?))?(?:\s+FUNCTIONS\b|$)",
        stmt,
        re.IGNORECASE,
    )
    if tables_match:
        tables_mode = tables_match.group(1).upper()
        if tables_match.group(2) and tables_mode in ("INCLUDE", "EXCLUDE"):
            tables_list = [t.strip() for t in tables_match.group(2).split(",") if t.strip()]

    # Extract FUNCTIONS clause
    functions_mode = "AUTO"
    functions_list: list[str] = []
    functions_match = re.search(
        r"\bFUNCTIONS\s+(AUTO|NONE|INCLUDE|EXCLUDE)(?:\s+(.+?))?(?:\s+COMMENT\b|$)",
        stmt,
        re.IGNORECASE,
    )
    if functions_match:
        functions_mode = functions_match.group(1).upper()
        if functions_match.group(2) and functions_mode in ("INCLUDE", "EXCLUDE"):
            functions_list = [f.strip() for f in functions_match.group(2).split(",") if f.strip()]

    return GraphQLConfigState(
        tables_mode=tables_mode,
        tables_list=tables_list,
        functions_mode=functions_mode,
        functions_list=functions_list,
    )


__all__ = [
    "parse_define_access",
    "parse_define_analyzer",
    "parse_define_api",
    "parse_define_config_graphql",
    "parse_define_event",
    "parse_define_field",
    "parse_define_index",
    "parse_define_table",
]
