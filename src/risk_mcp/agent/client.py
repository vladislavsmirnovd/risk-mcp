"""MCP side of the agent: starts the server over stdio, lists what it offers, executes calls."""
from __future__ import annotations

import base64
import json
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from mcp import Client, MCPError, StdioServerParameters
from mcp.types import Tool

from ..config import ROOT

READ_RESOURCE = "read_resource"


@dataclass
class ToolOutcome:
    text: str                              # what the model reads
    is_error: bool = False
    structured: dict | None = None         # what the evaluation reads
    images: list[bytes] = field(default_factory=list)


class Toolbox:
    """Tools of the server plus one client-side helper, read_resource, so that a model can open a resource."""

    def __init__(self, client: Client, tools: list[Tool], resources: list, prompts: list):
        self._client = client
        self.tools, self.resources, self.prompts = tools, resources, prompts
        self.instructions = client.instructions or ""

    def schemas(self, descriptions: str = "full") -> list[dict]:
        """Tool definitions as name / description / JSON schema, the shape every provider needs.

        descriptions="short" is the ablation: the first line of each description and no argument descriptions.
        Names, types, enums and number ranges stay, because they are part of the schema and not of the text.
        """
        out = []
        for t in self.tools:
            schema, desc = json.loads(json.dumps(t.input_schema)), (t.description or "").strip()
            for prop in schema.get("properties", {}).values():
                prop.pop("title", None)
                if descriptions == "short":
                    prop.pop("description", None)
            out.append({"name": t.name, "schema": schema, "description": desc.splitlines()[0] if descriptions == "short" else desc})
        listing = "; ".join(f"{r.uri} ({r.title or r.name})" for r in self.resources)
        out.append({
            "name": READ_RESOURCE,
            "description": "Read a reference document of the server." if descriptions == "short" else
                           f"Read a reference document of the server: column descriptions, glossary, project READMEs. Available: {listing}",
            "schema": {"type": "object", "required": ["uri"],
                       "properties": {"uri": {"type": "string", "enum": [str(r.uri) for r in self.resources]}}}})
        return out

    async def call(self, name: str, args: dict[str, Any], max_chars: int) -> ToolOutcome:
        try:
            if name == READ_RESOURCE:
                res = await self._client.read_resource(str(args.get("uri", "")))
                return ToolOutcome(_cut("\n".join(getattr(c, "text", "") for c in res.contents), max_chars))
            r = await self._client.call_tool(name, args)
        except MCPError as e:
            return ToolOutcome(f"Error: {e}", is_error=True)
        images = [base64.b64decode(b.data) for b in r.content if b.type == "image"]
        if r.structured_content is not None:
            text = json.dumps(r.structured_content, ensure_ascii=False, separators=(",", ":"))
        else:
            text = "\n".join(b.text for b in r.content if b.type == "text")
        text = _cut(text, max_chars)
        if images:
            text += "\n[A PNG chart was returned as well and is shown to the user.]"
        return ToolOutcome(text, bool(r.is_error), r.structured_content, images)


def _cut(text: str, max_chars: int) -> str:
    return text if len(text) <= max_chars else text[:max_chars] + f"\n[cut: {len(text) - max_chars} more characters]"


@asynccontextmanager
async def open_toolbox(server: Any = None):
    """Connect to the risk server: a stdio subprocess by default, or any target that mcp.Client accepts."""
    target = server or StdioServerParameters(command=sys.executable, args=["-m", "risk_mcp.server"], cwd=str(ROOT))
    async with Client(target) as c:
        yield Toolbox(c, (await c.list_tools()).tools, (await c.list_resources()).resources, (await c.list_prompts()).prompts)
