"""Ask the agent one question:  python -m risk_mcp.agent "<question>" --model qwen2.5:7b"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time

from ..config import ROOT, load_config
from .client import open_toolbox
from .loop import run_agent, save_run
from .providers import cost_usd, dumps, make_provider

DIM, BOLD, CYAN, RED, END = ("\033[2m", "\033[1m", "\033[36m", "\033[31m", "\033[0m") if sys.stdout.isatty() else ("",) * 5


async def ask(question: str, model: str) -> int:
    charts = []

    def show(kind, data):
        if kind == "call":
            print(f"{CYAN}→ {data.name}{END}({', '.join(f'{k}={dumps(v)}' for k, v in data.args.items())})", flush=True)
            return
        call, out = data
        text = " ".join(out.text.split())
        print(f"  {RED if out.is_error else DIM}{text[:220]}{'…' if len(text) > 220 else ''}{END}", flush=True)
        for png in out.images:
            path = ROOT / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}-{call.name}-{len(charts) + 1}.png"
            path.write_bytes(png)
            charts.append(path)
            print(f"  {DIM}chart saved: {path.relative_to(ROOT)}{END}", flush=True)

    provider = make_provider(model)
    async with open_toolbox() as box:
        print(f"{DIM}{model} · {len(box.tools)} tools, {len(box.resources)} resources, {len(box.prompts)} prompts over stdio{END}", flush=True)
        run = await run_agent(question, provider, box, on_event=show)
    path = save_run(run)
    if run.stopped in ("error", "timeout"):
        print(f"{RED}The run failed ({run.stopped}). {run.error}{END}")
    else:
        print(f"\n{BOLD}{run.answer}{END}\n")
    ti, to = run.tokens
    print(f"{DIM}{len(run.steps)} steps · {len(run.calls)} tool calls · {run.seconds:.1f} s · {ti:,} + {to:,} tokens · "
          f"${cost_usd(model, ti, to, run.seconds):.4f} · log {path.relative_to(ROOT)}{END}")
    return 0 if run.stopped in ("answered", "step_limit") else 1


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser(prog="python -m risk_mcp.agent", description="Ask the risk agent one question.")
    ap.add_argument("question")
    ap.add_argument("--model", default=cfg["agent"]["default_model"], help=f"one of: {', '.join(cfg['models'])}")
    args = ap.parse_args()
    sys.exit(asyncio.run(ask(args.question, args.model)))


if __name__ == "__main__":
    main()
