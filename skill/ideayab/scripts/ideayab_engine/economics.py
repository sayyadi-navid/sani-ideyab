"""Illustrative subscription scenario math, not a financial forecast."""
from decimal import Decimal, ROUND_HALF_UP

def integer(value, name, maximum=None):
    if type(value) is not int or value < 0 or (maximum is not None and value > maximum):
        raise ValueError(f"{name}: nonnegative integer required")
    return value

def rounded(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

def scenario_model(data):
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ValueError("economics schema_version must be 1")
    if data.get("currency") not in {"IRR", "TOMAN", "USD", "EUR"}:
        raise ValueError("explicit currency required")
    if data.get("model") != "subscription":
        raise ValueError("only subscription scenario supported")
    scenarios = data.get("scenarios")
    if not isinstance(scenarios,list) or not scenarios:
        raise ValueError("scenarios required")
    names = set()
    results = []
    for s in scenarios:
        name = s.get("name")
        if not isinstance(name,str) or not name.strip() or name in names:
            raise ValueError("unique scenario name required")
        names.add(name)
        if not isinstance(s.get("assumption_basis"), str) or not s["assumption_basis"].strip():
            raise ValueError("assumption basis required")
        fields = ("months", "initial_paid", "monthly_leads", "conversion_bps", "churn_bps",
                  "price", "variable_per_paid", "payment_fee_bps", "fixed_monthly", "cac_per_new",
                  "initial_investment", "opening_cash")
        v = {k:integer(s.get(k),k, 10000 if k.endswith("_bps") else 120 if k=="months" else None)
             for k in fields}
        if not v["months"]:
            raise ValueError("months must be positive")
        paid = v["initial_paid"]
        cash = v["opening_cash"] - v["initial_investment"]
        records=[]
        unit = v["price"] - rounded(Decimal(v["price"])*v["payment_fee_bps"]/10000) - v["variable_per_paid"]
        initial_cash_deficit = cash < 0
        first_negative = 0 if initial_cash_deficit else None
        for month in range(1, v["months"]+1):
            churn = rounded(Decimal(paid)*v["churn_bps"]/10000)
            new = rounded(Decimal(v["monthly_leads"])*v["conversion_bps"]/10000)
            paid = paid - churn + new
            revenue = paid*v["price"]
            variable = paid*v["variable_per_paid"] + rounded(Decimal(revenue)*v["payment_fee_bps"]/10000)
            acquisition = new*v["cac_per_new"]
            contribution = revenue-variable
            net = contribution-acquisition-v["fixed_monthly"]
            cash += net
            if cash < 0 and first_negative is None:
                first_negative = month
            records.append(dict(month=month, paid=paid, new=new, churned=churn,
                               gross_revenue=revenue, variable_cost=variable, acquisition_cost=acquisition,
                               contribution=contribution, operating_cash_flow=net, ending_cash=cash))
        results.append({**s, "unit_contribution_before_cac": unit,
                         "static_break_even_paid_before_cac": (v["fixed_monthly"]+unit-1)//unit if unit>0 else None,
                         "first_cash_shortfall_month": first_negative,
                         "total_gross": sum(r["gross_revenue"] for r in records),
                         "total_operating_cash_flow": sum(r["operating_cash_flow"] for r in records),
                         "ending_cash": cash, "months_result": records})
    return {**data, "scenarios":results,
            "note":"Illustrative scenario, not forecast. End-of-month paying cohort charged full month; "
                   "monthly leads constant, churn on opening cohort, acquisition only on new paying users; "
                   "taxes, refunds, financing, proration and working capital need separate inputs if material."}
