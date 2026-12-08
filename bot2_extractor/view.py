"""Model tampilan ringkas (gambar Discord & sheet periode Excel).

Kolom: [kumulatif tahun lalu, kumulatif kini, kuartal sebelumnya, kuartal kini] + pertumbuhan [YoY, QoQ].
Neraca: [akhir tahun lalu, akhir periode kini, akhir kuartal sebelumnya, akhir periode kini] -> YtD & QoQ.

Aturan tampilan yang disepakati:
- Alur laba rugi utuh: semua segmen pendapatan, semua komponen beban; rincian non-operasi hanya bila melonjak.
- Panah naik/turun berwarna menurut polaritas pos (beban naik = merah). Margin & rasio dalam bps.
- Blok hijau lembut: segmen penggerak utama, komponen yang berubah signifikan, dan lonjakan pos lain.
- Catatan kaki: 1 baris sumber + 1 catatan penting.
"""
from core import config as _cfg
from core.fmt import unit_info
from core.periods import Period

H = {"comp_growth_pct": 15, "comp_share_pct": 5, "main_exp_growth_pct": 15, "nonop_growth_pct": 30,
     "nonop_share_pbt_pct": 5, "ratio_bps": 300, "bs_ytd_pct": 30, "bs_qoq_pct": 15, "cf_growth_pct": 50,
     "cf_min_share_cfo": 0.25, "use_qoq": True}
H.update(_cfg.SETTINGS.get("highlight", {}) or {})

EXP_MAIN = {"cogs", "opex", "selling_exp", "ga_exp", "fin_cost", "tax", "provision", "core_cost"}
EXP_COMP = ("cogs_comp", "opex_comp", "core_cost_comp")
DRIVER_COMP = ("rev_seg", "core_inc_comp")
NEVER_HL = {"revenue", "gross_profit", "operating_profit", "pbt", "net_profit", "nii", "ppop", "core_income",
            "noncore_income", "np_cont", "np_total", "net_profit_core", "np_disc"}
RATIOS = {"general": [("Gross Margin", "r_gross_profit", 1), ("Operating Margin", "r_operating_profit", 1),
                      ("Net Margin", "r_net_profit", 1), ("Effective Tax Rate", "r_etr", -1),
                      ("ROE (annualized)", "r_roe", 1)],
          "bank": [("Cost to Income Ratio", "r_cir", -1), ("Cost of Credit (annualized)", "r_coc", -1),
                   ("NIM (est.)", "r_nim", 1), ("ROE (annualized)", "r_roe", 1)]}
HL_RATIOS = {"r_etr", "r_cir", "r_coc"}
MON = {3: "Mar", 6: "Jun", 9: "Sep", 12: "Dec"}


def _mlabel(p: Period) -> str:
    return f"{MON[p.end_date.month]}-{p.yy}"


def _pick(v):
    return [v[0], v[1], v[3], v[4]]


def build_view(c, m, rows, store, period: Period, evidence: dict | None = None) -> dict:
    tpl = store["template"]
    bank = tpl.startswith("bank")
    sharia = tpl == "bank_sharia"
    SC, _, _ = unit_info(store["currency"])
    DEC = 0 if store["currency"] == "IDR" else 1
    unit = "IDR Bn" if store["currency"] == "IDR" else f"{store['currency']} Mn"
    out = []

    def rnd(v):
        return None if v is None else round(v / SC, DEC)

    def gr(a, b):
        a, b = rnd(a), rnd(b)
        if a is None or b is None:
            return None
        if a == 0:
            return None
        if (a < 0) != (b < 0) and b != 0:
            return "nm"
        return (b - a) / abs(a)

    def bps(a, b):
        if a is None or b is None:
            return None
        return round((round(b * 100, 1) - round(a * 100, 1)) * 100)

    # ------------------------------------------------------------------ laba rugi
    out.append({"kind": "sec", "label_en": f"Income Statement - {unit}"})
    is_rows, started = [], False
    for r in rows:
        if r["kind"] == "section":
            if started:
                break
            started = True
            continue
        is_rows.append(r)
    parent = None
    pbt1 = (m.get("pbt") or {}).get("vals", [None] * 5)[1]
    for r in is_rows:
        key = r.get("key") or ""
        prefix = key.split("::")[0] if "::" in key else None
        if r["kind"] == "main":
            parent = r
        v = _pick(r["vals"])
        g = [r["growth"][0], r["growth"][1]]
        if prefix in DRIVER_COMP and (v[0] in (None, 0)) and v[1]:
            g[0] = "new"
        pol = 1
        if key in EXP_MAIN or (prefix in EXP_COMP):
            pol = -1
        elif key == "np_nci":
            pol = 0
        elif prefix == "nonop_comp" and any(w in r["label"].lower() for w in ("beban", "cost", "expense", "rugi")):
            pol = -1
        if key == "np_nci" and all(x is None or abs(rnd(x) or 0) < 1 for x in v):
            continue                                         # kepentingan nonpengendali tidak material
        kind = "total" if key == "net_profit" else ("comp" if r["kind"] == "comp" else "main")
        nci_mat = any(abs(rnd(x) or 0) >= 1 for x in _pick((m.get("np_nci") or {}).get("vals", [None] * 5)))
        label = "Net Profit" if key == "net_profit" and not nci_mat else r.get("label_en", r["label"])
        if key == "net_profit" and nci_mat:
            label = "Net Profit (attributable to parent)"
        row = {"kind": kind, "label_en": label, "label": r["label"], "key": key, "fmt": "num", "vals": v,
               "growth": g, "pol": pol, "hl": False, "why": None, "parent": parent.get("key") if parent and
               r["kind"] == "comp" else None, "prefix": prefix}
        out.append(row)

    # sorotan laba rugi
    by_parent = {}
    for row in out:
        if row.get("parent"):
            by_parent.setdefault(row["parent"], []).append(row)

    def num_g(x):
        return x if isinstance(x, (int, float)) else None

    for pk_, comps in by_parent.items():
        par = next((x for x in out if x.get("key") == pk_), None)
        if not par:
            continue
        pv = par["vals"]
        if comps[0]["prefix"] in DRIVER_COMP:
            # penggerak utama: searah dengan perubahan total, terbesar dulu sampai menutup seluruh perubahan
            if pv[0] is None or pv[1] is None:
                continue
            tot = pv[1] - pv[0]
            deltas = [(x, (x["vals"][1] or 0) - (x["vals"][0] or 0)) for x in comps]
            if abs(tot) < 0.01 * abs(pv[0] or 1):
                cand = sorted(deltas, key=lambda t: -abs(t[1]))[:1]
            else:
                cand = sorted([t for t in deltas if t[1] * tot > 0], key=lambda t: -abs(t[1]))
            acc = 0.0
            for x, d in cand:
                x["hl"], x["why"] = True, "driver"
                acc += abs(d)
                if acc >= abs(tot):
                    break
        else:
            share_base = abs(pv[1] or 0) or 1
            pg0, pg1 = num_g(par["growth"][0]) or 0.0, num_g(par["growth"][1]) or 0.0
            for x in comps:
                share = abs(x["vals"][1] or 0) / share_base
                g0, g1 = num_g(x["growth"][0]), num_g(x["growth"][1])
                # signifikan = menyimpang jauh dari pertumbuhan pos induknya (bukan sekadar ikut tumbuh)
                big = (g0 is not None and abs(g0 - pg0) * 100 >= H["comp_growth_pct"]) or \
                      (H["use_qoq"] and g1 is not None and abs(g1 - pg1) * 100 >= H["comp_growth_pct"])
                if big and share * 100 >= H["comp_share_pct"]:
                    x["hl"], x["why"] = True, "component"
    for row in out:
        if row["kind"] != "main" or row["key"] in NEVER_HL:
            continue
        g0, g1 = num_g(row["growth"][0]), num_g(row["growth"][1])
        if row["key"] in EXP_MAIN and row["key"] not in ("cogs", "core_cost"):
            thr = H["main_exp_growth_pct"]
            ref = {"tax": "pbt", "opex": "total_op_income" if bank else "revenue",
                   "selling_exp": "revenue", "ga_exp": "revenue"}.get(row["key"])
            rg = (m.get(ref) or {}).get("growth", [None, None, None]) if ref else [None, None, None]
            r0, r1 = num_g(rg[0]) or 0.0, num_g(rg[1]) or 0.0
            if (g0 is not None and abs(g0 - r0) * 100 >= thr) or \
                    (H["use_qoq"] and g1 is not None and abs(g1 - r1) * 100 >= thr):
                row["hl"], row["why"] = True, "spike"
        elif row["key"] in ("non_operating", "other_op_net"):
            big = (g0 is not None and abs(g0) * 100 >= H["nonop_growth_pct"]) or row["growth"][0] == "nm"
            if big and pbt1 and abs(row["vals"][1] or 0) >= abs(pbt1) * H["nonop_share_pbt_pct"] / 100:
                row["hl"], row["why"] = True, "spike"
    # rincian non-operasi: tampil hanya bila ada lonjakan
    nonop = [x for x in out if x.get("prefix") == "nonop_comp"]
    if nonop:
        nb = abs(pbt1 or 0) or 1
        spike = False
        for x in nonop:
            g0 = num_g(x["growth"][0])
            if ((g0 is not None and abs(g0) * 100 >= H["nonop_growth_pct"]) or x["growth"][0] == "nm") and \
                    abs(x["vals"][1] or 0) >= nb * H["nonop_share_pbt_pct"] / 100:
                x["hl"], x["why"], spike = True, "spike", True
        if not spike:
            out = [x for x in out if x.get("prefix") != "nonop_comp"]

    # ------------------------------------------------------------------ margin & rasio
    out.append({"kind": "sec", "label_en": "Margins & Ratios"})
    for lbl, k, pol in RATIOS["bank" if bank else "general"]:
        if k not in m:
            continue
        v = _pick(m[k]["vals"])
        if all(x is None for x in v):
            continue
        g = [bps(v[0], v[1]), bps(v[2], v[3])]
        hl = k in HL_RATIOS and any(x is not None and abs(x) >= H["ratio_bps"] for x in g)
        out.append({"kind": "main", "label_en": lbl, "label": lbl, "key": k, "fmt": "pct", "vals": v, "growth": g,
                    "pol": pol, "hl": hl, "why": "ratio" if hl else None})

    # PBV terkini: harga penutupan terakhir / (ekuitas induk laporan terbaru yang sudah terbit / saham tercatat)
    pbv_note = None
    mk = (store.get("market") or {}).get("latest")
    if mk:
        d = mk["date"]
        if mk.get("pbv"):
            pbv_note = f"PBV at close {d[8:10]}/{d[5:7]}/{d[:4]}"
            if str(mk.get("fx_source") or "").startswith("JISDOR"):
                jd = mk["fx_source"].split()[-1]
                pbv_note += (f"; FX not stated in the financial statements, converted at BI JISDOR "
                             f"IDR{mk['fx']:,.0f}/USD ({jd[8:10]}/{jd[5:7]}/{jd[:4]})")
        elif mk.get("reason"):
            pbv_note = "PBV n.a.: FX rate not available"
        out.append({"kind": "main", "label_en": "PBV (current, x)", "label": "PBV terkini", "key": "pbv",
                    "fmt": "x", "vals": [None, mk.get("pbv"), None, mk.get("pbv")], "growth": [None, None],
                    "pol": 0, "hl": False, "why": None, "na": mk.get("pbv") is None})

    # ------------------------------------------------------------------ neraca
    ye = Period(period.year - 1, 3)
    out.append({"kind": "sec", "label_en": f"Balance Sheet - {unit} (YtD: {_mlabel(ye)} vs {_mlabel(period)} | "
                                         f"QoQ: {_mlabel(period.prev())} vs {_mlabel(period)})"})

    def bsv(k):
        return [c.bs(ye, k), c.bs(period, k), c.bs(period.prev(), k), c.bs(period, k)]

    if bank:
        items = [("Financing" if sharia else "Loans", "bs_loans", 1), ("Total Assets", "bs_total_assets", 1),
                 ("Third-Party Funds" if sharia else "Customer Deposits", "bs_deposits", 1),
                 ("Total Liabilities", "bs_total_liab", 0)]
        if sharia:
            items.append(("Temporary Syirkah Funds", "bs_syirkah", 0))
        items.append(("Total Equity", "bs_equity", 1))
    else:
        items = [("Current Assets", "bs_cur_assets", 1), ("Non-current Assets", "bs_noncur_assets", 1),
                 ("Total Assets", "bs_total_assets", 1), ("Current Liabilities", "bs_cur_liab", 0),
                 ("Non-current Liabilities", "bs_noncur_liab", 0), ("Total Liabilities", "bs_total_liab", 0),
                 ("Total Equity", "bs_equity", 1)]
    bs_vals = {}
    for lbl, k, pol in items:
        v = bsv(k)
        bs_vals[k] = v
        if all(x is None for x in v):
            continue
        g = [gr(v[0], v[1]), gr(v[2], v[3])]
        hl = any(isinstance(x, float) and abs(x) * 100 >= t for x, t in zip(g, (H["bs_ytd_pct"], H["bs_qoq_pct"])))
        if k in ("bs_total_assets", "bs_total_liab", "bs_equity", "bs_deposits", "bs_loans", "bs_syirkah"):
            hl = hl and k not in ("bs_total_assets",)
        out.append({"kind": "main", "label_en": lbl, "label": lbl, "key": k, "fmt": "num", "vals": v, "growth": g,
                    "pol": pol, "hl": hl, "why": "bs" if hl else None})
    if bank:
        cur_, sav_, dep_ = bsv("dep_current"), bsv("dep_savings"), bs_vals.get("bs_deposits")
        casa = [None if None in (a, b, d) or not d else (a + b) / d for a, b, d in zip(cur_, sav_, dep_)]
        ldr = [None if None in (a, d) or not d else a / d for a, d in zip(bs_vals.get("bs_loans"), dep_)]
        for lbl, k, v, pol in (("CASA Ratio", "bs_casa", casa, 1), ("FDR" if sharia else "LDR", "bs_ldr", ldr, 0)):
            if any(x is not None for x in v):
                out.append({"kind": "main", "label_en": lbl, "label": lbl, "key": k, "fmt": "pct", "vals": v,
                            "growth": [bps(v[0], v[1]), bps(v[2], v[3])], "pol": pol, "hl": False, "why": None})

    # ------------------------------------------------------------------ arus kas
    cf_items = [("Operating Cash Flow", "cf_cfo", 1), ("Investing Cash Flow", "cf_cfi", 0),
                ("Financing Cash Flow", "cf_cff", 0), ("Net Change in Cash", "cf_netchg", 1)]
    cf_rows = []
    cfo1 = abs(_pick(c.flow("cf_cfo"))[1] or 0)
    for lbl, k, pol in cf_items:
        v = _pick(c.flow(k))
        if all(x is None for x in v):
            continue
        g = [gr(v[0], v[1]), gr(v[2], v[3])]
        hl = False
        if k in ("cf_cfi", "cf_cff", "cf_cfo"):
            mag = abs(v[1] or 0) >= H["cf_min_share_cfo"] * cfo1 if k != "cf_cfo" else True
            big = any((x == "nm") or (isinstance(x, float) and abs(x) * 100 >= H["cf_growth_pct"]) for x in g[:1])
            hl = big and mag
        cf_rows.append({"kind": "main", "label_en": lbl, "label": lbl, "key": k, "fmt": "num", "vals": v,
                        "growth": g, "pol": pol, "hl": hl, "why": "cf" if hl else None})
    end = [c.cum_py("cf_end_cash"), c.cum(period, "cf_end_cash"), c.cum(period.prev(), "cf_end_cash"),
           c.cum(period, "cf_end_cash")]
    if any(x is not None for x in end):
        cf_rows.append({"kind": "main", "label_en": "Ending Cash", "label": "Ending Cash", "key": "cf_end_cash",
                        "fmt": "num", "vals": end, "growth": [gr(end[0], end[1]), gr(end[2], end[3])], "pol": 1,
                        "hl": False, "why": None})
    if cf_rows:
        out.append({"kind": "sec", "label_en": f"Cash Flow - {unit}"})
        out += cf_rows

    q_ok = any(r.get("vals") and (r["vals"][2] is not None or r["vals"][3] is not None)
               for r in out if r["kind"] != "sec" and r.get("key") in ("revenue", "core_income", "net_profit"))
    cols = [period.same_last_year().cum_label, period.cum_label, period.prev().q_label, period.q_label]
    return {"rows": out, "cols": cols, "q_available": q_ok, "decimals": DEC, "scale": SC, "unit": unit,
            "note": _important_note(out, m, c, store, evidence, cols), "pbv_note": pbv_note}


def _important_note(out, m, c, store, ev, cols):
    """Satu catatan terpenting untuk kaki tabel (bahasa Inggris)."""
    SC, sym, _ = unit_info(store["currency"])
    unit = "bn" if store["currency"] == "IDR" else "mn"
    sym = "IDR" if store["currency"] == "IDR" else store["currency"]
    tax = (ev or {}).get("tax") or {}
    if tax.get("oneoff_tax") and tax.get("etr_ex_oneoff") is not None:
        d = next((x for x in tax["drivers"] if x["one_off"]), None)
        if d:
            return (f"Tax includes {sym}{tax['oneoff_tax'] / SC:,.1f} {unit} one-off ({d['label_en'][:60]}); "
                    f"ETR excl. this item: {tax['etr_ex_oneoff'] * 100:.1f}%.")
    new = [r["label_en"] for r in out if r.get("growth") and r["growth"][0] == "new"]
    if new:
        return f"{new[0]} is a new segment (no {cols[0]} base)."
    if c.restated:
        return "Prior-year quarterly figures are not comparable due to restatement by the company."
    if m.get("net_profit_reported"):
        return "Net profit shown excludes discontinued operations."
    return None
