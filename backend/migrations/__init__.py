"""PostgreSQL-only SQL assets applied by Alembic revision ``002_postgres_hardening``.

SQLite (tests, local dev) never executes these files: the revision checks the
dialect first and returns as a no-op. Keeping the DDL as ``.sql`` files rather
than Python strings means the same text can be reviewed, diffed and replayed by
a DBA with ``psql -f`` when a migration must be applied out of band.

Usage from the revision::

    from migrations import iter_statements, sql_path

    for statement in iter_statements(sql_path("002_foreign_keys.sql")):
        op.execute(statement)

``iter_statements`` understands the PostgreSQL lexical details that make naive
``sql.split(";")`` unsafe: single-quoted strings, double-quoted identifiers,
``--`` line comments, ``/* */`` block comments and ``$$`` / ``$tag$`` dollar
quoted bodies (every ``DO`` block and trigger function uses one).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

#: Directory holding the forward DDL.
SQL_DIR = Path(__file__).resolve().parent / "sql"
#: Directory holding the rollback DDL.
DOWN_DIR = SQL_DIR / "down"

_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


def sql_path(name: str) -> Path:
    """Return the absolute path of a forward SQL asset."""

    return SQL_DIR / name


def down_path(name: str) -> Path:
    """Return the absolute path of a rollback SQL asset."""

    return DOWN_DIR / name


def split_statements(sql: str) -> list[str]:
    """Split a PostgreSQL script into individual statements.

    Semicolons inside strings, comments and dollar-quoted bodies do not split.
    Comment-only fragments (for example a trailing ``-- 说明`` line) are dropped
    so callers never send an empty query to the driver.
    """

    statements: list[str] = []
    buffer: list[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        nxt = sql[index + 1] if index + 1 < length else ""

        # -- line comment
        if char == "-" and nxt == "-":
            end = sql.find("\n", index)
            if end == -1:
                buffer.append(sql[index:])
                index = length
            else:
                buffer.append(sql[index : end + 1])
                index = end + 1
            continue

        # /* block comment */
        if char == "/" and nxt == "*":
            end = sql.find("*/", index + 2)
            if end == -1:
                buffer.append(sql[index:])
                index = length
            else:
                buffer.append(sql[index : end + 2])
                index = end + 2
            continue

        # 'single quoted string' ('' is an escaped quote)
        if char == "'":
            start = index
            index += 1
            while index < length:
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            buffer.append(sql[start:index])
            continue

        # "quoted identifier"
        if char == '"':
            start = index
            index += 1
            while index < length:
                if sql[index] == '"':
                    if index + 1 < length and sql[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            buffer.append(sql[start:index])
            continue

        # $tag$ ... $tag$ dollar quoted body
        if char == "$":
            match = _DOLLAR_TAG_RE.match(sql, index)
            if match is not None:
                tag = match.group(0)
                start = index
                end = sql.find(tag, match.end())
                if end == -1:
                    index = length
                else:
                    index = end + len(tag)
                buffer.append(sql[start:index])
                continue

        if char == ";":
            _flush(buffer, statements)
            buffer = []
            index += 1
            continue

        buffer.append(char)
        index += 1

    _flush(buffer, statements)
    return statements


def _flush(buffer: list[str], statements: list[str]) -> None:
    statement = "".join(buffer).strip()
    if not statement:
        return
    stripped = _strip_comments(statement)
    if stripped:
        statements.append(statement)


def _strip_comments(statement: str) -> str:
    """Return the statement with comment lines removed, for emptiness checks."""

    return "\n".join(
        line for line in statement.splitlines() if not line.strip().startswith("--")
    ).strip()


def iter_statements(path: Path) -> Iterator[str]:
    """Yield executable statements from one ``.sql`` asset."""

    for statement in split_statements(path.read_text(encoding="utf-8")):
        yield statement


__all__ = [
    "DOWN_DIR",
    "SQL_DIR",
    "down_path",
    "iter_statements",
    "split_statements",
    "sql_path",
]