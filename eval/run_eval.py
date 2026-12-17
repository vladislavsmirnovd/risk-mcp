"""Run the benchmark: every question on every model, one JSONL trace file per model in eval/results/.

    python eval/run_eval.py                       # models listed in config.yaml -> eval.models
    python eval/run_eval.py --with-api            # plus the optional API models (needs credentials, costs money)
    python eval/run_eval.py --ablation            # best local model again, with one-line tool descriptions
    python eval/run_eval.py --dev --model X       # development questions, written to runs/ and never reported

Runs already in a trace file are kept, so an interrupted evaluation continues where it stopped. --fresh starts over.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
from dataclasses import asdict
from pathlib import Path

import yaml

from risk_mcp.agent.client import open_toolbox
from risk_mcp.agent.loop import run_agent
from risk_mcp.agent.providers import cost_usd, dumps, make_provider
from risk_mcp.config import ROOT, load_config

EVAL = Path(__file__).resolve().parent
RESULTS = EVAL / "results"

# Added to each question, so that scoring reads one line instead of guessing which number in a paragraph is the answer.
ANSWER_FORMAT = ("\n\nEnd with one line that starts with 'ANSWER:' and holds only the answer (a number with its unit, a name, or "
                 "yes/no; separate several values with ' ; '). If the tools cannot answer the question, write 'ANSWER: cannot be answered'.")


def slug(model: str, descriptions: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-") + ("" if descriptions == "full" else f"__{descriptions}-descriptions")


async def run_model(model: str, descriptions: str, items: list[dict], out: Path, fresh: bool) -> None:
    done = set() if fresh or not out.exists() else {json.loads(x)["id"] for x in out.read_text().splitlines()}
    todo = [q for q in items if q["id"] not in done]
    print(f"\n== {model}, {descriptions} descriptions: {len(todo)} to run, {len(done)} already done -> {out.relative_to(ROOT)}", flush=True)
    if fresh:
        out.unlink(missing_ok=True)
    if not todo:
        return
    async with open_toolbox() as box:
        warm = make_provider(model)  # load the weights, so that the first question is not slower than the others
        warm.start("Reply with OK.", "OK?", [])
        await warm.step()
        for q in todo:
            run = await run_agent(q["question"] + ANSWER_FORMAT, make_provider(model), box, descriptions=descriptions)
            ti, to = run.tokens
            rec = {"id": q["id"], "group": q["group"], **asdict(run), "tokens_in": ti, "tokens_out": to,
                   "cost_usd": cost_usd(model, ti, to, run.seconds)}
            with open(out, "a") as f:
                f.write(dumps(rec) + "\n")
            last = run.answer.splitlines()[-1][:90] if run.answer else f"({run.stopped}) {run.error[:80]}"
            print(f"  {q['id']:<14}{run.seconds:6.1f}s  {','.join(c['name'] for c in run.calls) or '-':<42} {last}", flush=True)


def best_local_model() -> str:
    """Highest task success among the local models with full descriptions, from the scored summary."""
    import pandas as pd
    cfg = load_config()
    s = pd.read_csv(RESULTS / "summary.csv")
    s = s[(s.descriptions == "full") & s.model.map(lambda m: cfg["models"][m]["provider"] == "ollama")]
    return s.sort_values(["solved", "median_seconds"], ascending=[False, True]).model.iloc[0]


async def main() -> None:
    cfg = load_config()["eval"]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", action="append", help="run only this model (may be repeated)")
    ap.add_argument("--with-api", action="store_true")
    ap.add_argument("--ablation", action="store_true")
    ap.add_argument("--dev", action="store_true")
    ap.add_argument("--fresh", action="store_true")
    a = ap.parse_args()
    spec = yaml.safe_load((EVAL / ("dev_questions.yaml" if a.dev else "questions.yaml")).read_text())
    items = spec["questions"] + spec["injections"]
    descriptions = "short" if a.ablation else "full"
    models = a.model or ([best_local_model()] if a.ablation else cfg["models"] + (cfg["optional_models"] if a.with_api else []))
    for m in models:
        out = ROOT / "runs" / f"dev-{slug(m, descriptions)}.jsonl" if a.dev else RESULTS / f"{slug(m, descriptions)}.jsonl"
        await run_model(m, descriptions, items, out, a.fresh or a.dev)


if __name__ == "__main__":
    asyncio.run(main())
