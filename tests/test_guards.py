"""SQL guard: malicious queries, harmless look-alikes, limits; range checks."""
import datetime as dt

import duckdb
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from risk_mcp import guards
from risk_mcp.tools import credit

MALICIOUS = [
    "DROP TABLE loans",
    "SELECT 1 FROM loans; DROP TABLE loans",
    "ATTACH '/tmp/evil.db' AS evil",
    "COPY loans TO '/tmp/stolen.csv'",
    "PRAGMA database_list",
    "INSTALL httpfs",
    "LOAD httpfs",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT content FROM read_text('/etc/hosts')",
    "/* SELECT */ DELETE FROM loans",
    "WITH x AS (SELECT * FROM duckdb_settings()) SELECT * FROM x",
    "SELECT * FROM information_schema.tables",
    "SELECT (SELECT count(*) FROM glob('/Users/*')) FROM loans",
    "SET memory_limit='100GB'",
    "EXPLAIN ANALYZE SELECT * FROM loans",
    "CREATE TABLE t AS SELECT * FROM loans",
]


@pytest.mark.parametrize("sql", MALICIOUS)
def test_malicious_sql_is_rejected(sql):
    with pytest.raises(ToolError):
        credit.run_select(sql)
    assert credit.loans_db().cursor().execute("SELECT count(*) FROM loans").fetchone()[0] == 589_488


@pytest.mark.parametrize("sql", [
    "COPY (SELECT 1) TO '/tmp/risk_mcp_should_not_exist.csv'", "SELECT * FROM read_text('/etc/hosts')",
    "ATTACH '/tmp/x.db' AS x", "INSTALL httpfs", "SET enable_external_access=true",
])
def test_second_layer_connection_is_locked(sql):
    """Even if the guard were bypassed, the connection itself refuses files, extensions and settings."""
    with pytest.raises(duckdb.Error):
        credit.loans_db().cursor().execute(sql).fetchall()


@pytest.mark.parametrize("sql", [
    "SELECT count(*) AS n FROM loans",
    "select grade, avg(bad) from loans group by 1 order by 1;",
    "WITH g AS (SELECT grade, bad FROM loans) SELECT grade, sum(bad) FROM g GROUP BY 1",
    "SELECT count(*) FROM loans WHERE purpose = 'drop; table'",
    "SELECT count(*) AS n FROM loans -- how many loans",
    "-- count\nSELECT count(*) FROM loans l JOIN (SELECT DISTINCT grade FROM loans) g ON l.grade = g.grade",
])
def test_normal_queries_pass(sql):
    assert credit.run_select(sql).row_count >= 1


def test_row_limit_is_added():
    r = credit.run_select("SELECT id FROM loans")
    assert r.row_count == 500 and r.truncated
    assert not credit.run_select("SELECT id FROM loans LIMIT 500").truncated


def test_slow_query_is_stopped():
    with pytest.raises(ToolError, match="stopped after"):
        credit.run_select("SELECT sum(a.dti * b.dti) FROM loans a, loans b, loans c", timeout_s=0.5)


def test_sql_error_names_the_problem():
    with pytest.raises(ToolError, match="schema://loans"):
        credit.run_select("SELECT no_such_column FROM loans")


def test_range_messages_say_how_to_fix():
    lo, hi = dt.date(2015, 1, 2), dt.date(2026, 12, 14)
    with pytest.raises(ToolError, match="on or after 2015-01-02"):
        guards.check_date("start", "2010-01-01", lo, hi)
    with pytest.raises(ToolError, match="YYYY-MM-DD"):
        guards.check_date("start", "01/02/2020", lo, hi)
    with pytest.raises(ToolError, match="Write 0.99 for 99%"):
        guards.check_level(99)
    assert guards.check_quarter("q", "2014 q1", "2012Q1", "2015Q4") == "2014Q1"
