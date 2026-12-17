"""Prompts: templates a user picks in their client."""
from __future__ import annotations

from typing import Annotated, Literal

from mcp.server import MCPServer
from pydantic import Field

from .resources import GLOSSARY

Topic = Literal["credit", "fx", "complaints", "all"]
Metric = Literal["PD", "LGD", "EAD", "Gini", "PSI", "VaR", "ES", "Kupiec", "macro-F1"]

MEMO_STEPS = {
    "credit": [
        "vintage_curve for 2012Q1 to 2015Q4: which quarters default most, and when on the timeline",
        "cutoff_npv at a cost of funds of 0.05, 0.06 and 0.08: best approval rate, bad rate, expected and realised NPV",
        "query_loans: bad rate and number of loans by grade",
    ],
    "fx": [
        "fx_var with the default model over the full history, then for 2020 alone: breaches, test p-values, traffic light",
        "fx_limit with capital_usd 50000000 and var_budget_pct 0.5: static and dynamic limit",
    ],
    "complaints": [
        "complaint_spikes for the last 24 months of data (2024-07 to 2026-06): months, issues, size of each spike",
        "complaint_spikes for the 12 months before that, to see whether the same issues keep coming back",
    ],
}

# Where a live number for each metric comes from. Gini, PSI, ES and macro-F1 are not computed by a tool.
LIVE_NUMBER = {
    "PD": "call score_applicant with fico 700, annual_income 65000, dti 18, purpose debt_consolidation and quote the PD",
    "LGD": "call query_loans with: SELECT avg(lgd) AS mean_lgd FROM loans WHERE bad = 1",
    "EAD": "call query_loans with: SELECT avg(ead) AS mean_ead_usd FROM loans WHERE bad = 1",
    "VaR": "call fx_var with the defaults and quote average_var_pct and the number of breaches",
    "Kupiec": "call fx_var with the defaults and quote kupiec_p, breaches and expected_breaches",
    "Gini": "read the resource project://credit/readme and quote the out-of-time Gini with its interval",
    "PSI": "read the resource project://credit/readme and quote what it says about stability; if it gives no PSI value, say so",
    "ES": "read the resource project://fx/readme and quote what it says about expected shortfall; if it gives no value, say so",
    "macro-F1": "read the resource project://complaints/readme and quote the macro-F1 of the best model with its interval",
}


def register(mcp: MCPServer) -> None:
    @mcp.prompt(title="Risk committee memo")
    def risk_committee_memo(
        topic: Annotated[Topic, Field(description="credit, fx, complaints or all")],
    ) -> str:
        """Write a one-page memo to the risk committee, with every number taken from the tools."""
        steps = sum(MEMO_STEPS.values(), []) if topic == "all" else MEMO_STEPS[topic]
        calls = "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
        return f"""Write a one-page memo to the risk committee. Topic: {topic}.

First collect the facts. Call these tools, and read the project README resource if a result needs context:
{calls}

Then write the memo, 350 words at most:
- Recommendation: one sentence the committee can vote on.
- Evidence: 3 to 5 bullet points, each with a number and its unit.
- Risks and limits: what the data cannot show, and where expected and realised figures differ.
- Next step: one action with an owner role.

Take every number from a tool result. If a tool returns an error, fix the call or say that the number is missing."""

    @mcp.prompt(title="Explain a metric")
    def explain_metric(
        name: Annotated[Metric, Field(description=" | ".join(GLOSSARY))],
    ) -> str:
        """Explain a risk metric in plain language, with a live number from the project data."""
        return f"""Explain the metric {name} to a colleague who is new to risk.

Definition from the glossary: {GLOSSARY[name]}

To show a real value, {LIVE_NUMBER[name]}.

Write three short paragraphs: what it measures, the real value and how to read it, and one common mistake."""
