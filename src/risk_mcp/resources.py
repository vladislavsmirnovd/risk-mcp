"""Resources: context an agent can read before it acts."""
from __future__ import annotations

from functools import lru_cache

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError

from . import vendor
from .tools.credit import loans_db

PROJECTS = {
    "credit": "Credit risk strategy: vintages, scorecard, NPV-optimal approval cut-off (Lending Club, 2012-2015)",
    "fx": "USD/MXN risk: volatility forecasts, VaR backtests, position limits (Banxico FIX, 2010-2026)",
    "complaints": "Complaint classifier: 9 CFPB issue types, TF-IDF vs LLMs, spike monitoring (2018-2026)",
}

GLOSSARY = {
    "PD": "Probability of default: the chance that a borrower stops paying within the loan term (here 36 months).",
    "LGD": "Loss given default: the share of the exposure that is lost after recoveries when a borrower defaults.",
    "EAD": "Exposure at default: the amount still owed at the moment of default, in USD.",
    "Gini": "How well a score ranks bad borrowers below good ones: 0 is random, 1 is perfect; equals 2 x AUC - 1.",
    "PSI": "Population stability index: how far a distribution moved from its baseline; below 0.10 stable, above 0.25 shifted.",
    "VaR": "Value at Risk: the one-day loss that is exceeded only on (1 - level) of days, for example 1% of days at level 0.99.",
    "ES": "Expected shortfall: the average loss on the days when the loss is larger than the VaR.",
    "Kupiec": "Kupiec test: checks that the number of VaR breaches fits the confidence level; p below 0.05 means it does not.",
    "macro-F1": "The F1 score averaged over classes with equal weight, so that small classes count as much as large ones.",
}

# One description per column; types come from DuckDB DESCRIBE. A test checks that no column is left out.
COLUMNS = {
    "id": "Lending Club loan id",
    "issue_d": "issue date (first day of the month)",
    "loan_status": "final status: Fully Paid, Charged Off, Default or the 'Does not meet the credit policy' variants",
    "bad": "1 = defaulted (charged off), 0 = fully repaid; avg(bad) is the bad rate",
    "loan_amnt": "amount requested, USD",
    "int_rate": "interest rate, percent a year (12.5 means 12.5%)",
    "grade": "Lending Club risk grade, A (safest) to G",
    "sub_grade": "finer grade, A1 to G5",
    "emp_length": "employment length as text: '< 1 year', '1 year', ..., '10+ years'; NULL if unknown",
    "home_ownership": "MORTGAGE, RENT, OWN, OTHER, NONE or ANY",
    "annual_inc": "self-reported annual income, USD",
    "verification_status": "Not Verified, Source Verified or Verified",
    "purpose": "loan purpose: debt_consolidation, credit_card, home_improvement, other, major_purchase, medical, "
               "small_business, car, moving, vacation, house, wedding, renewable_energy, educational",
    "addr_state": "two-letter US state",
    "dti": "debt-to-income ratio, percent",
    "delinq_2yrs": "30+ day delinquencies in the 2 years before the application",
    "fico_range_low": "lower end of the FICO range at application",
    "fico_range_high": "upper end of the FICO range at application",
    "inq_last_6mths": "credit inquiries in the 6 months before the application",
    "open_acc": "open credit lines",
    "pub_rec": "derogatory public records",
    "revol_bal": "revolving balance, USD",
    "revol_util": "used share of revolving limits, percent",
    "total_acc": "credit lines ever opened",
    "mort_acc": "mortgage accounts",
    "pub_rec_bankruptcies": "public record bankruptcies",
    "earliest_cr_line": "date of the first credit line",
    "funded_amnt": "amount paid out, USD",
    "installment": "monthly payment, USD",
    "total_pymnt": "all payments received, USD (known only after the loan ended)",
    "total_rec_prncp": "principal received, USD (known only after the loan ended)",
    "recoveries": "money recovered after charge-off, USD",
    "collection_recovery_fee": "fee paid for collecting the recoveries, USD",
    "last_pymnt_d": "month of the last payment; NULL if none",
    "issue_month": "issue month as text, '2014-03'",
    "issue_quarter": "issue quarter as text, '2014Q1'",
    "issue_year": "issue year, 2012 to 2015",
    "credit_hist_months": "months from the first credit line to the issue date",
    "fico_mid": "middle of the FICO range",
    "sample": "'dev' = issued 2012-2014 (used to build models), 'oot' = issued 2015 (used only to test them)",
    "mob_at_default": "month on book when the loan defaulted, 1 to 36; NULL for good loans",
    "no_payment_flag": "1 if a bad loan never made a payment",
    "ead": "exposure at default, USD; NULL for good loans",
    "lgd": "loss given default, 0 to 1; NULL for good loans",
    "realised_profit": "total payments minus the funded amount, USD, not discounted",
}


@lru_cache(maxsize=1)
def loans_schema() -> str:
    cur = loans_db().cursor()
    rows = cur.execute("DESCRIBE loans").fetchall()
    n = cur.execute("SELECT count(*) FROM loans").fetchone()[0]
    cur.close()
    lines = [f"# Table `loans` ({n:,} rows, one per loan)", "",
             "Lending Club 36-month loans issued from 2012 to 2015 that have ended. SQL dialect: DuckDB.", "",
             "| Column | Type | Description |", "|---|---|---|"]
    lines += [f"| {name} | {typ} | {COLUMNS.get(name, '')} |" for name, typ, *_ in rows]
    return "\n".join(lines)


def register(mcp: MCPServer) -> None:
    def add_readme(name: str, title: str) -> None:
        @mcp.resource(f"project://{name}/readme", name=f"{name}_readme", title=f"README: {name}",
                      description=f"{title}. Full README with method and results.", mime_type="text/markdown")
        def readme() -> str:
            p = vendor.root(name) / "README.md"
            if not p.exists():
                raise ResourceError(f"README of the {name} project is missing; run: git submodule update --init")
            return p.read_text()

    for name, title in PROJECTS.items():
        add_readme(name, title)

    @mcp.resource("schema://loans", title="Schema of the loans table", mime_type="text/markdown")
    def loans() -> str:
        """Every column of the loans table with type and meaning. Read it before writing SQL for query_loans."""
        return loans_schema()

    @mcp.resource("glossary://risk", title="Risk glossary", mime_type="text/markdown")
    def glossary() -> str:
        """One-line definitions of PD, LGD, EAD, Gini, PSI, VaR, ES, Kupiec and macro-F1."""
        return "\n".join(f"- **{k}**: {v}" for k, v in GLOSSARY.items())
