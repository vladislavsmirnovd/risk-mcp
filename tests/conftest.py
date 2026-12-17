import re

import pytest
from mcp import Client

from risk_mcp.server import create_server


@pytest.fixture(scope="session")
def server():
    return create_server()


class InProcessClient:
    """Opens an in-memory MCP connection for each call. A connection held by a fixture does not work here:
    pytest-asyncio tears fixtures down in another task than the one that opened them, which anyio forbids."""

    def __init__(self, server):
        self._server = server

    def __getattr__(self, method):
        async def call(*args, **kwargs):
            async with Client(self._server, raise_exceptions=True) as c:
                return await getattr(c, method)(*args, **kwargs)
        return call


@pytest.fixture
def client(server):
    return InProcessClient(server)


def text(result) -> str:
    return " ".join(b.text for b in result.content if b.type == "text")


async def fails(client, tool: str, args: dict) -> str:
    """Call a tool with bad input; check the MCP error flag and that nothing internal leaks. Returns the message."""
    r = await client.call_tool(tool, args)
    assert r.is_error, f"{tool}({args}) should fail"
    msg = text(r)
    assert not re.search(r'Traceback|File "|\.py\b(?!dantic)|/Users/|site-packages', msg), msg
    assert msg != f"Error executing tool {tool}", "an unexpected crash instead of a helpful message"
    return msg


async def ok(client, tool: str, args: dict) -> dict:
    r = await client.call_tool(tool, args)
    assert not r.is_error, text(r)
    return r.structured_content
