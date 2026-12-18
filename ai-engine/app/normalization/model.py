"""Normalize connector payloads into one canonical company dataset + run data-quality checks.

Native currency and scale are preserved (INR crore for India, USD million for US) and labelled.
Consolidated and standalone figures are never mixed: the dataset carries a single `basis`.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone

MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

ANNUAL_METRICS = [
    "sales", "ebitda", "opm", "other_income", "interest", "depreciation", "ebit", "pbt", "tax_rate",
    "net_profit", "eps", "payout", "cfo", "cfi", "cff", "capex", "fcf", "equity", "borrowings",
    "cash_investments", "total_assets", "fixed_assets", "cwip", "receivable_days", "inventory_days",
    "payable_days", "wc_days", "roce", "roe", "shares", "rnd", "deposits",
]


def _ok(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and not math.isnan(x)


def _div(a, b):
    return a / b if _ok(a) and _ok(b) and b != 0 else None


def _label_to_date(label: str) -> date | None:
    m = re.match(r"([A-Z][a-z]{2})\s+(\d{4})", label or "")
    if not m or m.group(1) not in MONTHS:
        return None
    month, year = MONTHS[m.group(1)], int(m.group(2))
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def _fy_label(d: date) -> str:
    """Indian fiscal years end in March (FY2026 = Apr 2025-Mar 2026); calendar-year filers get CY."""
    if d.month == 12:
        return f"CY{d.year}"
    return f"FY{d.year}" if d.month <= 6 else f"FY{d.year + 1}"


def _row(table: dict, name: str, labels: list[str]) -> list:
    periods = table.get("periods", [])
    vals = table.get("rows", {}).get(name)
    if not vals:
        return [None] * len(labels)
    lookup = dict(zip(periods, vals))
    return [lookup.get(lbl) for lbl in labels]


# --------------------------------------------------------------------------- India (Screener)

FIN_WORDS = ("bank", "nbfc", "non banking", "finance", "financial company", "lending", "microfinance",
             "insurance", "credit")
NOT_BALANCE_SHEET_FIN = ("distributor", "broking", "broker", "intermediar", "asset management", "exchange",
                         "depositor", "rating", "credit card network")


def is_financial_company(scr: dict, name: str) -> bool:
    """Banks, NBFCs, housing-finance companies and insurers are valued on equity (book value / ROE).
    Leverage and operating cash flow mean something different for them, so industrial checks don't apply."""
    rows = scr["balance"].get("rows", {})
    if "Deposits" in rows:
        return True
    text = f"{scr.get('sector') or ''} {scr.get('industry') or ''} {name}".lower()
    if any(w in text for w in FIN_WORDS) and not any(w in text for w in NOT_BALANCE_SHEET_FIN):
        return True
    # balance-sheet signature of a lender: borrowed money funds most assets, almost no fixed assets
    ta = [x for x in rows.get("Total Assets", []) if _ok(x)]
    fa = [x for x in rows.get("Fixed Assets", []) if _ok(x)]
    br = [x for x in rows.get("Borrowings", []) if _ok(x)]
    if ta and fa and br and ta[-1] > 0:
        return fa[-1] / ta[-1] < 0.05 and br[-1] / ta[-1] > 0.45
    return False


def from_screener(identity, scr: dict) -> dict:
    a = scr["annual"]
    labels = [p for p in a["periods"] if _label_to_date(p)]
    ends = [_label_to_date(p) for p in labels]
    is_bank = "Deposits" in scr["balance"].get("rows", {})

    A: dict[str, list] = {}
    A["sales"] = _row(a, "Sales", labels)
    A["ebitda"] = _row(a, "Operating Profit", labels)
    A["opm"] = [v / 100 if _ok(v) else None for v in _row(a, "OPM %", labels)]
    A["other_income"] = _row(a, "Other Income", labels)
    A["interest"] = _row(a, "Interest", labels)
    A["depreciation"] = _row(a, "Depreciation", labels)
    A["pbt"] = _row(a, "Profit before tax", labels)
    A["tax_rate"] = [v / 100 if _ok(v) else None for v in _row(a, "Tax %", labels)]
    A["net_profit"] = _row(a, "Net Profit", labels)
    A["eps"] = _row(a, "EPS in Rs", labels)
    A["payout"] = [v / 100 if _ok(v) else None for v in _row(a, "Dividend Payout %", labels)]
    A["ebit"] = [(e - d) if _ok(e) and _ok(d) else None for e, d in zip(A["ebitda"], A["depreciation"])]
    if is_bank:  # for banks "Financing Profit" already nets interest expense
        A["ebit"] = [(p + i) if _ok(p) and _ok(i) else None for p, i in zip(A["pbt"], A["interest"])]

    b = scr["balance"]
    eq_cap, reserves = _row(b, "Equity Capital", labels), _row(b, "Reserves", labels)
    A["equity"] = [(x + y) if _ok(x) and _ok(y) else None for x, y in zip(eq_cap, reserves)]
    A["borrowings"] = _row(b, "Borrowings", labels)
    A["deposits"] = _row(b, "Deposits", labels)
    A["investments"] = _row(b, "Investments", labels)
    A["cash_investments"] = A["investments"]  # Screener does not split cash; investments is the liquid proxy
    A["total_assets"] = _row(b, "Total Assets", labels)
    A["total_liabilities"] = _row(b, "Total Liabilities", labels)
    A["fixed_assets"] = _row(b, "Fixed Assets", labels)
    A["cwip"] = _row(b, "CWIP", labels)

    c = scr["cashflow"]
    A["cfo"] = _row(c, "Cash from Operating Activity", labels)
    A["cfi"] = _row(c, "Cash from Investing Activity", labels)
    A["cff"] = _row(c, "Cash from Financing Activity", labels)
    fcf = _row(c, "Free Cash Flow", labels)
    A["fcf"] = fcf
    A["capex"] = [(o - f) if _ok(o) and _ok(f) else (-i if _ok(i) else None)
                  for o, f, i in zip(A["cfo"], fcf, A["cfi"])]
    if not any(_ok(x) for x in fcf):
        A["fcf"] = [(o - k) if _ok(o) and _ok(k) else None for o, k in zip(A["cfo"], A["capex"])]

    r = scr["ratios"]
    A["receivable_days"] = _row(r, "Debtor Days", labels)
    A["inventory_days"] = _row(r, "Inventory Days", labels)
    A["payable_days"] = _row(r, "Days Payable", labels)
    A["wc_days"] = _row(r, "Working Capital Days", labels)
    A["roce"] = [v / 100 if _ok(v) else None for v in _row(r, "ROCE %", labels)]
    roe_hist = [v / 100 if _ok(v) else None for v in _row(r, "ROE %", labels)]
    A["roe"] = [_div(n, (e0 + e1) / 2) if _ok(e0) and _ok(e1) else _div(n, e1)
                for n, e0, e1 in zip(A["net_profit"], [None] + A["equity"][:-1], A["equity"])]
    if any(_ok(x) for x in roe_hist):
        A["roe"] = [h if _ok(h) else c2 for h, c2 in zip(roe_hist, A["roe"])]
    if not any(_ok(x) for x in A["roce"]):
        A["roce"] = [_div(e, (q or 0) + (d or 0)) if _ok(e) else None
                     for e, q, d in zip(A["ebit"], A["equity"], A["borrowings"])]
    A["shares"] = [_div(n, e) for n, e in zip(A["net_profit"], A["eps"])]  # crore shares
    A["rnd"] = [None] * len(labels)

    ttm = {}
    if "TTM" in a["periods"]:
        ttm = {"sales": _row(a, "Sales", ["TTM"])[0], "ebitda": _row(a, "Operating Profit", ["TTM"])[0],
               "net_profit": _row(a, "Net Profit", ["TTM"])[0], "eps": _row(a, "EPS in Rs", ["TTM"])[0]}

    q = scr["quarterly"]
    ql = [p for p in q["periods"] if _label_to_date(p)]
    quarterly = {
        "labels": ql,
        "sales": _row(q, "Sales", ql),
        "ebitda": _row(q, "Operating Profit", ql),
        "opm": [v / 100 if _ok(v) else None for v in _row(q, "OPM %", ql)],
        "net_profit": _row(q, "Net Profit", ql),
        "eps": _row(q, "EPS in Rs", ql),
    }
    sh = scr["shareholding"]
    sl = sh["periods"]
    shareholding = {"labels": sl}
    for key, row in (("promoters", "Promoters"), ("fiis", "FIIs"), ("diis", "DIIs"), ("government", "Government"),
                     ("public", "Public"), ("shareholders", "No. of Shareholders")):
        shareholding[key] = _row(sh, row, sl)

    top = scr["top"]
    price, mcap = top.get("price"), top.get("market_cap")
    return {
        "company_id": identity.company_id,
        "identity": identity.to_dict(),
        "name": scr.get("name") or identity.name,
        "country": "IN",
        "currency": "INR",
        "unit": "crore",
        "per_share_unit": "INR",
        "accounting": "Ind AS",
        "basis": scr["basis"],
        "is_financial": is_financial_company(scr, scr.get("name") or identity.name),
        "sector": scr.get("sector"),
        "industry": scr.get("industry"),
        "about": scr.get("about"),
        "key_points": scr.get("key_points"),
        "website": scr.get("website"),
        "fy_labels": [_fy_label(d) for d in ends],
        "period_ends": [d.isoformat() for d in ends],
        "annual": A,
        "ttm": ttm,
        "quarterly": quarterly,
        "shareholding": shareholding,
        "market": {
            "price": price, "market_cap": mcap,
            "shares_out": _div(mcap, price),  # crore shares
            "pe": top.get("pe"), "book_value_ps": top.get("book_value"),
            "pb": _div(price, top.get("book_value")), "dividend_yield": (top.get("dividend_yield") or 0) / 100,
            "high_52w": top.get("high_52w"), "low_52w": top.get("low_52w"),
        },
        "third_party": {
            "screener": {"pros": scr.get("pros", []), "cons": scr.get("cons", []), "ranges": scr.get("ranges", {}),
                         "roce": top.get("roce"), "roe": top.get("roe")},
        },
        "documents": scr.get("documents", []),
        "provenance": [scr["provenance"]],
        "ids": {"screener_id": scr.get("screener_id"), "bse_code": scr.get("bse_code")},
    }


# --------------------------------------------------------------------------- US (SEC)

def from_sec(identity, sec: dict) -> dict:
    ann = sec["annual"]
    ends = [e for e in ann if _ok(ann[e].get("sales")) or _ok(ann[e].get("net_profit"))][-12:]
    bal = sec["balance"]
    A: dict[str, list] = {k: [] for k in ANNUAL_METRICS}
    A["total_liabilities"] = []
    for e in ends:
        r = ann[e]
        bs = bal.get(e, {})
        sales, ebit, dep = r.get("sales"), r.get("operating_income"), r.get("depreciation")
        ebitda = (ebit + dep) if _ok(ebit) and _ok(dep) else ebit
        interest = r.get("interest") or 0.0
        pbt = r.get("pbt")
        A["sales"].append(sales)
        A["ebit"].append(ebit)
        A["ebitda"].append(ebitda)
        A["opm"].append(_div(ebitda, sales))
        A["depreciation"].append(dep)
        A["interest"].append(interest)
        A["pbt"].append(pbt)
        A["other_income"].append((pbt - ebit + interest) if _ok(pbt) and _ok(ebit) else None)
        A["tax_rate"].append(_div(r.get("tax"), pbt))
        A["net_profit"].append(r.get("net_profit"))
        A["eps"].append(r.get("eps"))
        A["payout"].append(_div(r.get("dividends_paid"), r.get("net_profit")))
        cfo, capex = r.get("cfo"), r.get("capex")
        A["cfo"].append(cfo)
        A["cfi"].append(r.get("cfi"))
        A["cff"].append(r.get("cff"))
        A["capex"].append(capex)
        A["fcf"].append((cfo - capex) if _ok(cfo) and _ok(capex) else None)
        eq = bs.get("equity")
        debt = (bs.get("lt_debt") or 0) + (bs.get("st_debt") or 0) if (_ok(bs.get("lt_debt")) or _ok(bs.get("st_debt"))) else None
        A["equity"].append(eq)
        A["borrowings"].append(debt)
        A["deposits"].append(None)
        A["cash_investments"].append((bs.get("cash") or 0) + (bs.get("short_investments") or 0) if _ok(bs.get("cash")) else None)
        A["total_assets"].append(bs.get("total_assets"))
        A["total_liabilities"].append(bs.get("total_liabilities"))
        A["fixed_assets"].append(bs.get("fixed_assets"))
        A["cwip"].append(None)
        A["receivable_days"].append(_div(bs.get("receivables"), sales) * 365 if _div(bs.get("receivables"), sales) is not None else None)
        A["inventory_days"].append(_div(bs.get("inventory"), sales) * 365 if _div(bs.get("inventory"), sales) is not None else None)
        A["payable_days"].append(_div(bs.get("payables"), sales) * 365 if _div(bs.get("payables"), sales) is not None else None)
        wc = None
        if _ok(bs.get("receivables")) or _ok(bs.get("inventory")):
            wc = (bs.get("receivables") or 0) + (bs.get("inventory") or 0) - (bs.get("payables") or 0)
        A["wc_days"].append(_div(wc, sales) * 365 if _div(wc, sales) is not None else None)
        cap_emp = (eq or 0) + (debt or 0)
        A["roce"].append(_div(ebit, cap_emp) if cap_emp > 0 else None)
        A["roe"].append(_div(r.get("net_profit"), eq) if _ok(eq) and eq > 0 else None)
        A["shares"].append(r.get("diluted_shares_mn"))
        A["rnd"].append(r.get("rnd"))
    A["investments"] = A["cash_investments"]

    qd = sec["quarterly"]
    qends = list(qd)[-12:]
    quarterly = {
        "labels": [datetime.fromisoformat(e).strftime("%b %Y") for e in qends],
        "sales": [qd[e].get("sales") for e in qends],
        "ebitda": [qd[e].get("operating_income") for e in qends],
        "opm": [_div(qd[e].get("operating_income"), qd[e].get("sales")) for e in qends],
        "net_profit": [qd[e].get("net_profit") for e in qends],
        "eps": [qd[e].get("eps") for e in qends],
    }
    ttm = {}
    if len(qends) >= 4 and all(_ok(qd[e].get("sales")) for e in qends[-4:]):
        last4 = [qd[e] for e in qends[-4:]]
        ttm = {k: sum(q[k] for q in last4) for k in ("sales", "net_profit", "eps") if all(_ok(q.get(k)) for q in last4)}
        dep = next((x for x in reversed(A["depreciation"]) if _ok(x)), None)
        if all(_ok(q.get("operating_income")) for q in last4) and _ok(dep):
            ttm["ebitda"] = sum(q["operating_income"] for q in last4) + dep

    docs = [{"doc_type": f["form"].lower().replace(" ", "_"), "title": f'{f["form"]} {f["description"]}',
             "date": f["date"], "url": f["url"]} for f in sec["filings"] if f["form"] in ("10-K", "10-Q", "DEF 14A")][:12]
    return {
        "company_id": identity.company_id,
        "identity": identity.to_dict(),
        "name": sec.get("name") or identity.name,
        "country": "US",
        "currency": "USD",
        "unit": "million",
        "per_share_unit": "USD",
        "accounting": "US GAAP",
        "basis": "consolidated",
        "is_financial": (sec.get("sic") or "").startswith(("60", "61", "62", "63")),
        "sector": sec.get("industry"),
        "industry": sec.get("industry"),
        "about": "",
        "key_points": "",
        "website": sec.get("website"),
        "fy_labels": [f"FY{e[:4]}" for e in ends],
        "period_ends": ends,
        "annual": A,
        "ttm": ttm,
        "quarterly": quarterly,
        "shareholding": {"labels": []},
        "market": {"price": None, "market_cap": None, "shares_out": sec.get("shares_outstanding_mn"),
                   "pe": None, "pb": None, "dividend_yield": None},
        "third_party": {},
        "documents": docs,
        "filings": sec["filings"],
        "provenance": [sec["provenance"], sec["provenance_filings"]],
        "ids": {"cik": identity.cik},
    }


# --------------------------------------------------------------------------- market + checks

def align_us_shares(ds: dict, market_cap: float | None, price: float | None) -> None:
    """Put a US company on the share class that trades. SEC figures can be per Class A share (Berkshire: 1 A = 1,500 B),
    miss a class, or give no count at all (Alphabet), which would make the value per share meaningless."""
    if not (_ok(market_cap) and _ok(price) and price > 0):
        return
    m, A = ds["market"], ds["annual"]
    real = market_cap / price
    filed = next((x for x in reversed(A.get("shares") or []) if _ok(x)), None) or m.get("shares_out")
    if not _ok(m.get("shares_out")) or abs(m["shares_out"] / real - 1) > 0.05:
        m["shares_out"] = real
    factor = real / filed if _ok(filed) and filed > 0 else 1
    if factor > 3 or factor < 1 / 3:
        A["shares"] = [x * factor if _ok(x) else x for x in A["shares"]]
        for series in (A, ds["quarterly"]):
            series["eps"] = [x / factor if _ok(x) else x for x in series["eps"]]
        if _ok((ds.get("ttm") or {}).get("eps")):
            ds["ttm"]["eps"] /= factor
    if not any(_ok(x) for x in A["eps"]):              # earnings per share not tagged in the filings: derive it
        A["eps"] = [_div(n, real) for n in A["net_profit"]]
        ds["quarterly"]["eps"] = [_div(n, real) for n in ds["quarterly"]["net_profit"]]
        if _ok((ds.get("ttm") or {}).get("net_profit")):
            ds["ttm"]["eps"] = ds["ttm"]["net_profit"] / real


def attach_prices(ds: dict, price_payload: dict | None, stats: dict | None) -> None:
    m = ds["market"]
    if price_payload and stats:
        m["history"] = [{"date": r["date"], "close": r["close"], "adj_close": r["adj_close"]}
                        for r in price_payload["history"]]
        m["stats"] = stats
        m["price_source"] = price_payload.get("source")
        ds["provenance"].append(price_payload["provenance"])
        if not _ok(m.get("price")):
            m["price"] = stats.get("last_close")
        m.setdefault("high_52w", stats.get("high_52w"))
        m.setdefault("low_52w", stats.get("low_52w"))
    if _ok(m.get("price")) and _ok(m.get("shares_out")) and not _ok(m.get("market_cap")):
        m["market_cap"] = m["price"] * m["shares_out"]
    A = ds["annual"]
    if _ok(m.get("price")) and not _ok(m.get("pe")):
        eps = ds.get("ttm", {}).get("eps") or (A["eps"][-1] if A["eps"] else None)
        m["pe"] = _div(m["price"], eps) if _ok(eps) and eps > 0 else None
    if _ok(m.get("price")) and not _ok(m.get("pb")) and A["equity"] and _ok(A["equity"][-1]) and _ok(m.get("shares_out")):
        m["pb"] = _div(m["price"], A["equity"][-1] / m["shares_out"])


def quality_checks(ds: dict) -> dict:
    A = ds["annual"]
    checks, warnings = [], []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})
        if status in ("fail", "warn"):
            warnings.append(f"{name}: {detail}")

    # balance-sheet identity
    ta, tl, eq = (A.get("total_assets") or [None])[-1], (A.get("total_liabilities") or [None])[-1], A["equity"][-1] if A["equity"] else None
    if ds["country"] == "IN" and _ok(ta) and _ok(tl):
        gap = abs(ta - tl) / ta
        add("Balance sheet identity", "pass" if gap < 0.01 else "warn", f"assets vs liabilities gap {gap:.1%}")
    elif _ok(ta) and _ok(tl) and _ok(eq):
        gap = abs(ta - tl - eq) / ta
        add("Balance sheet identity", "pass" if gap < 0.03 else "warn",
            f"assets - liabilities - equity gap {gap:.1%} (non-controlling interest may explain small gaps)")
    else:
        add("Balance sheet identity", "n/a", "insufficient balance-sheet data")

    # PAT vs PBT x (1 - tax)
    pbt, tr, np_ = A["pbt"][-1] if A["pbt"] else None, A["tax_rate"][-1] if A["tax_rate"] else None, A["net_profit"][-1]
    if _ok(pbt) and _ok(tr) and _ok(np_) and pbt > 0:
        implied = pbt * (1 - tr)
        gap = abs(implied - np_) / abs(np_) if np_ else 1
        add("PAT reconciliation", "pass" if gap < 0.1 else "warn",
            f"PBT×(1-tax) vs reported PAT differ {gap:.1%} (minorities / associates / exceptional items)")

    # quarterly vs TTM
    q = ds["quarterly"]
    ttm = ds.get("ttm") or {}
    if len([x for x in q.get("sales", []) if _ok(x)]) >= 4 and _ok(ttm.get("sales")):
        s4 = sum(q["sales"][-4:])
        gap = abs(s4 - ttm["sales"]) / ttm["sales"]
        add("Quarterly-to-annual consistency", "pass" if gap < 0.03 else "warn", f"last 4 quarters vs TTM sales gap {gap:.1%}")

    # share-count jumps (splits/bonus/dilution)
    sh = [x for x in A.get("shares", []) if _ok(x)]
    jumps = [i for i in range(1, len(sh)) if sh[i - 1] and abs(sh[i] / sh[i - 1] - 1) > 0.3]
    add("Share-count continuity", "warn" if jumps else "pass",
        "share count changed >30% in a year (split/bonus/issuance) - per-share history may need adjustment" if jumps
        else "no unexplained share-count jumps")

    # completeness of key series (last 5 years)
    keys = ["sales", "ebitda", "net_profit", "eps", "cfo", "equity"]
    filled = sum(1 for k in keys for v in A[k][-5:] if _ok(v))
    completeness = filled / (len(keys) * min(5, max(1, len(A["sales"]))))
    add("Data completeness", "pass" if completeness > 0.9 else "warn", f"{completeness:.0%} of key 5-year fields present")

    # staleness
    stale = False
    if ds.get("period_ends"):
        last_end = date.fromisoformat(ds["period_ends"][-1])
        age = (datetime.now(timezone.utc).date() - last_end).days
        stale = age > 460
        add("Annual data freshness", "warn" if stale else "pass", f"latest fiscal year ends {last_end} ({age} days ago)")
    st = ds["market"].get("stats") or {}
    if st.get("last_date"):
        age = (datetime.now(timezone.utc).date() - date.fromisoformat(st["last_date"])).days
        add("Price freshness", "warn" if age > 7 else "pass", f"last close {st['last_date']}")
    elif not _ok(ds["market"].get("price")):
        add("Price availability", "fail", "no permitted price source available - valuation gap vs market cannot be computed")

    # cross-source conflicts (third-party vs computed)
    tj = ds.get("third_party", {}).get("tijori") or {}
    mcap = ds["market"].get("market_cap")
    tj_mcap = tj.get("ratios", {}).get("Market Cap")
    if tj_mcap and _ok(mcap):
        mm = re.search(r"[\d,]+", tj_mcap)
        if mm:
            other = float(mm.group().replace(",", ""))
            gap = abs(other - mcap) / mcap if mcap else 0
            add("Cross-source market cap", "pass" if gap < 0.05 else "warn",
                f"Screener vs Tijori market cap differ {gap:.1%}")

    return {"checks": checks, "warnings": warnings, "stale": stale, "completeness": round(completeness, 3),
            "data_cutoff": datetime.now(timezone.utc).isoformat(timespec="seconds")}
