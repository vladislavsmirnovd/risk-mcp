"""Credit tools, built on the credit-risk-strategy project (Lending Club, 36-month loans issued 2012-2015)."""
from __future__ import annotations

import datetime as dt
import io
import math
import threading
from decimal import Decimal
from functools import lru_cache
from types import SimpleNamespace
from typing import Annotated, Any, Literal

import duckdb
import matplotlib

matplotlib.use("Agg")
import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from mcp.server.mcpserver import Image
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, Field

from .. import guards, vendor
from ..guards import LIMITS

MOB_CHECKPOINTS = (1, 3, 6, 9, 12, 18, 24, 30, 36)


def _loans() -> str:
    return str(vendor.artifact("credit", "data/processed/loans.parquet"))


# ---------- query_loans ----------

class QueryResult(BaseModel):
    row_count: int = Field(description="rows returned")
    truncated: bool = Field(description="True when the query had more rows than the limit; aggregate instead")
    columns: list[str]
    rows: list[dict[str, Any]]


@lru_cache(maxsize=1)
def loans_db() -> duckdb.DuckDBPyConnection:
    """In-memory database with one table, locked: no files, no network, no configuration changes."""
    con = vendor.module("credit", "common").connect()
    con.execute("CREATE TABLE loans AS SELECT * FROM read_parquet(?)", [_loans()])
    con.execute("SET enable_external_access=false")
    con.execute("SET lock_configuration=true")
    return con


def _json_value(v: Any) -> Any:
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if v is None or isinstance(v, (str, int, bool)):
        return v
    return str(v)


def run_select(sql: str, timeout_s: float = LIMITS["sql_timeout_s"]) -> QueryResult:
    query, cap = guards.check_sql(sql), LIMITS["sql_max_rows"]
    cur = loans_db().cursor()
    timer = threading.Timer(timeout_s, cur.interrupt)
    timer.start()
    try:
        # One row above the limit tells us whether anything was cut off.
        cur.execute(f"SELECT * FROM (\n{query}\n) LIMIT {cap + 1}")
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
    except duckdb.InterruptException:
        raise ToolError(f"The query was stopped after {timeout_s:g} seconds. Add a WHERE filter, "
                        "aggregate, or remove joins.") from None
    except duckdb.Error as e:
        raise guards.sql_error(e) from None
    finally:
        timer.cancel()
        cur.close()
    out = [{c: _json_value(v) for c, v in zip(cols, r)} for r in rows[:cap]]
    return QueryResult(row_count=len(out), truncated=len(rows) > cap, columns=cols, rows=out)


def query_loans(
    sql: Annotated[str, Field(description="One DuckDB SELECT on the table `loans`, without other statements.")],
) -> QueryResult:
    """Run one read-only SQL SELECT on the loans table and get the rows back.

    Use it for counts, averages and breakdowns of historical loans that no other tool gives: number of loans,
    bad rate by grade, average income by purpose, mean LGD, and so on. Do not use it for vintage curves
    (vintage_curve), for scoring a new applicant (score_applicant) or for the approval cut-off (cutoff_npv).

    The only table is `loans`: 589,488 Lending Club 36-month loans issued 2012-2015, one row per loan.
    Main columns: issue_quarter ('2014Q1'), issue_year, issue_month ('2014-03'), grade ('A'..'G'), purpose,
    home_ownership, addr_state, loan_amnt and funded_amnt (USD), int_rate (percent, 12.5 means 12.5%),
    annual_inc (USD), dti (percent), fico_range_low, bad (1 = defaulted, 0 = repaid), mob_at_default (month of
    default), ead (USD) and lgd (0 to 1) for bad loans, realised_profit (USD).
    The bad rate is avg(bad). All columns with descriptions: resource schema://loans.

    At most 500 rows come back and a query stops after 10 seconds, so aggregate in SQL.
    Example: SELECT grade, count(*) AS n, avg(bad) AS bad_rate FROM loans GROUP BY grade ORDER BY grade
    """
    return run_select(sql)


# ---------- vintage_curve ----------

class Vintage(BaseModel):
    issue_quarter: str
    n_loans: int
    cum_default_rate_by_mob: dict[str, float] = Field(
        description="month on book -> share of the quarter's loans that had defaulted by then (0 to 1)")


class VintageResult(BaseModel):
    mob_max: int
    vintages: list[Vintage]
    worst_quarter: str = Field(description="highest cumulative default rate at mob_max")
    best_quarter: str = Field(description="lowest cumulative default rate at mob_max")
    note: str = "Default month is approximated as the last payment month + 1; real charge-off is 4-5 months later."


@lru_cache(maxsize=1)
def vintage_table() -> pd.DataFrame:
    c = vendor.module("credit", "common")
    return c.run_sql(c.connect(), "02_vintages.sql", loans=_loans(), term=c.CFG["data"]["term_months"]).df()


def _vintage_png(d: pd.DataFrame, quarters: list[str], mob_max: int) -> bytes:
    fig = Figure(figsize=(7.5, 4.2), dpi=110)
    ax = fig.subplots()
    cmap = matplotlib.colormaps["Blues"]
    ends = []
    for i, q in enumerate(quarters):
        g = d[d.issue_quarter == q]
        shade = 0.95 if len(quarters) == 1 else 0.4 + 0.6 * i / (len(quarters) - 1)
        ax.plot(g.mob, g.cum_default_rate * 100, color=cmap(shade), lw=1.8, label=q)
        ends.append((q, float(g.cum_default_rate.iloc[-1] * 100)))
    if len(quarters) <= 2:
        for q, y in ends:
            ax.annotate(f"{q}: {y:.1f}%", (mob_max, y), xytext=(5, 0), textcoords="offset points", va="center", fontsize=9)
    else:
        ax.legend(title="Issue quarter", fontsize=7, title_fontsize=8, ncol=1 + len(quarters) // 9, frameon=False)
    ax.set(xlabel="Months on book", ylabel="Cumulative default rate, %", xlim=(0, mob_max * 1.15),
           title="Cumulative default rate by issue quarter, 36-month loans")
    ax.set_ylim(0, None)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(alpha=0.25, lw=0.6)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()


def vintage_curve(
    quarter_from: Annotated[str, Field(description="First issue quarter, like 2014Q1. Range 2012Q1 to 2015Q4.")],
    quarter_to: Annotated[str, Field(description="Last issue quarter, like 2014Q4. Repeat quarter_from for one quarter.")],
    mob_max: Annotated[int, Field(description="Last month on book to show, 1 to 36. 12 = first year, 36 = full term.",
                                  json_schema_extra={"minimum": 1, "maximum": 36})] = 36,
) -> Annotated[CallToolResult, VintageResult]:
    """Cumulative default curves of loans grouped by the quarter they were issued in (vintages), as a table and a chart.

    Use it when the question is about a vintage, a cohort, an issue quarter, or how defaults build up with months
    on book (MOB): "show the 2014 Q1 vintage curve", "which 2013 vintage was worst after 12 months".
    For the value at one exact month, set mob_max to that month and read the last entry.

    Returns, per issue quarter, the number of loans and the share that had defaulted by selected months
    (0.12 means 12%), the worst and the best quarter at mob_max, and a PNG line chart.
    """
    t = vintage_table()
    lo, hi = t.issue_quarter.min(), t.issue_quarter.max()
    q1, q2 = guards.check_quarter("quarter_from", quarter_from, lo, hi), guards.check_quarter("quarter_to", quarter_to, lo, hi)
    guards.check_order("quarter_from", q1, "quarter_to", q2)
    guards.check_range("mob_max", mob_max, 1, int(t.mob.max()), "It is a number of months on book.")
    d = t[t.issue_quarter.between(q1, q2) & (t.mob <= mob_max)]
    months = sorted({m for m in MOB_CHECKPOINTS if m < mob_max} | {mob_max})
    vintages = [Vintage(issue_quarter=q, n_loans=int(g.n_loans.iloc[0]),
                        cum_default_rate_by_mob={str(m): round(float(g.set_index("mob").cum_default_rate[m]), 4) for m in months})
                for q, g in d.groupby("issue_quarter", sort=True)]
    end = d[d.mob == mob_max].set_index("issue_quarter").cum_default_rate
    res = VintageResult(mob_max=mob_max, vintages=vintages, worst_quarter=end.idxmax(), best_quarter=end.idxmin())
    png = _vintage_png(d, [v.issue_quarter for v in vintages], mob_max)
    return CallToolResult(
        content=[TextContent(type="text", text=res.model_dump_json()), Image(data=png, format="png").to_image_content()],
        structured_content=res.model_dump())


# ---------- score_applicant ----------

Purpose = Literal["debt_consolidation", "credit_card", "home_improvement", "other", "major_purchase", "medical",
                  "small_business", "car", "moving", "vacation", "house", "wedding", "renewable_energy"]


class BinContribution(BaseModel):
    variable: str
    bin: str = Field(description="scorecard bin the applicant falls into")
    points: float = Field(description="points this bin gives")
    points_vs_average: float = Field(description="points above (+) or below (-) an average-risk bin")
    effect: Literal["lowers risk", "raises risk"]


class ScoreResult(BaseModel):
    probability_of_default: float = Field(description="PD over the 36-month term, 0 to 1")
    score: float = Field(description="score points; higher is safer, 600 = odds 50:1, +20 points doubles the odds")
    top_contributions: list[BinContribution] = Field(description="the 3 bins that move the score most")
    fields_treated_as_missing: list[str]


@lru_cache(maxsize=1)
def _scorecard():
    import pickle
    sc = vendor.module("credit", "scorecard")
    path = vendor.artifact("credit", "data/processed/scorecard_model.pkl")
    with open(path, "rb") as f:  # our own artifact, built by the credit project
        m = pickle.load(f)
    params = m["logit_params"]
    card = sc.build_points_table(m["binning_process"], SimpleNamespace(params=params), m["variables"])
    neutral = sc.OFFSET / len(m["variables"]) - sc.FACTOR * params["const"] / len(m["variables"])
    return sc, m, card, neutral


def score_applicant(
    fico: Annotated[int, Field(description="FICO credit score, 660 to 850.", json_schema_extra={"minimum": 660, "maximum": 850})],
    annual_income: Annotated[float, Field(description="Gross annual income in USD, for example 65000.", json_schema_extra={"minimum": 1})],
    dti: Annotated[float, Field(description="Debt-to-income ratio in percent: 18 means 18%. Range 0 to 100.",
                                json_schema_extra={"minimum": 0, "maximum": 100})],
    purpose: Annotated[Purpose, Field(description="What the loan is for.")],
    home_ownership: Annotated[Literal["MORTGAGE", "RENT", "OWN"] | None, Field(description="Housing status, if known.")] = None,
    inquiries_last_6m: Annotated[int | None, Field(description="Credit inquiries in the last 6 months, if known.")] = None,
    revolving_utilization: Annotated[float | None, Field(
        description="Share of revolving credit limits in use, in percent: 45 means 45%, if known.")] = None,
    mortgage_accounts: Annotated[int | None, Field(description="Number of mortgage accounts, if known.")] = None,
    credit_history_months: Annotated[int | None, Field(description="Months since the first credit line, if known.")] = None,
) -> ScoreResult:
    """Score one new loan applicant with the PD scorecard: probability of default, score points and main reasons.

    Use it when the question describes a person or an application ("FICO 700, income 60k, DTI 20, wants to
    consolidate debt: how risky?"). Do not use it for statistics of existing loans (query_loans).

    Pass only what the question gives. Fields left out are scored in the scorecard's "Missing" bin and listed in
    fields_treated_as_missing; do not invent values for them.

    Returns the probability of default over 36 months (0.15 means 15%), the score (higher is safer) and the three
    bins that move the score most. The model was built on approved loans with FICO 660 or more, so lower scores
    are rejected instead of extrapolated.
    """
    guards.check_range("fico", fico, 660, 850, "The scorecard was built on loans with FICO 660+ and cannot score lower values.")
    guards.check_range("annual_income", annual_income, 1, 1e7, "Give gross annual income in USD.")
    guards.check_range("dti", dti, 0, 100, "Give DTI in percent: 18 means 18%.")
    for name, v, hi in [("inquiries_last_6m", inquiries_last_6m, 50), ("revolving_utilization", revolving_utilization, 200),
                        ("mortgage_accounts", mortgage_accounts, 60), ("credit_history_months", credit_history_months, 900)]:
        if v is not None:
            guards.check_range(name, v, 0, hi)
    sc, m, card, neutral = _scorecard()
    given = {
        "fico_range_low": float(fico // 5 * 5),  # Lending Club reports FICO as 5-point ranges
        "annual_inc": annual_income, "dti": dti, "purpose": purpose, "home_ownership": home_ownership,
        "inq_last_6mths": inquiries_last_6m, "revol_util": revolving_utilization, "mort_acc": mortgage_accounts,
        "credit_hist_months": credit_history_months,
    }
    feats, variables = m["features"], m["variables"]
    cat = vendor.module("credit", "features").CATEGORICAL
    row = pd.DataFrame({f: pd.Series([given.get(f)], dtype=object if f in cat else float) for f in feats})
    bins = pd.DataFrame(m["binning_process"].transform(row, metric="indices"), columns=feats)[variables]
    score = float(sc.points_from_table(bins, variables, card)[0])
    if not math.isfinite(score):
        raise ToolError("This combination cannot be scored: one field has no bin in the scorecard. "
                        "Give values for the optional fields.")
    parts = []
    for v in variables:
        r = card[(card.variable == v) & (card.bin_index == int(bins[v].iloc[0]))].iloc[0]
        parts.append((v, str(r["bin"]), float(r["points"]), float(r["points"]) - neutral))
    parts.sort(key=lambda p: -abs(p[3]))
    return ScoreResult(
        probability_of_default=round(float(sc.score_to_pd(score)), 4), score=round(score, 1),
        top_contributions=[BinContribution(variable=v, bin=b, points=round(p, 1), points_vs_average=round(x, 1),
                                           effect="lowers risk" if x > 0 else "raises risk") for v, b, p, x in parts[:3]],
        fields_treated_as_missing=[v for v in variables if given[v] is None])


# ---------- cutoff_npv ----------

class CutoffPoint(BaseModel):
    approval_rate: float
    bad_rate: float | None
    expected_npv_usd: float
    realised_npv_usd: float


class CutoffResult(BaseModel):
    score_model: str
    cost_of_funds: float
    lgd: float
    acquisition_cost: float
    best_approval_rate: float = Field(description="approval rate with the highest expected NPV; 0 = approve nobody")
    bad_rate_at_best: float | None = Field(description="share of approved loans that defaulted; null when nobody is approved")
    score_cutoff_at_best: float | None
    expected_npv_usd_at_best: float = Field(description="total expected NPV of the approved 2015 loans, USD")
    realised_npv_usd_at_best: float = Field(description="what the same loans really returned, discounted, USD")
    best_approval_rate_by_realised_npv: float = Field(description="best cut-off in hindsight, on actual 2015 payments")
    curve: list[CutoffPoint]
    note: str = ("Expected NPV relies on PDs fitted on 2012-14 and is too optimistic for 2015. "
                 "Quote the realised figures next to it.")


@lru_cache(maxsize=1)
def _npv_inputs():
    c = vendor.module("credit", "common")
    path = vendor.artifact("credit", "data/processed/npv_input.parquet")
    assum = c.run_sql(c.connect(), "07b_npv_assumptions.sql", npv_input=path).df()
    d = pd.read_parquet(path)
    return d[d["sample"] == "oot"].reset_index(drop=True), assum


def _num(x: float, digits: int) -> float | None:
    return round(float(x), digits) if np.isfinite(x) else None


def cutoff_npv(
    cost_of_funds: Annotated[float, Field(description="Annual cost of funds as a fraction: 0.06 means 6%. Range 0 to 0.3.",
                                          json_schema_extra={"minimum": 0, "maximum": 0.3})],
    lgd: Annotated[float | None, Field(description="Loss given default as a fraction, 0 to 1. Leave out to use the "
                                                   "level measured on 2012-14 loans.")] = None,
    acquisition_cost: Annotated[float, Field(description="Cost of acquiring one loan in USD, 0 to 5000.",
                                             json_schema_extra={"minimum": 0, "maximum": 5000})] = 150.0,
    score_model: Annotated[Literal["lightgbm", "scorecard"], Field(
        description="Which score ranks the applicants. LightGBM is the study's main model.")] = "lightgbm",
) -> CutoffResult:
    """Find the approval cut-off that maximises the NPV of the loan book for a given cost of funds.

    Use it for questions about the best approval rate, the cut-off, how many applicants to approve, or the profit or
    NPV of lending at some funding cost, LGD or acquisition cost. Rates are fractions: pass 0.06 for 6%.

    It ranks the 283,000 loans of 2015 by score and approves the best 0%, 5%, ... 100%. Returns the approval rate with
    the highest expected NPV, its bad rate, its total NPV in USD, the best rate in hindsight on the payments that
    really came in, and the full curve. A best rate of 0 means no cut-off makes money: approve nobody.
    """
    guards.check_range("cost_of_funds", cost_of_funds, 0, 0.3, "It is a fraction: write 0.06 for 6%.")
    guards.check_range("acquisition_cost", acquisition_cost, 0, 5000, "It is USD per loan.")
    if lgd is not None:
        guards.check_range("lgd", lgd, 0, 1, "It is a fraction: write 0.6 for 60%.")
    npv = vendor.module("credit", "npv")
    oot, assum = _npv_inputs()
    key = "challenger" if score_model == "lightgbm" else "scorecard"
    a = npv.base_assumptions(float(assum.loc[assum.model == "all", "mean_lgd"].iloc[0]))
    a |= {"discount_rate_annual": cost_of_funds, "acquisition_cost": acquisition_cost}
    if lgd is not None:
        a["lgd"] = lgd
    mob = assum[assum.model == key].set_index("score_decile").mean_mob_at_default.astype(float)
    t = npv.approval_table(oot, key, npv.loan_enpv(oot, key, mob, a), npv.realised_npv(oot, cost_of_funds, acquisition_cost))
    b, hindsight = npv.best_row(t), npv.best_row(t, "total_realised_npv_approx")
    return CutoffResult(
        score_model=score_model, cost_of_funds=cost_of_funds, lgd=round(a["lgd"], 4), acquisition_cost=acquisition_cost,
        best_approval_rate=float(b.approval_rate), bad_rate_at_best=_num(b.actual_bad_rate, 4),
        score_cutoff_at_best=_num(b.score_cutoff, 1), expected_npv_usd_at_best=round(float(b.total_enpv)),
        realised_npv_usd_at_best=round(float(b.total_realised_npv_approx)),
        best_approval_rate_by_realised_npv=float(hindsight.approval_rate),
        curve=[CutoffPoint(approval_rate=float(r.approval_rate), bad_rate=_num(r.actual_bad_rate, 4),
                           expected_npv_usd=round(float(r.total_enpv)), realised_npv_usd=round(float(r.total_realised_npv_approx)))
               for r in t.itertuples()])
