"""Tiga laporan utama (laba rugi, neraca, arus kas) dalam bahasa Inggris, tanpa proyeksi.

Kolom: FY tahun lalu-1, FY tahun lalu, kumulatif periode yang sama tahun lalu (versi disajikan kembali di laporan
terbaru), kumulatif periode berjalan. Neraca: Dec tahun lalu-1, Dec tahun lalu, akhir periode tahun lalu, akhir periode
berjalan. Baris mengikuti templat emiten (umum, bank, pembiayaan) dan hanya baris yang punya angka yang ditampilkan.
Baris turunan (mis. "Other Assets") dihitung dari total dikurangi komponennya, dan cek imbang dicatat di `checks`.
"""
from core.periods import Period

NEG = {"cogs", "selling_exp", "ga_exp", "fin_cost", "tax", "np_nci", "core_cost", "opex", "provision", "cf_capex",
       "cf_dividends"}

IS_ROWS = {
    "general": [("revenue", "Revenue", ""), ("cogs", "Cost of Revenue", ""), ("gross_profit", "Gross Profit", "b"),
                ("selling_exp", "Selling Expenses", ""), ("ga_exp", "General & Administrative Expenses", ""),
                ("operating_profit", "Operating Profit", "b"), ("fin_income", "Finance Income", ""),
                ("fin_cost", "Finance Costs", ""), ("other_nonop", "Other Income (Expenses), net", ""),
                ("pbt", "Profit Before Tax", "b"), ("tax", "Tax Expense", ""),
                ("np_total", "Profit for the Period", "b"), ("np_nci", "Non-controlling Interests", ""),
                ("net_profit", "Net Profit Attributable to Parent", "b")],
    "bank": [("core_income", "Interest Income", ""), ("core_cost", "Interest Expense", ""),
             ("nii", "Net Interest Income", "b"), ("noncore_income", "Non-Interest Income", ""),
             ("total_op_income", "Total Operating Income", "b"), ("opex", "Operating Expenses", ""),
             ("ppop", "Pre-Provision Operating Profit", "b"), ("provision", "Provision Expenses", ""),
             ("other_nonop", "Non-Operating Items, net", ""), ("pbt", "Profit Before Tax", "b"),
             ("tax", "Tax Expense", ""), ("np_total", "Profit for the Period", "b"),
             ("np_nci", "Non-controlling Interests", ""), ("net_profit", "Net Profit Attributable to Parent", "b")],
    "financing": [("revenue", "Revenue", ""), ("core_cost", "Interest & Finance Costs", ""),
                  ("net_revenue", "Net Revenue", "b"), ("opex", "Operating Expenses", ""),
                  ("provision", "Provision for Impairment", ""), ("other_nonop", "Other Items, net", ""),
                  ("pbt", "Profit Before Tax", "b"), ("tax", "Tax Expense", ""),
                  ("np_total", "Profit for the Period", "b"), ("np_nci", "Non-controlling Interests", ""),
                  ("net_profit", "Net Profit Attributable to Parent", "b")],
}
BS_ROWS = {
    "general": [("bs_cash", "Cash & Equivalents", ""), ("bs_receivables", "Receivables", ""),
                ("bs_inventories", "Inventories", ""), ("oth_cur", "Other Current Assets", ""),
                ("bs_cur_assets", "Total Current Assets", "b"), ("bs_noncur_assets", "Total Non-current Assets", "b"),
                ("bs_total_assets", "Total Assets", "b"), ("bs_payables", "Payables", ""),
                ("oth_cur_liab", "Other Current Liabilities", ""), ("bs_cur_liab", "Total Current Liabilities", "b"),
                ("bs_noncur_liab", "Total Non-current Liabilities", "b"), ("bs_total_liab", "Total Liabilities", "b"),
                ("bs_equity_parent", "Equity Attributable to Parent", ""), ("nci_eq", "Non-controlling Interests", ""),
                ("bs_equity", "Total Equity", "b"), ("tle", "Total Liabilities & Equity", "b"),
                ("bs_debt", "memo: Interest-Bearing Debt", "s")],
    "bank": [("bs_loans", "Loans", ""), ("bs_ea_other", "Other Earning Assets", ""), ("oth_assets", "Other Assets", ""),
             ("bs_total_assets", "Total Assets", "b"), ("dep_current", "Current Accounts", "s"),
             ("dep_savings", "Savings Accounts", "s"), ("dep_time", "Time Deposits", "s"),
             ("bs_deposits", "Customer Deposits", ""), ("oth_liab", "Other Liabilities", ""),
             ("bs_total_liab", "Total Liabilities", "b"), ("bs_syirkah", "Temporary Syirkah Funds", ""),
             ("bs_equity_parent", "Equity Attributable to Parent", ""), ("nci_eq", "Non-controlling Interests", ""),
             ("bs_equity", "Total Equity", "b"), ("tle", "Total Liabilities, Syirkah & Equity", "b")],
}
BS_ROWS["financing"] = BS_ROWS["general"]
CF_ROWS = [("cf_cfo", "Operating Cash Flow", ""), ("cf_cfi", "Investing Cash Flow", ""),
           ("cf_capex", "of which: Capital Expenditure", "s"), ("cf_cff", "Financing Cash Flow", ""),
           ("cf_dividends", "of which: Dividends Paid", "s"), ("cf_fx", "Effect of Exchange Rate Changes", ""),
           ("cf_netchg", "Net Change in Cash", "b"), ("cf_end_cash", "Ending Cash", "b")]


def _family(tpl: str) -> str:
    return "bank" if tpl.startswith("bank") else ("financing" if tpl == "financing" else "general")


def _derive(e: dict, fam: str) -> dict:
    e = dict(e)

    def has(*k):
        return all(e.get(x) is not None for x in k)
    if has("bs_total_assets", "bs_loans", "bs_ea_other"):
        e["oth_assets"] = e["bs_total_assets"] - e["bs_loans"] - e["bs_ea_other"]
    if has("bs_total_liab", "bs_deposits"):
        e["oth_liab"] = e["bs_total_liab"] - e["bs_deposits"]
    if has("bs_cur_assets") and any(e.get(k) is not None for k in ("bs_cash", "bs_receivables", "bs_inventories")):
        e["oth_cur"] = e["bs_cur_assets"] - sum(e.get(k) or 0 for k in ("bs_cash", "bs_receivables", "bs_inventories"))
    if has("bs_cur_liab", "bs_payables"):
        e["oth_cur_liab"] = e["bs_cur_liab"] - e["bs_payables"]
    if has("bs_equity", "bs_equity_parent"):
        e["nci_eq"] = e["bs_equity"] - e["bs_equity_parent"]
    if has("bs_total_liab", "bs_equity"):
        e["tle"] = e["bs_total_liab"] + (e.get("bs_syirkah") or 0) + e["bs_equity"]
    if has("pbt"):                                   # pos di antara laba usaha dan laba sebelum pajak
        if fam == "general" and has("operating_profit"):
            e["other_nonop"] = e["pbt"] - e["operating_profit"] - (e.get("fin_income") or 0) + abs(e.get("fin_cost") or 0)
        elif fam == "bank" and has("ppop", "provision"):
            e["other_nonop"] = e["pbt"] - e["ppop"] + abs(e["provision"])
        elif fam == "financing" and has("net_revenue", "opex", "provision"):
            e["other_nonop"] = e["pbt"] - e["net_revenue"] + abs(e["opex"]) + abs(e["provision"])
        if abs(e.get("other_nonop") or 0) < 1:
            e["other_nonop"] = 0.0
    return e


def build(store: dict, P: Period, years: int = 2) -> dict:
    """years = jumlah tahun buku penuh sebelum periode berjalan (2 = tabel ringkas; 4 = spreadsheet 3-statement).
    Tahun yang belum ada datanya tetap tampil sebagai kolom kosong (n.a.)."""
    fam = _family(store["template"])
    per = store["periods"]

    def side(key, which):
        ent = per.get(key)
        return _derive((ent or {}).get(which) or {}, fam) if ent else {}

    def fy_side(y):                                   # tahun buku y: laporan tahunannya, atau pembanding tahun y+1
        return side(Period(y, 3).key, "cur") or side(Period(y + 1, 3).key, "prior") or (
            side(P.key, "prior") if P.idx == 3 and y == P.year - 1 else {})

    fy = Period(P.year - 1, 3)
    fy_e = fy_side(P.year - 1)
    cur_e, py_e = side(P.key, "cur"), side(P.key, "prior")
    py_bs = side(P.same_last_year().key, "cur") if P.idx != 3 else fy_e
    ys = list(range(P.year - years, P.year))
    flow_cols = [(f"FY{str(y)[-2:]}", fy_side(y)) for y in ys]
    if P.idx != 3:
        cum = f"{3 * (P.idx + 1)}M"
        flow_cols += [(f"{cum}{P.same_last_year().yy}", py_e), (f"{cum}{P.yy}", cur_e)]
    mon = {0: "Mar", 1: "Jun", 2: "Sep", 3: "Dec"}
    bs_cols = [(f"Dec-{str(y)[-2:]}", fy_side(y)) for y in ys]
    if P.idx != 3:
        bs_cols += [(f"{mon[P.idx]}-{P.same_last_year().yy}", py_bs), (f"{mon[P.idx]}-{P.yy}", cur_e)]
    out = {"family": fam, "currency": store.get("currency", "IDR"), "sections": [], "checks": []}

    if years == 2 and not fy_side(P.year - 2):        # perilaku lama: FY-2 dari pembanding laporan FY-1
        flow_cols[0] = (flow_cols[0][0], side(fy.key, "prior"))
        bs_cols[0] = (bs_cols[0][0], side(fy.key, "prior"))

    def section(title, rows, cols):
        body = []
        for k, label, style in rows:
            vals = [c[1].get(k) for c in cols]
            if all(v is None for v in vals) or (k == "other_nonop" and all(not v for v in vals)):
                continue
            vals = [None if v is None else (-abs(v) if k in NEG else v) for v in vals]
            body.append({"key": k, "label": label, "style": style, "vals": vals})
        if body:
            out["sections"].append({"title": title, "cols": [c[0] for c in cols], "rows": body})

    section("Income Statement", IS_ROWS[fam], flow_cols)
    section("Balance Sheet", BS_ROWS[fam], bs_cols)
    section("Cash Flow Statement", CF_ROWS, flow_cols)
    # cek imbang neraca per kolom (toleransi 5% sesuai aturan)
    for name, e in bs_cols:
        ta, tle = e.get("bs_total_assets"), e.get("tle")
        if ta and tle is not None:
            gap = abs(ta - tle) / abs(ta)
            out["checks"].append({"kolom": name, "selisih_pct": round(gap * 100, 3), "ok": gap <= 0.05})
    return out
