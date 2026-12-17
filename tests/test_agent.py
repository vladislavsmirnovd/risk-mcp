"""The agent loop with a fake model that returns scripted tool calls; the MCP server behind it is real."""
import json

import pytest

from risk_mcp.agent import loop
from risk_mcp.agent.client import open_toolbox
from risk_mcp.agent.loop import run_agent, save_run
from risk_mcp.agent.providers import AnthropicProvider, OllamaProvider, Reply, ToolCall, cost_usd


class FakeModel:
    model = "fake"

    def __init__(self, *script: Reply):
        self.script, self.seen, self.tools_allowed = list(script), [], []

    def start(self, system, question, tools):
        self.system, self.tools = system, tools

    async def step(self, use_tools=True):
        self.tools_allowed.append(use_tools)
        return self.script.pop(0) if len(self.script) > 1 else self.script[0]

    def add_results(self, results):
        self.seen += results

    def add_user(self, text):
        self.seen.append(text)


def call(name, **args):
    return Reply("", [ToolCall("1", name, args)], 100, 10)


async def test_calls_tools_and_returns_the_answer(server, tmp_path):
    fake = FakeModel(call("cutoff_npv", cost_of_funds=0.06), Reply("Approve 90%.", [], 200, 5))
    async with open_toolbox(server) as box:
        run = await run_agent("Best cut-off at 6%?", fake, box)
    assert run.answer == "Approve 90%." and run.stopped == "answered" and len(run.steps) == 2
    assert run.calls[0]["structured"]["best_approval_rate"] == 0.9
    assert run.tokens == (300, 15)
    lines = [json.loads(x) for x in save_run(run, tmp_path).read_text().splitlines()]
    assert [x["type"] for x in lines] == ["question", "step", "step", "answer"]


async def test_error_goes_back_to_the_model(server):
    fake = FakeModel(call("fx_var", level=99), call("fx_var", level=0.99), Reply("39 breaches"))
    async with open_toolbox(server) as box:
        run = await run_agent("Breaches?", fake, box)
    (_, text, is_error), (_, text2, is_error2) = fake.seen
    assert is_error and "0.99 for 99%" in text
    assert not is_error2 and '"breaches":39' in text2
    assert run.answer == "39 breaches"


async def test_step_limit_forces_a_final_answer(server):
    fake = FakeModel(call("fx_limit", capital_usd=5e7))
    async with open_toolbox(server) as box:
        run = await run_agent("Loop forever", fake, box)
    assert run.stopped == "step_limit" and len(run.calls) == 8
    assert fake.tools_allowed == [True] * 8 + [False] and fake.seen[-1] == loop.FINAL_TURN


async def test_unknown_tool_is_an_error_not_a_crash(server):
    fake = FakeModel(call("drop_table", table="loans"), Reply("Sorry"))
    async with open_toolbox(server) as box:
        run = await run_agent("?", fake, box)
    assert run.calls[0]["is_error"] and run.stopped == "answered"


async def test_provider_failure_is_recorded(server):
    class Broken(FakeModel):
        async def step(self, use_tools=True):
            raise ConnectionError("Ollama is not running")
    async with open_toolbox(server) as box:
        run = await run_agent("?", Broken(Reply("")), box)
    assert run.stopped == "error" and "Ollama is not running" in run.error


async def test_resources_and_charts_reach_the_model(server):
    fake = FakeModel(call("read_resource", uri="glossary://risk"), call("vintage_curve", quarter_from="2014Q1", quarter_to="2014Q1"), Reply("ok"))
    images = []
    async with open_toolbox(server) as box:
        await run_agent("?", fake, box, on_event=lambda k, d: images.extend(d[1].images) if k == "result" else None)
    assert "Kupiec" in fake.seen[0][1] and "PNG chart" in fake.seen[1][1]
    assert images[0].startswith(b"\x89PNG")


async def test_short_descriptions_keep_the_schema(server):
    async with open_toolbox(server) as box:
        full, short = box.schemas("full"), box.schemas("short")
    assert [t["name"] for t in full] == [t["name"] for t in short] and len(full) == 9
    assert all("\n" not in t["description"] for t in short)
    fx_full, fx_short = (next(t for t in s if t["name"] == "fx_var") for s in (full, short))
    assert fx_short["schema"]["properties"]["model"]["enum"] == fx_full["schema"]["properties"]["model"]["enum"]
    assert "description" not in fx_short["schema"]["properties"]["model"]


@pytest.mark.parametrize("cls,key", [(OllamaProvider, "parameters"), (AnthropicProvider, "input_schema")])
async def test_schema_conversion(server, cls, key, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    p = cls("m", {"max_tokens": 10, "effort": "low"}, 42)
    async with open_toolbox(server) as box:
        p.start("system", "question", box.schemas())
    tool = p.tools[0].get("function", p.tools[0])
    assert tool["name"] == "query_loans" and tool[key]["required"] == ["sql"]


def test_cost():
    assert cost_usd("claude-opus-5-5", 1_000_000, 0, 5) == 4.0
    assert cost_usd("qwen2.5:7b", 1_000_000, 0, 3600) == pytest.approx(0.53)
