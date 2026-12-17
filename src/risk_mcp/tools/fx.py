"""FX tools, built on the usdmxn-risk project (USD/MXN, daily Banxico FIX, out-of-sample from 2015)."""
from __future__ import annotations

import copy
from functools import lru_cache
from typing import Annotated, Literal

import pandas as pd
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from .. import guards, vendor
from ..guards import LIMITS

VarModel = Literal["HAR t", "GARCH FHS", "GARCH t", "GJR-GARCH t", "GJR-GARCH FHS", "EWMA t", "EWMA FHS", "HAR FHS",
                   "LightGBM t", "LightGBM FHS", "HS-250"]
Exposure = Literal["long MXN", "long USD"]


def _config(level: float) -> dict:
    cfg = copy.deepcopy(vendor.module("fx", "common").load_config())
    cfg["var"]["var_level"] = level
    return cfg


@lru_cache(maxsize=16)
def var_table(level: float) -> pd.DataFrame:
    """Daily VaR, ES, loss and breach flag for every model and exposure at one confidence level."""
    for rel in ("fx.parquet", "vol_forecasts.parquet"):
        vendor.artifact("fx", f"data/processed/{rel}")
    return vendor.module("fx", "var").build_var_table(_config(level))


class FxVarResult(BaseModel):
    model: str
    exposure: str
    level: float
    start: str = Field(description="first trading day used")
    end: str = Field(description="last trading day used")
    days: int
    breaches: int = Field(description="days when the loss was larger than the VaR")
    expected_breaches: float
    breach_rate: float
    kupiec_p: float = Field(description="Kupiec test p-value: below 0.05 the number of breaches is wrong for this level")
    christoffersen_independence_p: float = Field(description="Christoffersen p-value: below 0.05 breaches come in clusters")
    christoffersen_conditional_coverage_p: float = Field(description="joint test of the number and the independence of breaches")
    average_var_pct: float = Field(description="average one-day VaR, percent of the position")
    traffic_light_green: float | None = Field(description="share of 250-day windows in the Basel green zone")
    traffic_light_yellow: float | None
    traffic_light_red: float | None
    note: str


def fx_var(
    start: Annotated[str | None, Field(description="First day, YYYY-MM-DD, from 2015-01-02. Leave out for the full history.")] = None,
    end: Annotated[str | None, Field(description="Last day, YYYY-MM-DD, up to 2026-12-14. Leave out for the latest day.")] = None,
    model: Annotated[VarModel, Field(description="VaR model. 'HAR t' is the one the study chose; 'HS-250' is plain "
                                                 "historical simulation over 250 days.")] = "HAR t",
    level: Annotated[float, Field(description="Confidence level as a fraction, 0.9 to 0.999: 0.99 means 99%. FHS models: 0.99 only.",
                                  json_schema_extra={"minimum": 0.9, "maximum": 0.999})] = 0.99,
    exposure: Annotated[Exposure, Field(description="'long MXN' loses when the peso weakens; 'long USD' loses when it strengthens.")] = "long MXN",
) -> FxVarResult:
    """Backtest a one-day USD/MXN Value-at-Risk model: breaches, Kupiec and Christoffersen tests, Basel traffic light.

    Use it for questions about USD/MXN (peso) VaR quality: how many breaches a model had in a period, whether it
    passes Kupiec or Christoffersen, how it behaved in a crisis, average VaR. To turn VaR into a maximum position
    size use fx_limit instead.

    For a limited period pass both start and end: the year 2017 is start 2017-01-01 and end 2017-12-31. Without dates the
    whole history is used: daily out-of-sample forecasts from 2015-01-02 to 2026-12-14. A period must have at least 60 trading
    days. A test passes when its p-value is above 0.05. Traffic-light shares exist only at level 0.99 and for periods of
    250 days or more; otherwise they are null and the note says why.
    """
    guards.check_level(level)
    level = round(level, 6)
    if model.endswith("FHS") and abs(level - LIMITS["fhs_level"]) > 1e-9:
        raise ToolError(f"{model} is available only at level 0.99, because its quantiles were stored at 99%. "
                        "Use level 0.99, or one of the models 'HAR t', 'GARCH t', 'GJR-GARCH t', 'EWMA t', 'HS-250'.")
    v = var_table(level)
    lo, hi = v.date.min().date(), v.date.max().date()
    d1 = guards.check_date("start", start, lo, hi) if start else lo
    d2 = guards.check_date("end", end, lo, hi) if end else hi
    guards.check_order("start", d1, "end", d2)
    g = v[(v.model == model) & (v.exposure == exposure)].set_index("date").sort_index().loc[str(d1):str(d2)]
    if len(g) < LIMITS["fx_min_days"]:
        raise ToolError(f"The period {d1} to {d2} has {len(g)} trading days; at least {LIMITS['fx_min_days']} are needed "
                        "for the tests. Choose a longer period.")
    bt, vc, p = vendor.module("fx", "var_backtest"), _config(level)["var"], 1 - level
    b = g["breach"]
    _, p_kupiec = bt.kupiec_pof(b.values, p)
    ch = bt.christoffersen(b.values, p)
    tl, note = {"green": None, "yellow": None, "red": None}, "Traffic light: share of rolling 250-day windows per Basel zone."
    if abs(level - LIMITS["traffic_light_level"]) > 1e-9:
        note = "No traffic light: the Basel zones are defined for 99% VaR only."
    elif len(g) < vc["traffic_light_window"]:
        note = f"No traffic light: it needs {vc['traffic_light_window']} trading days, the period has {len(g)}."
    else:
        tl = bt.traffic_light(b, vc["traffic_light_window"], vc["green_max"], vc["yellow_max"])
    r4 = lambda x: None if x is None else round(float(x), 4)
    return FxVarResult(
        model=model, exposure=exposure, level=level, start=str(g.index[0].date()), end=str(g.index[-1].date()), days=len(g),
        breaches=int(b.sum()), expected_breaches=round(len(g) * p, 2), breach_rate=r4(b.mean()), kupiec_p=r4(p_kupiec),
        christoffersen_independence_p=r4(ch["p_ind"]), christoffersen_conditional_coverage_p=r4(ch["p_cc"]),
        average_var_pct=r4(g["var"].mean()), traffic_light_green=r4(tl["green"]), traffic_light_yellow=r4(tl["yellow"]),
        traffic_light_red=r4(tl["red"]), note=note)


class FxLimitResult(BaseModel):
    model: str
    as_of: str
    capital_usd: float
    var_budget_usd: float = Field(description="capital x budget percent: the largest allowed one-day 99% VaR")
    static_limit_usd: float = Field(description="fixed position limit, sized on a stressed VaR (95th percentile), rounded down to 0.5M")
    dynamic_limit_usd: float = Field(description="position limit at the VaR of the latest day")
    share_of_days_static_limit_exceeds_budget: float
    worst_day_loss_at_static_limit_usd: float
    note: str


def fx_limit(
    capital_usd: Annotated[float, Field(description="Capital behind the FX book in USD: 50000000 means USD 50 million.",
                                        json_schema_extra={"minimum": 100000})],
    var_budget_pct: Annotated[float, Field(description="Largest allowed daily 99% VaR as a percent of capital: 0.5 means 0.5%. Range 0.01 to 10.",
                                           json_schema_extra={"minimum": 0.01, "maximum": 10})] = 0.5,
    model: Annotated[VarModel, Field(description="VaR model. 'HAR t' is the one the study chose.")] = "HAR t",
) -> FxLimitResult:
    """Turn a VaR budget into a maximum USD/MXN position (long peso), as a static and a dynamic limit.

    Use it for questions such as "with USD 50 million of capital and a 0.5% VaR budget, how large can the peso
    position be?". For the quality of a VaR model (breaches, tests) use fx_var instead.

    The budget is capital x var_budget_pct / 100. The static limit is sized on a stressed VaR and stays fixed; the
    dynamic limit follows the VaR of the latest day (2026-12-14). Amounts are in USD, at 99% confidence, for a one-day horizon.
    """
    guards.check_range("capital_usd", capital_usd, 1e5, 1e12, "Give full dollars: 50000000 for 50 million.")
    guards.check_range("var_budget_pct", var_budget_pct, 0.01, 10, "It is a percent of capital: write 0.5 for 0.5%.")
    cfg = _config(0.99)
    cfg["limits"] |= {"capital_usd": capital_usd, "var_share_of_capital": var_budget_pct / 100}
    s = vendor.module("fx", "limits").limit_summary(var_table(0.99), model, cfg)
    note = "Position: long MXN against USD."
    if s["static_limit_usd"] == 0:
        note += " The static limit rounds down to 0 because the budget allows less than USD 0.5 million."
    return FxLimitResult(
        model=model, as_of=s["as_of"], capital_usd=capital_usd, var_budget_usd=round(s["var_budget_usd"], 2),
        static_limit_usd=float(s["static_limit_usd"]), dynamic_limit_usd=round(s["dynamic_limit_today_usd"]),
        share_of_days_static_limit_exceeds_budget=round(s["share_days_static_limit_exceeds_budget"], 4),
        worst_day_loss_at_static_limit_usd=round(s["worst_day_loss_at_static_limit_usd"]), note=note)
