"""Model providers behind one small interface.

A provider keeps the conversation in its own message format: `start` opens it, `step` asks the model for one turn,
`add_results` appends tool results. MCP tool schemas are plain JSON Schema, so converting them means renaming keys.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from dotenv import load_dotenv

from ..config import ROOT, load_config


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Reply:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    stop: str = ""


class Provider(Protocol):
    model: str

    def start(self, system: str, question: str, tools: list[dict]) -> None: ...
    async def step(self, use_tools: bool = True) -> Reply: ...
    def add_results(self, results: list[tuple[ToolCall, str, bool]]) -> None: ...
    def add_user(self, text: str) -> None: ...


class OllamaProvider:
    """Local models through the Ollama chat API, at temperature 0 with a fixed seed."""

    def __init__(self, model: str, spec: dict, seed: int):
        import ollama
        self.model, self.spec = model, spec
        self._client = ollama.AsyncClient()
        self._options = {"temperature": 0, "seed": seed, "num_ctx": spec.get("num_ctx", 8192)}

    def start(self, system, question, tools):
        self.messages: list[Any] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["schema"]}}
                      for t in tools]

    async def step(self, use_tools=True):
        extra = {"think": self.spec["think"]} if "think" in self.spec else {}
        r = await self._client.chat(model=self.model, messages=self.messages, tools=self.tools if use_tools else None,
                                    options=self._options, keep_alive="15m", **extra)
        self.messages.append(r.message)
        calls = [ToolCall(id=f"call_{len(self.messages)}_{i}", name=c.function.name, args=dict(c.function.arguments or {}))
                 for i, c in enumerate(r.message.tool_calls or [])]
        return Reply(text=r.message.content or "", tool_calls=calls, tokens_in=r.prompt_eval_count or 0,
                     tokens_out=r.eval_count or 0, stop=r.done_reason or "")

    def add_results(self, results):
        for call, text, _ in results:
            self.messages.append({"role": "tool", "tool_name": call.name, "content": text})

    def add_user(self, text):
        self.messages.append({"role": "user", "content": text})


class AnthropicProvider:
    """Claude through the official SDK.

    Current Claude models do not accept `temperature`; depth is set with `effort`. No fallback model is configured on
    purpose: the evaluation must measure the model it names, so a refusal counts as that model's answer.
    """

    def __init__(self, model: str, spec: dict, seed: int):
        import anthropic
        self.model, self.spec = model, spec
        self._client = anthropic.AsyncAnthropic()

    def start(self, system, question, tools):
        self.system = system
        self.messages: list[Any] = [{"role": "user", "content": question}]
        self.tools = [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]} for t in tools]

    async def step(self, use_tools=True):
        r = await self._client.messages.create(
            model=self.model, max_tokens=self.spec["max_tokens"], system=self.system, messages=self.messages, tools=self.tools,
            tool_choice={"type": "auto" if use_tools else "none"}, output_config={"effort": self.spec["effort"]})
        self.messages.append({"role": "assistant", "content": r.content})  # whole content, thinking blocks included
        calls = [ToolCall(id=b.id, name=b.name, args=dict(b.input)) for b in r.content if b.type == "tool_use"]
        return Reply(text="".join(b.text for b in r.content if b.type == "text"), tool_calls=calls,
                     tokens_in=r.usage.input_tokens, tokens_out=r.usage.output_tokens, stop=r.stop_reason or "")

    def add_results(self, results):
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": text, "is_error": err} for c, text, err in results]})

    def add_user(self, text):
        self.messages.append({"role": "user", "content": text})


def make_provider(model: str) -> Provider:
    cfg = load_config()
    spec = cfg["models"].get(model)
    if spec is None:
        raise SystemExit(f"Unknown model {model!r}. Models in config.yaml: {', '.join(cfg['models'])}")
    load_dotenv(ROOT / ".env")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ.pop("ANTHROPIC_API_KEY", None)  # an empty line copied from .env.example is not a key
    return {"ollama": OllamaProvider, "anthropic": AnthropicProvider}[spec["provider"]](model, spec, cfg["random_seed"])


def cost_usd(model: str, tokens_in: int, tokens_out: int, seconds: float) -> float:
    cfg = load_config()
    spec = cfg["models"].get(model, {})
    if "usd_per_mtok_in" in spec:
        return (tokens_in * spec["usd_per_mtok_in"] + tokens_out * spec["usd_per_mtok_out"]) / 1e6
    return seconds / 3600 * cfg["local_usd_per_hour"]


def dumps(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)
