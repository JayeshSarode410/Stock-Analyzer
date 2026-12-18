"""SEC EDGAR connector (US, source class 1: official filings).

Uses the documented data.sec.gov APIs (XBRL companyfacts + submissions) with an identifying
User-Agent per SEC fair-access policy (set SEC_USER_AGENT). Values are converted to USD millions.
"""
from __future__ import annotations

from datetime import date

from ..config import settings
from .fetcher import client

FACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"

DURATION_CONCEPTS = {
    "sales": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
              "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_profit": ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"],
    "depreciation": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
                     "DepreciationAmortizationAndAccretionNet", "Depreciation"],
    "interest": ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "pbt": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "cfo": ["NetCashProvidedByUsedInOperatingActivities"],
    "cfi": ["NetCashProvidedByUsedInInvestingActivities"],
    "cff": ["NetCashProvidedByUsedInFinancingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "dividends_paid": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "rnd": ["ResearchAndDevelopmentExpense"],
}
EPS_CONCEPTS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"]
SHARE_CONCEPTS = ["WeightedAverageNumberOfDilutedSharesOutstanding"]
INSTANT_CONCEPTS = {
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
    "short_investments": ["MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "lt_debt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "st_debt": ["LongTermDebtCurrent", "ShortTermBorrowings", "CommercialPaper", "DebtCurrent"],
    "receivables": ["AccountsReceivableNetCurrent"],
    "inventory": ["InventoryNet"],
    "payables": ["AccountsPayableCurrent"],
    "fixed_assets": ["PropertyPlantAndEquipmentNet"],
    "goodwill": ["Goodwill"],
}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _pick_series(facts: dict, concepts: list[str], unit: str, *, annual: bool, instant: bool = False):
    """Return {period_end: value}. Concepts are tried in priority order and merged: a period is
    filled from the first concept that reports it (companies switch XBRL tags over time)."""
    merged: dict[str, float] = {}
    gaap = facts.get("facts", {}).get("us-gaap", {})
    for c in concepts:
        rows = gaap.get(c, {}).get("units", {}).get(unit)
        if not rows:
            continue
        series: dict[str, tuple[str, float]] = {}
        for r in rows:
            end = r.get("end")
            if not end:
                continue
            if instant:
                if r.get("form") not in ("10-K", "10-Q", "10-K/A", "20-F"):
                    continue
            else:
                start = r.get("start")
                if not start:
                    continue
                d = _days(start, end)
                if annual and not (350 <= d <= 380):
                    continue
                if not annual and not (80 <= d <= 100):
                    continue
            filed = r.get("filed", "")
            prev = series.get(end)
            if prev is None or filed > prev[0]:  # latest filing wins (restatements)
                series[end] = (filed, r["val"])
        for end, (_, v) in series.items():
            merged.setdefault(end, v)
    return merged


def add_fourth_quarters(annual: dict[str, dict], quarterly: dict[str, dict]) -> None:
    """US companies file three 10-Qs and a 10-K, so the fourth quarter is the year minus the first three."""
    for end, year in annual.items():
        first3 = [q for q in quarterly if 70 <= _days(q, end) <= 300]
        if len(first3) != 3:
            continue
        q4 = quarterly.get(end, {})
        for key in ("sales", "operating_income", "net_profit", "eps"):
            parts = [quarterly[q].get(key) for q in first3]
            if q4.get(key) is None and year.get(key) is not None and all(p is not None for p in parts):
                q4[key] = round(year[key] - sum(parts), 4)
        if q4:
            quarterly[end] = q4


def fetch(cik: str) -> dict:
    ua = settings.SEC_USER_AGENT
    res = client.get(FACTS.format(cik=cik), ua=ua, timeout=40)
    facts = res.json()
    sub_res = client.get(SUBMISSIONS.format(cik=cik), ua=ua)
    sub = sub_res.json()

    annual: dict[str, dict] = {}
    for key, concepts in DURATION_CONCEPTS.items():
        for end, v in _pick_series(facts, concepts, "USD", annual=True).items():
            annual.setdefault(end, {})[key] = v / 1e6
    for end, v in _pick_series(facts, EPS_CONCEPTS, "USD/shares", annual=True).items():
        annual.setdefault(end, {})["eps"] = v
    for end, v in _pick_series(facts, SHARE_CONCEPTS, "shares", annual=True).items():
        annual.setdefault(end, {})["diluted_shares_mn"] = v / 1e6

    balance: dict[str, dict] = {}
    for key, concepts in INSTANT_CONCEPTS.items():
        for end, v in _pick_series(facts, concepts, "USD", annual=False, instant=True).items():
            balance.setdefault(end, {})[key] = v / 1e6

    quarterly: dict[str, dict] = {}
    for key in ("sales", "operating_income", "net_profit"):
        for end, v in _pick_series(facts, DURATION_CONCEPTS[key], "USD", annual=False).items():
            quarterly.setdefault(end, {})[key] = v / 1e6
    for end, v in _pick_series(facts, EPS_CONCEPTS, "USD/shares", annual=False).items():
        quarterly.setdefault(end, {})["eps"] = v

    add_fourth_quarters(annual, quarterly)

    shares_out = None
    dei = facts.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares")
    if dei:
        shares_out = sorted(dei, key=lambda r: r.get("end", ""))[-1]["val"] / 1e6

    recent = sub.get("filings", {}).get("recent", {})
    filings = []
    for i, form in enumerate(recent.get("form", [])[:400]):
        if form not in ("10-K", "10-Q", "8-K", "DEF 14A", "4", "SC 13D", "SC 13G", "20-F", "6-K"):
            continue
        acc = recent["accessionNumber"][i].replace("-", "")
        doc = recent["primaryDocument"][i]
        filings.append({
            "form": form,
            "date": recent["filingDate"][i],
            "description": recent.get("primaryDocDescription", [""] * (i + 1))[i] or form,
            "items": (recent.get("items") or [""] * (i + 1))[i],
            "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{doc}",
        })

    return {
        "source": "sec_edgar",
        "basis": "consolidated",
        "currency": "USD",
        "unit": "million",
        "name": facts.get("entityName") or sub.get("name"),
        "sic": sub.get("sic"),
        "industry": sub.get("sicDescription"),
        "fiscal_year_end": sub.get("fiscalYearEnd"),
        "website": (sub.get("website") or None),
        "annual": dict(sorted(annual.items())),
        "quarterly": dict(sorted(quarterly.items())),
        "balance": dict(sorted(balance.items())),
        "shares_outstanding_mn": shares_out,
        "filings": filings[:80],
        "provenance": res.provenance("SEC EDGAR XBRL companyfacts", 1, "US GAAP, USD millions"),
        "provenance_filings": sub_res.provenance("SEC EDGAR submissions", 1, "filing index"),
    }
