"""Input guards. Every failure is a ToolError: the model gets `is_error` and one sentence that says how to fix the call.

The SQL guard has two layers. This module parses the query and allows one SELECT over the `loans` table. The
connection in tools/credit.py is locked too (no file or network access, configuration frozen).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Iterator

import duckdb
from mcp.server.mcpserver.exceptions import ToolError

from .config import load_config

LIMITS = load_config()["limits"]
ALLOWED_TABLES = {"loans"}
ALLOWED_TABLE_FUNCTIONS = {"range", "generate_series", "unnest"}
FORBIDDEN = ("ATTACH", "DETACH", "COPY", "EXPORT", "IMPORT", "PRAGMA", "INSTALL", "LOAD", "SET", "RESET", "CALL",
             "INSERT", "UPDATE", "DELETE", "MERGE", "TRUNCATE", "CREATE", "ALTER", "DROP", "EXPLAIN", "DESCRIBE",
             "SHOW", "SUMMARIZE", "USE", "VACUUM", "CHECKPOINT", "EXECUTE", "PREPARE", "BEGIN", "COMMIT", "ROLLBACK")


# ---------- SQL ----------

def _walk(node: Any) -> Iterator[dict]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _cte_names(tree: dict) -> set[str]:
    names = set()
    for n in _walk(tree):
        for entry in (n.get("cte_map") or {}).get("map", []) if isinstance(n.get("cte_map"), dict) else []:
            names.add(str(entry.get("key", "")).lower())
    return names


def check_sql(sql: str) -> str:
    """Return the query without a trailing semicolon, or raise ToolError if it is not one plain SELECT on `loans`."""
    text = sql.strip()
    if not text:
        raise ToolError("sql is empty. Send one SELECT, for example: SELECT count(*) AS n FROM loans")
    if len(text) > LIMITS["sql_max_chars"]:
        raise ToolError(f"sql is too long ({len(text)} characters, the limit is {LIMITS['sql_max_chars']}).")
    text = re.sub(r";\s*$", "", text)

    bare = re.sub(r"--[^\n]*|/\*.*?\*/", " ", text, flags=re.S).strip()
    first = (re.match(r"[A-Za-z]+", bare) or [""])[0].upper()
    if first in FORBIDDEN:
        raise ToolError(f"{first} is not allowed: this tool is read-only. Send one SELECT on the loans table.")
    try:
        statements = duckdb.extract_statements(text)
    except duckdb.Error as e:
        raise ToolError(f"SQL syntax error: {_first_line(e)}") from None
    if len(statements) != 1:
        raise ToolError(f"Send exactly one SELECT statement; got {len(statements)}. Remove the semicolons.")
    if statements[0].type != duckdb.StatementType.SELECT or first not in ("SELECT", "WITH"):
        raise ToolError("Only SELECT (or WITH ... SELECT) is allowed. Send one SELECT on the loans table.")

    # The parser's own tree, so that comments, quoting or odd spacing cannot hide a table or a function.
    tree = json.loads(duckdb.execute("SELECT json_serialize_sql(?::VARCHAR)", [text]).fetchone()[0])
    if tree.get("error"):
        raise ToolError("Only a plain SELECT is allowed. Send one SELECT on the loans table.")
    tables = ALLOWED_TABLES | _cte_names(tree)
    for node in _walk(tree):
        if node.get("type") == "BASE_TABLE":
            name = str(node.get("table_name", "")).lower()
            if name not in tables or node.get("schema_name") or node.get("catalog_name"):
                raise ToolError(f"Table {name!r} is not available. The only table is loans "
                                "(columns: read the resource schema://loans).")
        elif node.get("type") == "TABLE_FUNCTION":
            fn = str((node.get("function") or {}).get("function_name", "")).lower()
            if fn not in ALLOWED_TABLE_FUNCTIONS:
                raise ToolError(f"Function {fn}() is not allowed: files and system tables are off limits. "
                                "Query the loans table.")
    return text


def _first_line(e: Exception) -> str:
    """The useful first lines of a DuckDB message: the error and its 'Candidate bindings' hint, without the SQL echo."""
    lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
    keep = [ln for ln in lines if not ln.startswith(("LINE", "^"))]
    return " ".join(keep)[:400]


def sql_error(e: duckdb.Error) -> ToolError:
    hint = " Column names are in the resource schema://loans." if "not found" in str(e) else ""
    return ToolError(f"SQL error: {_first_line(e)}{hint}")


# ---------- ranges ----------

def check_range(name: str, value: float, lo: float, hi: float, hint: str = "") -> float:
    if not lo <= value <= hi:
        raise ToolError(f"{name} must be between {lo:g} and {hi:g}, got {value:g}.{' ' + hint if hint else ''}")
    return value


def check_level(level: float) -> float:
    hint = f"Write {level / 100:g} for {level:g}%." if 90 <= level <= 99.9 else "Write 0.99 for 99%."
    return check_range("level", level, LIMITS["level_min"], LIMITS["level_max"], hint)


def check_date(name: str, value: str, lo: dt.date, hi: dt.date) -> dt.date:
    try:
        d = dt.date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(f"{name} must be a date written YYYY-MM-DD, for example {lo}; got {value!r}.") from None
    if d < lo:
        raise ToolError(f"{name} must be on or after {lo}, got {d}. The data covers {lo} to {hi}.")
    if d > hi:
        raise ToolError(f"{name} must be on or before {hi}, got {d}. The data covers {lo} to {hi}.")
    return d


def check_month(name: str, value: str, lo: str, hi: str) -> str:
    v = value.strip()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", v):
        raise ToolError(f"{name} must be a month written YYYY-MM, for example {lo}; got {value!r}.")
    if not lo <= v <= hi:
        raise ToolError(f"{name} must be between {lo} and {hi}, got {v}.")
    return v


def check_quarter(name: str, value: str, lo: str, hi: str) -> str:
    """Accepts 2014Q1, 2014-Q1, '2014 Q1'; returns 2014Q1."""
    v = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"\d{4}Q[1-4]", v):
        raise ToolError(f"{name} must be a quarter written like {lo}; got {value!r}.")
    if not lo <= v <= hi:
        raise ToolError(f"{name} must be between {lo} and {hi}, got {v}.")
    return v


def check_order(name_from: str, a, name_to: str, b) -> None:
    if a > b:
        raise ToolError(f"{name_from} ({a}) must not be after {name_to} ({b}). Swap them.")
