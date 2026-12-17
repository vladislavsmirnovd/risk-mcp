"""MCP round trip: what a client sees, in process, over stdio and over Streamable HTTP."""
import http.client
import json
import socket
import subprocess
import sys
import time

import pytest
from mcp import Client, MCPError, StdioServerParameters

from risk_mcp import __version__
from risk_mcp.resources import COLUMNS, GLOSSARY
from risk_mcp.server import create_server

TOOLS = {"query_loans", "vintage_curve", "score_applicant", "cutoff_npv", "fx_var", "fx_limit", "classify_complaint", "complaint_spikes"}
RESOURCES = {"project://credit/readme", "project://fx/readme", "project://complaints/readme", "schema://loans", "glossary://risk"}
PROMPTS = {"risk_committee_memo", "explain_metric"}


async def check_surface(c: Client) -> None:
    assert {t.name for t in (await c.list_tools()).tools} == TOOLS
    assert {str(r.uri) for r in (await c.list_resources()).resources} == RESOURCES
    assert {p.name for p in (await c.list_prompts()).prompts} == PROMPTS


async def test_ping():
    async with Client(create_server(with_ping=True)) as c:
        assert "ping" in {t.name for t in (await c.list_tools()).tools}
        assert (await c.call_tool("ping", {})).content[0].text == f"risk-mcp {__version__}"


async def test_surface_in_process(client):
    await check_surface(client)


async def test_every_tool_is_documented_and_read_only(client):
    for t in (await client.list_tools()).tools:
        assert t.annotations.read_only_hint is True
        assert t.output_schema, f"{t.name} has no structured output"
        assert "Use it" in t.description
        for arg, spec in t.input_schema["properties"].items():
            assert spec.get("description"), f"{t.name}.{arg} has no description"


async def test_surface_over_stdio():
    async with Client(StdioServerParameters(command=sys.executable, args=["-m", "risk_mcp.server"])) as c:
        await check_surface(c)
        r = await c.call_tool("fx_limit", {"capital_usd": 50_000_000})
        assert r.structured_content["static_limit_usd"] == 9_000_000


def post_initialize(port: int, host: str) -> int:
    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}}
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request("POST", "/mcp", json.dumps(body), {"Host": host, "Content-Type": "application/json",
                                                 "Accept": "application/json, text/event-stream"})
    return c.getresponse().status


async def test_surface_over_http():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # 0.0.0.0 as in the Docker image: the Host check must stay on there too.
    proc = subprocess.Popen([sys.executable, "-m", "risk_mcp.server", "--transport", "http", "--host", "0.0.0.0", "--port", str(port)])
    try:
        for _ in range(120):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.25)
        async with Client(f"http://127.0.0.1:{port}/mcp") as c:
            await check_surface(c)
            r = await c.call_tool("complaint_spikes", {"month_from": "2025-01", "month_to": "2025-01"})
            assert r.structured_content["n_alerts"] == 4
        assert post_initialize(port, f"localhost:{port}") == 200
        assert post_initialize(port, "evil.example") == 421
    finally:
        proc.terminate()
        proc.wait(10)


async def read(c: Client, uri: str) -> str:
    return (await c.read_resource(uri)).contents[0].text


@pytest.mark.parametrize("uri,expected", [
    ("project://credit/readme", "Credit risk strategy"), ("project://fx/readme", "USD/MXN"),
    ("project://complaints/readme", "complaints"), ("schema://loans", "| fico_range_low | DOUBLE |"),
    ("glossary://risk", "Expected shortfall"),
])
async def test_each_resource_reads(client, uri, expected):
    assert expected in await read(client, uri)


async def test_schema_describes_every_column(client):
    rows = [ln.split("|") for ln in (await read(client, "schema://loans")).splitlines() if ln.startswith("| ")][1:]
    assert {r[1].strip() for r in rows} == set(COLUMNS)
    assert all(r[3].strip() for r in rows)


async def test_glossary_has_the_metrics_of_the_spec():
    assert list(GLOSSARY) == ["PD", "LGD", "EAD", "Gini", "PSI", "VaR", "ES", "Kupiec", "macro-F1"]


async def test_prompts_expand(client):
    memo = (await client.get_prompt("risk_committee_memo", {"topic": "credit"})).messages[0].content.text
    assert "cutoff_npv" in memo and "fx_var" not in memo
    for name in GLOSSARY:
        assert GLOSSARY[name] in (await client.get_prompt("explain_metric", {"name": name})).messages[0].content.text


async def test_prompt_rejects_unknown_topic(server):
    async with Client(server) as c:
        with pytest.raises(MCPError):
            await c.get_prompt("risk_committee_memo", {"topic": "weather"})
