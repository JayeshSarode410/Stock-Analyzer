"""Synthetic company dataset for deterministic tests (INR crore)."""


def dataset(n=10, sales0=1000.0, g=0.15, margin=0.20, shares=10.0, price=500.0, debt=200.0):
    sales = [sales0 * (1 + g) ** i for i in range(n)]
    ebitda = [s * margin for s in sales]
    dep = [s * 0.03 for s in sales]
    interest = [20.0] * n
    oi = [s * 0.01 for s in sales]
    pbt = [e - d - i + o for e, d, i, o in zip(ebitda, dep, interest, oi)]
    tax = [0.25] * n
    np_ = [p * 0.75 for p in pbt]
    eps = [x / shares for x in np_]
    equity = [500.0 + 300 * i for i in range(n)]
    A = {
        "sales": sales, "ebitda": ebitda, "opm": [margin] * n, "other_income": oi, "interest": interest,
        "depreciation": dep, "ebit": [e - d for e, d in zip(ebitda, dep)], "pbt": pbt, "tax_rate": tax,
        "net_profit": np_, "eps": eps, "payout": [0.2] * n, "cfo": [x * 0.9 for x in ebitda],
        "cfi": [-s * 0.05 for s in sales], "cff": [0.0] * n, "capex": [s * 0.05 for s in sales],
        "fcf": [e * 0.9 - s * 0.05 for e, s in zip(ebitda, sales)], "equity": equity, "borrowings": [debt] * n,
        "cash_investments": [50.0] * n, "investments": [50.0] * n, "total_assets": [e + debt + 100 for e in equity],
        "total_liabilities": [e + debt + 100 for e in equity], "fixed_assets": [s * 0.4 for s in sales], "cwip": [10.0] * n,
        "receivable_days": [60.0] * n, "inventory_days": [50.0] * n, "payable_days": [40.0] * n, "wc_days": [70.0] * n,
        "roce": [0.25] * n, "roe": [0.2] * n, "shares": [shares] * n, "rnd": [None] * n, "deposits": [None] * n,
    }
    return {
        "company_id": "NSE:TEST", "identity": {}, "name": "Test Co", "country": "IN", "currency": "INR", "unit": "crore",
        "per_share_unit": "INR", "accounting": "Ind AS", "basis": "consolidated", "is_financial": False,
        "sector": "Industrial Products", "industry": "Cables", "about": "", "key_points": "",
        "fy_labels": [f"FY{2017 + i}" for i in range(n)], "period_ends": [f"{2017 + i}-03-31" for i in range(n)],
        "annual": A, "ttm": {}, "quarterly": {"labels": [], "sales": [], "ebitda": [], "opm": [], "net_profit": [], "eps": []},
        "shareholding": {"labels": []}, "market": {"price": price, "market_cap": price * shares, "shares_out": shares},
        "third_party": {}, "events": [], "quality": {"completeness": 1.0, "warnings": []},
    }
