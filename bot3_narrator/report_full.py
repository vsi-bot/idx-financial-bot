"""Laporan lengkap /pdf dan /word (format Equity Research VSI, mengikuti templat PPT OMED).

Halaman 1  : kop, kotak Stock Information + Shareholders, judul 5-7 kata, narasi analisis.
Halaman 2  : tabel kinerja (tabel yang sama dengan rilis bot), pertumbuhan hijau bila naik, merah bila turun.
Halaman 3  : tiga laporan keuangan (tanpa proyeksi).
Halaman 4  : disclaimer, disalin utuh dari PDF OMED (assets/report/disclaimer.pdf), tidak diubah.

Narasi: versi Claude Duet bila sudah ada di _ClaudeDuet/hasil dan lolos pemeriksaan angka (toleransi 5%);
bila belum, versi bot (siap pakai). Tidak ada penyebutan AI/otomatis di berkas untuk nasabah.
"""
import base64
import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import config as cfg

log = logging.getLogger(__name__)
A = Path(__file__).resolve().parent.parent / "assets" / "report"
UP, DOWN = "#00B050", "#FF0000"
MON = {"id": ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
              "November", "Desember"],
       "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December"]}
QMON = {0: "Mar", 1: "Jun", 2: "Sep", 3: "Dec"}
SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"

T = {
    "id": {"is": "Laba Rugi", "bs": "Neraca", "cf": "Arus Kas", "unit": {"IDR": "Miliar Rupiah", "USD": "Juta USD"},
           "p2": "Ikhtisar Kinerja", "p3": "Ikhtisar Keuangan", "public": "Masyarakat/Public",
           "src": "Sumber: Laporan Keuangan Perusahaan ({k}), VSI Research",
           "fn_hold": "Pemegang saham ≥1% per {d}.", "fn_ff": "Per {d}.",
           "fn_val": "PER menggunakan laba bersih 12 bulan terakhir; PBV menggunakan ekuitas per {d}.",
           "note": "Angka {py} disajikan kembali sesuai laporan keuangan {cy}. Kolom kuartalan dihitung dari selisih "
                   "laporan kumulatif.",
           "note_nim": " NIM (estimasi) dihitung dari rata-rata aset produktif dan dapat berbeda dengan NIM yang "
                       "dilaporkan perseroan.",
           "range": "Kisaran 52 minggu", "perf": "Price Performance", "chart_l": ("Saham", "IHSG")},
    "en": {"is": "Income Statement", "bs": "Balance Sheet", "cf": "Cash Flow", "unit": {"IDR": "Rp Billion",
                                                                                        "USD": "US$ Million"},
           "p2": "Performance Summary", "p3": "Financial Summary", "public": "Public",
           "src": "Source: Company Financial Statements ({k}), VSI Research",
           "fn_hold": "Shareholders with ≥1% ownership as of {d}.", "fn_ff": "As of {d}.",
           "fn_val": "PER is based on trailing twelve-month net profit; PBV is based on equity as of {d}.",
           "note": "{py} figures are restated as presented in the {cy} financial statements. Quarterly figures are "
                   "derived from cumulative reports.",
           "note_nim": " NIM (est.) is calculated on average earning assets and may differ from the NIM reported by "
                       "the company.",
           "range": "52-week range", "perf": "Price Performance", "chart_l": ("Stock", "JCI")},
}
ID_LABEL = {   # label Inggris -> Indonesia untuk versi ID (sisanya memakai label asli laporan)
    "Revenue": "Pendapatan", "Cost of Revenue": "Beban Pokok Pendapatan", "Gross Profit": "Laba Kotor",
    "Selling Expenses": "Beban Penjualan", "General & Administrative Expenses": "Beban Umum & Administrasi",
    "Operating Profit": "Laba Usaha", "Finance Income": "Pendapatan Keuangan", "Finance Costs": "Beban Keuangan",
    "Other Income (Expenses), net": "Pendapatan (Beban) Lain-lain, bersih", "Profit Before Tax": "Laba Sebelum Pajak",
    "Tax Expense": "Beban Pajak", "Profit for the Period": "Laba Periode Berjalan",
    "Non-controlling Interests": "Kepentingan Nonpengendali",
    "Net Profit Attributable to Parent": "Laba Bersih Entitas Induk",
    "Net Profit (attributable to parent)": "Laba Bersih Entitas Induk", "Interest Income": "Pendapatan Bunga",
    "Interest Expense": "Beban Bunga", "Net Interest Income": "Pendapatan Bunga Bersih",
    "Net Interest Income (NII)": "Pendapatan Bunga Bersih (NII)", "Non-Interest Income": "Pendapatan Non-Bunga",
    "Total Operating Income": "Total Pendapatan Operasional", "Operating Expenses": "Beban Operasional",
    "Pre-Provision Operating Profit": "Laba Operasional Sebelum Pencadangan",
    "Pre-Provision Operating Profit (PPOP)": "Laba Sebelum Pencadangan (PPOP)",
    "Provision Expenses": "Beban Pencadangan", "Non-Operating Items, net": "Pos Non-Operasional, bersih",
    "Interest & Finance Costs": "Beban Bunga & Keuangan", "Net Revenue": "Pendapatan Bersih",
    "Provision for Impairment": "Beban Penurunan Nilai", "Other Items, net": "Pos Lain-lain, bersih",
    "Cash & Equivalents": "Kas & Setara Kas", "Receivables": "Piutang", "Inventories": "Persediaan",
    "Other Current Assets": "Aset Lancar Lainnya", "Total Current Assets": "Total Aset Lancar",
    "Total Non-current Assets": "Total Aset Tidak Lancar", "Total Assets": "Total Aset", "Payables": "Utang Usaha",
    "Other Current Liabilities": "Liabilitas Jangka Pendek Lainnya",
    "Total Current Liabilities": "Total Liabilitas Jangka Pendek",
    "Total Non-current Liabilities": "Total Liabilitas Jangka Panjang", "Total Liabilities": "Total Liabilitas",
    "Equity Attributable to Parent": "Ekuitas Entitas Induk", "Total Equity": "Total Ekuitas",
    "Total Liabilities & Equity": "Total Liabilitas & Ekuitas", "memo: Interest-Bearing Debt": "memo: Utang Berbunga",
    "Loans": "Kredit", "Other Earning Assets": "Aset Produktif Lainnya", "Other Assets": "Aset Lainnya",
    "Current Accounts": "Giro", "Savings Accounts": "Tabungan", "Time Deposits": "Deposito",
    "Customer Deposits": "Dana Pihak Ketiga", "Other Liabilities": "Liabilitas Lainnya",
    "Temporary Syirkah Funds": "Dana Syirkah Temporer",
    "Total Liabilities, Syirkah & Equity": "Total Liabilitas, Syirkah & Ekuitas",
    "Operating Cash Flow": "Arus Kas Operasi", "Investing Cash Flow": "Arus Kas Investasi",
    "of which: Capital Expenditure": "di antaranya: Belanja Modal", "Financing Cash Flow": "Arus Kas Pendanaan",
    "of which: Dividends Paid": "di antaranya: Dividen Dibayar",
    "Effect of Exchange Rate Changes": "Pengaruh Selisih Kurs", "Net Change in Cash": "Kenaikan (Penurunan) Kas",
    "Ending Cash": "Kas Akhir", "Others": "Lainnya", "CASA Ratio": "Rasio CASA", "Gross Margin": "Marjin Kotor",
    "Net Margin": "Marjin Bersih", "Operating Margin": "Marjin Usaha", "Current Assets": "Aset Lancar",
    "Non-current Assets": "Aset Tidak Lancar", "Current Liabilities": "Liabilitas Jangka Pendek",
    "Non-current Liabilities": "Liabilitas Jangka Panjang", "Non-operating Items (net)": "Pos Non-Operasional (bersih)",
    "Net Profit attributable to parent": "Laba Bersih Entitas Induk", "Financing": "Pembiayaan",
    "Third-Party Funds": "Dana Pihak Ketiga", "FDR": "FDR", "LDR": "LDR",
}


def _id_reverse():
    """Label Inggris komponen (config/labels_en.yaml) -> label Indonesia aslinya."""
    try:
        import yaml
        ex = (yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "labels_en.yaml").read_text(
            encoding="utf-8")) or {}).get("exact") or {}
        rev = {}
        for idn, en in ex.items():
            rev.setdefault(en, idn)
        return rev
    except Exception:
        return {}


for _en, _idn in _id_reverse().items():
    ID_LABEL.setdefault(_en, _idn)


# ------------------------------------------------------------------ format angka
def num(v, lang, dec=1):
    if v is None:
        return "-"
    s = f"{abs(v):,.{dec}f}"
    if lang == "id":
        s = s.replace(",", "§").replace(".", ",").replace("§", ".")
    return f"({s})" if v < 0 else s


def pctf(v, lang, dec=1, sign=False):
    if v is None:
        return "-"
    s = num(abs(v) * 100, lang, dec) + "%"
    return ("+" if v > 0 else "-" if v < 0 else "") + s if sign else ("-" if v < 0 else "") + s


def money(v, cur, lang):
    """Nominal untuk narasi: Rp45,2 triliun / Rp45.2 trillion / US$1.2 billion."""
    if v is None:
        return "-"
    a = abs(v)
    if cur == "USD":
        unit, d = ((1e9, "miliar" if lang == "id" else "billion") if a >= 1e9 else
                   (1e6, "juta" if lang == "id" else "million"))
        return f"US${num(a / unit, lang, 1)} {d}"
    unit, d = ((1e12, "triliun" if lang == "id" else "trillion") if a >= 1e12 else
               (1e9, "miliar" if lang == "id" else "billion"))
    return f"Rp{num(a / unit, lang, 1)} {d}"


def fdate(iso, lang):
    if not iso:
        return ""
    d = datetime.fromisoformat(str(iso)[:10])
    return f"{d.day} {MON[lang][d.month - 1]} {d.year}"


def nice_name(s):
    words = []
    for w in str(s).split():
        u = w.upper().strip(".,")
        words.append(w if u in ("PT", "TBK", "CV", "LTD", "PTE", "BV", "NV", "II", "III") or len(w) <= 2 and w.isupper()
                     and u in ("PT",) else w.capitalize())
    out = " ".join(words)
    return re.sub(r"\bTbk\b", "Tbk", re.sub(r"\bTBK\b", "Tbk", out, flags=re.I))


def b64(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def label(text, lang):
    return ID_LABEL.get(text, text) if lang == "id" else text


def growth_cell(g, kind, lang):
    """Pertumbuhan: hijau bila naik, merah bila turun (tanda apa adanya)."""
    if g is None:
        return "<td></td>"
    if g == "nm" or isinstance(g, str):
        return "<td>n.m.</td>"
    if kind == "pct":                                 # rasio: perubahan dalam bps
        txt = ("+" if g > 0 else "") + num(g, lang, 0).replace("(", "-").replace(")", "") + " bps"
    else:
        txt = pctf(g, lang, 1, sign=True)
    col = UP if g > 0 else DOWN if g < 0 else "#000"
    return f'<td style="color:{col}">{txt}</td>'


# ------------------------------------------------------------------ tabel halaman 2 & 3
# baris tabel kinerja (halaman 2) per keluarga templat: (kunci, label ID, label EN, gaya)  gaya: b=tebal, s=sub
IS_KEYS = {
    "bank": [("core_income", "Pendapatan Bunga", "Interest Income", ""), ("core_cost", "Beban Bunga", "Interest Expense", ""),
             ("nii", "Pendapatan Bunga Bersih", "Net Interest Income", "b"),
             ("noncore_income", "Pendapatan Non-Bunga", "Non-Interest Income", ""),
             ("opex", "Beban Operasional", "Operating Expenses", ""),
             ("ppop", "Laba Operasional Sebelum Pencadangan", "Pre-Provision Operating Profit", "b"),
             ("provision", "Beban Pencadangan", "Provision Expenses", ""),
             ("pbt", "Laba Sebelum Pajak", "Profit Before Tax", "b"), ("tax", "Beban Pajak", "Tax Expense", ""),
             ("net_profit", "Laba Bersih Atribusi Induk", "Net Profit Attributable to Parent", "b")],
    "general": [("revenue", "Pendapatan", "Revenue", ""), ("cogs", "Beban Pokok Pendapatan", "Cost of Revenue", ""),
                ("gross_profit", "Laba Kotor", "Gross Profit", "b"), ("opex", "Beban Usaha", "Operating Expenses", ""),
                ("operating_profit", "Laba Usaha", "Operating Profit", "b"),
                ("non_operating", "Pendapatan (Beban) Lain-lain", "Other Income (Expenses)", ""),
                ("pbt", "Laba Sebelum Pajak", "Profit Before Tax", "b"), ("tax", "Beban Pajak", "Tax Expense", ""),
                ("net_profit", "Laba Bersih Atribusi Induk", "Net Profit Attributable to Parent", "b")],
    "financing": [("revenue", "Pendapatan", "Revenue", ""),
                  ("core_cost", "Beban Bunga & Keuangan", "Interest & Finance Costs", ""),
                  ("net_revenue", "Pendapatan Bersih", "Net Revenue", "b"), ("opex", "Beban Operasional", "Operating Expenses", ""),
                  ("provision", "Beban Penurunan Nilai", "Provision for Impairment", ""),
                  ("pbt", "Laba Sebelum Pajak", "Profit Before Tax", "b"), ("tax", "Beban Pajak", "Tax Expense", ""),
                  ("net_profit", "Laba Bersih Atribusi Induk", "Net Profit Attributable to Parent", "b")],
}
BS_KEYS = {
    "bank": [("bs_loans", "Kredit", "Loans", ""), ("bs_deposits", "Dana Pihak Ketiga", "Customer Deposits", ""),
             ("dep_current", "Giro", "Current Accounts", "s"), ("dep_savings", "Tabungan", "Savings Accounts", "s"),
             ("dep_time", "Deposito", "Time Deposits", "s"), ("bs_total_assets", "Total Aset", "Total Assets", "b"),
             ("bs_equity_parent", "Ekuitas Atribusi Induk", "Equity Attributable to Parent", "")],
    "general": [("bs_cash", "Kas & Setara Kas", "Cash & Equivalents", ""),
                ("bs_cur_assets", "Aset Lancar", "Current Assets", ""), ("bs_total_assets", "Total Aset", "Total Assets", "b"),
                ("bs_debt", "Utang Berbunga", "Interest-Bearing Debt", ""),
                ("bs_total_liab", "Total Liabilitas", "Total Liabilities", ""),
                ("bs_equity_parent", "Ekuitas Atribusi Induk", "Equity Attributable to Parent", "")],
}
BS_KEYS["financing"] = BS_KEYS["general"]
# rasio: (kunci, label ID, label EN, format)  format: pct | x | d (hari)
RATIO_KEYS = {
    "bank": [("r_cir", "Cost to Income Ratio", "Cost to Income Ratio", "pct"),
             ("r_coc", "Cost of Credit (disetahunkan)", "Cost of Credit (annualized)", "pct2"),
             ("r_nim", "NIM (estimasi)", "NIM (est.)", "pct"), ("r_roe", "ROE (disetahunkan)", "ROE (annualized)", "pct"),
             ("r_casa", "Rasio CASA", "CASA Ratio", "pct"), ("r_ldr", "LDR", "LDR", "pct"), ("r_fdr", "FDR", "FDR", "pct")],
    "general": [("r_gross_profit", "Marjin Laba Kotor", "Gross Margin", "pct"),
                ("r_operating_profit", "Marjin Laba Usaha", "Operating Margin", "pct"),
                ("r_net_profit", "Marjin Laba Bersih", "Net Margin", "pct"), ("r_roe", "ROE (disetahunkan)", "ROE (annualized)", "pct"),
                ("r_nde", "Net Debt to Equity", "Net Debt to Equity", "x"),
                ("r_icr", "Interest Coverage Ratio", "Interest Coverage Ratio", "x")],
    "financing": [("r_cir", "Cost to Income Ratio", "Cost to Income Ratio", "pct"),
                  ("r_pbt_margin", "Marjin Laba Sebelum Pajak", "Pretax Margin", "pct"),
                  ("r_net_profit", "Marjin Laba Bersih", "Net Margin", "pct"), ("r_roe", "ROE (disetahunkan)", "ROE (annualized)", "pct"),
                  ("r_icr", "Interest Coverage Ratio", "Interest Coverage Ratio", "x"),
                  ("r_nde", "Net Debt to Equity", "Net Debt to Equity", "x")],
}
COST = {"core_cost", "cogs", "opex", "provision", "tax"}
RATIO_HEAD = {"id": "Rasio Utama", "en": "Key Ratios"}


def _family(table, data):
    t = data.get("template") or table.get("template") or ""
    return "bank" if t.startswith("bank") else ("financing" if t == "financing" else "general")


def perf_table(table, data, P, lang, flags=()):
    """Tabel halaman 2 (format contoh yang disetujui): laba rugi kumulatif + kuartalan, neraca YtD/QoQ, rasio utama.
    Angka 1 desimal, beban dalam kurung, pertumbuhan hijau bila naik dan merah bila turun."""
    from core.fmt import unit_info
    cur = data.get("currency", "IDR")
    div = unit_info(cur)[0]
    fam = _family(table, data)
    m = table["m"]
    q_ok = bool(table.get("q_available"))
    unit = T[lang]["unit"].get(cur, cur)
    li = 1 if lang == "en" else 0
    py, prev = P.same_last_year(), P.prev()
    pm = f"{QMON[prev.idx]}-{prev.yy}"
    is_h = [py.cum_label, P.cum_label, "YoY"] + ([py.q_label, prev.q_label, P.q_label, "QoQ"] if q_ok else [])
    ncol = len(is_h)
    out, n = ['<table class="t">'], 0

    def hide(lab_id, lab_en):
        return lab_id in flags or lab_en in flags

    def head(title, heads):
        return f'<tr class="h"><th>{title}</th>' + "".join(f"<th>{h}</th>" for h in heads) + "</tr>"

    # laba rugi
    out.append(head(f"{T[lang]['is']} ({unit})", is_h))
    for row in IS_KEYS[fam]:
        k, style = row[0], row[3]
        e = m.get(k)
        if not isinstance(e, dict) or e.get("vals", [None, None])[1] is None or hide(row[1], row[2]):
            continue
        v, g = e["vals"], (e.get("growth") or []) + [None] * 3
        sg = -1 if k in COST else 1
        f = lambda x: "-" if x is None else num(sg * abs(x) / div if sg < 0 else x / div, lang, 1)
        cells = [f"<td>{f(v[0])}</td><td>{f(v[1])}</td>", growth_cell(g[0], "num", lang)]
        if q_ok:
            cells += [f"<td>{f(v[2])}</td><td>{f(v[3])}</td><td>{f(v[4])}</td>", growth_cell(g[1], "num", lang)]
        out.append(f'<tr class="{style}"><td>{html.escape(row[1 + li])}</td>{"".join(cells)}</tr>')
        n += 1
    # neraca: Des tahun lalu, akhir periode, YtD | (kosong), akhir kuartal lalu, akhir periode, QoQ
    per = data.get("periods", {})

    def bs(pk, side, k):
        return ((per.get(pk) or {}).get(side) or {}).get(k)

    fy = f"{P.year - 1}-audit"
    bs_h = [f"Dec-{int(P.yy) - 1:02d}", f"{QMON[P.idx]}-{P.yy}", "YtD"] + (
        ["", pm, f"{QMON[P.idx]}-{P.yy}", "QoQ"] if q_ok else [])
    rows = []
    for row in BS_KEYS[fam]:
        k = row[0]
        c = bs(P.key, "cur", k)
        if c is None or hide(row[1], row[2]):
            continue
        d0 = bs(fy, "cur", k)
        d0 = bs(P.key, "prior", k) if d0 is None else d0
        p0 = bs(prev.key, "cur", k) if prev.year == P.year else d0
        rows.append((row, d0, c, p0))
    if rows:
        out.append(head(f"{T[lang]['bs']} ({unit})", bs_h + [""] * (ncol - len(bs_h))))
        for row, d0, c, p0 in rows:
            gy = None if not d0 else c / d0 - 1
            gq = None if not p0 else c / p0 - 1
            f = lambda x: "-" if x is None else num(x / div, lang, 1)
            cells = [f"<td>{f(d0)}</td><td>{f(c)}</td>", growth_cell(gy, "num", lang)]
            if q_ok:
                cells += [f"<td></td><td>{f(p0)}</td><td>{f(c)}</td>", growth_cell(gq, "num", lang)]
            cls = {"s": "sub", "b": "b"}.get(row[3], "")
            out.append(f'<tr class="{cls}"><td>{html.escape(row[1 + li])}</td>{"".join(cells)}</tr>')
            n += 1
    # rasio utama
    rrows = []
    for k, lid, len_, fmt in RATIO_KEYS[fam]:
        e = m.get(k)
        if isinstance(e, dict) and e.get("vals") and e["vals"][1] is not None and not hide(lid, len_):
            rrows.append((lid, len_, fmt, e["vals"]))
    if rrows:
        out.append(head(RATIO_HEAD[lang], is_h[:2] + [""] + (is_h[3:6] + [""] if q_ok else [])))
        for lid, len_, fmt, v in rrows:
            def f(x):
                if x is None:
                    return "-"
                if fmt == "x":
                    return num(x, lang, 2) + "x"
                return pctf(x, lang, 2 if fmt == "pct2" else 1)
            cells = [f"<td>{f(v[0])}</td><td>{f(v[1])}</td><td></td>"]
            if q_ok:
                cells += [f"<td>{f(v[2])}</td><td>{f(v[3])}</td><td>{f(v[4])}</td><td></td>"]
            out.append(f'<tr><td>{html.escape(lid if lang == "id" else len_)}</td>{"".join(cells)}</tr>')
            n += 1
    out.append("</table>")
    return "".join(out), n


def three_table(data, P, lang):
    from bot2_extractor import statements
    from core.fmt import unit_info
    st3 = statements.build(data, P)
    div = unit_info(st3["currency"])[0]
    dec = 1
    unit = T[lang]["unit"].get(st3["currency"], st3["currency"])
    key = {"Income Statement": "is", "Balance Sheet": "bs", "Cash Flow Statement": "cf"}
    out, n = [], 0
    for s in st3["sections"]:
        keep = [j for j in range(len(s["cols"])) if any(r["vals"][j] is not None for r in s["rows"])]
        out.append(f'<table class="t"><tr class="h"><th>{T[lang][key[s["title"]]]} ({unit})</th>' +
                   "".join(f"<th>{s['cols'][j]}</th>" for j in keep) + "</tr>")
        for r in s["rows"]:
            cls = {"b": "b", "s": "sub"}.get(r["style"], "")
            out.append(f'<tr class="{cls}"><td>{html.escape(label(r["label"], lang))}</td>' +
                       "".join(f"<td>{num(None if r['vals'][j] is None else r['vals'][j] / div, lang, dec)}</td>"
                               for j in keep) + "</tr>")
            n += 1
        out.append("</table>")
    return "".join(out), n


# ------------------------------------------------------------------ narasi
def _title_fallback(table, P, lang):
    m = table["m"]
    for k in ("net_profit", "pbt", "operating_profit", "revenue", "total_op_income"):
        g = ((m.get(k) or {}).get("growth") or [None])[0] if isinstance(m.get(k), dict) else None
        if isinstance(g, (int, float)):
            break
    else:
        return ("Ringkasan Kinerja Keuangan " + P.cum_label) if lang == "id" else f"Financial Performance Review {P.cum_label}"
    nm = {"net_profit": ("Laba Bersih", "Net Profit"), "pbt": ("Laba Sebelum Pajak", "Pretax Profit"),
          "operating_profit": ("Laba Usaha", "Operating Profit"), "revenue": ("Pendapatan", "Revenue"),
          "total_op_income": ("Pendapatan Operasional", "Operating Income")}[k]
    if lang == "id":
        return f"{nm[0]} {'Naik' if g >= 0 else 'Turun'} {pctf(abs(g), 'id')} pada {P.cum_label}"
    return f"{nm[1]} {'Rises' if g >= 0 else 'Falls'} {pctf(abs(g), 'en')} in {P.cum_label}"


def _md(text):
    t = html.escape(text)
    t = re.sub(r"&lt;(/?)(b|i)&gt;", r"<\1\2>", t)        # tebal/miring dari narasi analis tetap berlaku
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", t)


def _bot_sections_id(paras):
    """Narasi bot (Bahasa Indonesia) -> [(judul, isi_html)]."""
    secs, head, buf = [], "", []
    for p in paras:
        for ln in p.split("\n"):
            ln = ln.strip()
            if not ln or re.match(rf"^[{SUP}]+⁾?\s", ln) or ln.lower().startswith(("sumber", "catatan")):
                continue
            m = re.fullmatch(r"\*\*(.+?)\*\*:?", ln)
            if m:
                if buf:
                    secs.append((head, buf))
                head, buf = m.group(1), []
                continue
            buf.append(re.sub(r"^(•|\d+\.)\s*", "", ln))
    if buf:
        secs.append((head, buf))
    out = []
    for h, items in secs:
        if h:
            out.append((h, " ".join(_md(x) for x in items)))
        else:
            out += [("", _md(x)) for x in items]
    return out


def _bot_sections_en(table, data, P):
    """Narasi bot berbahasa Inggris dari angka tabel (dipakai bila versi analis belum tersedia)."""
    cur = data.get("currency", "IDR")
    v = table["view"]
    want = ["revenue", "core_income", "gross_profit", "nii", "total_op_income", "opex", "provision", "operating_profit",
            "pbt", "net_profit"]
    rows = {r.get("key"): r for r in v["rows"] if r.get("kind") in ("main", "total") and r.get("fmt") == "num"}
    sec = None
    bs = {}
    for r in v["rows"]:
        if r.get("kind") == "sec":
            sec = r["label_en"].lower()
        elif sec and sec.startswith("balance") and r.get("fmt") == "num" and r.get("kind") == "main":
            bs[r["key"]] = r

    def nm(r):
        return re.sub(r"\s*\(.*?\)", "", r["label_en"]).strip().lower().replace("nii", "NII")

    def verb(g):
        return "rose" if g > 0 else "declined" if g < 0 else "was flat"

    earn = []
    for k in want:
        r = rows.get(k)
        g = (r or {}).get("growth", [None])[0] if r else None
        if r and isinstance(g, float):
            earn.append(f"{nm(r).capitalize()} {verb(g)} {pctf(abs(g), 'en')} YoY to {money(r['vals'][1], cur, 'en')} "
                        f"in {P.cum_label}.")
    out = []
    if earn:
        out.append(("Earnings Overview", " ".join(earn[:6])))
    np_ = rows.get("net_profit")
    if np_ and table.get("q_available") and isinstance((np_.get("growth") or [None, None])[1], float):
        g = np_["growth"][1]
        out.append(("Quarterly Performance", f"On a quarterly basis, net profit {verb(g)} {pctf(abs(g), 'en')} QoQ to "
                                              f"{money(np_['vals'][3], cur, 'en')} in {P.q_label}."))
    bsl = []
    for k in ("bs_loans", "bs_deposits", "bs_total_assets", "bs_total_liab", "bs_equity"):
        r = bs.get(k)
        g = (r or {}).get("growth", [None])[0] if r else None
        if r and isinstance(g, float):
            bsl.append(f"{nm(r).capitalize()} {verb(g)} {pctf(abs(g), 'en')} YtD to {money(r['vals'][1], cur, 'en')}.")
    if bsl:
        out.append(("Balance Sheet", " ".join(bsl)))
    return out


def narrative(st, data, P, table, lang, allow_fallback=True):
    """(judul, [(subjudul, isi_html)], [catatan kaki], sumber) — Duet bila lolos, selain itu versi bot."""
    from bot3_narrator import duet
    kode = data["ticker"]
    try:
        pkg = None
        f = st.find(st.folder(f"{duet.DIR}/antrean"), f"{duet.key(kode, P)}.json")
        if f:
            local = cfg.WORK_DIR / f"pkg_{duet.key(kode, P)}.json"
            st.download(f["id"], local)
            pkg = json.loads(local.read_text(encoding="utf-8"))
        res, why = duet.read_result(st, kode, P, pkg)
        if res and res.get(lang):
            part = res[lang]
            return (part["judul"], [(p.get("judul", ""), _md(p.get("isi", ""))) for p in part["poin"]],
                    list(part.get("catatan_kaki") or []), "duet")
        if why and why not in ("belum ada narasi Duet", "folder hasil belum ada"):
            from core import pelacak
            d = pelacak.load(st, kode)
            pelacak.add(d, kode, P.label, f"Narasi Duet ditolak: {why}"[:300], "_ClaudeDuet/hasil", "Bot",
                        "Narasi", "Duet menulis ulang sesuai paket", "Laporan memakai narasi versi bot")
            pelacak.save(st, d)
    except Exception as e:
        log.info("%s %s: narasi Duet tidak dipakai: %s", kode, P.label, e)
    if not allow_fallback:
        return None
    title = _title_fallback(table, P, lang)
    if lang == "id":
        from bot3_narrator import narrative as nar
        try:
            from core import docs
            data["docs"] = {"facts": docs.load_facts(st, kode, P)}
        except Exception:
            data["docs"] = {"facts": []}
        _, paras, _ = nar.build(table, data)
        return title, _bot_sections_id(paras), [], "bot"
    return title, _bot_sections_en(table, data, P), [], "bot"


# ------------------------------------------------------------------ grafik harga (SVG)
def price_chart(chart, lang):
    s, i = chart.get("saham") or {}, chart.get("ihsg") or {}
    days = sorted(set(s) & set(i))
    if len(days) < 20:
        return ""
    W, H, pad = 250, 125, 18
    a0, b0 = s[days[0]], i[days[0]]
    ys = [s[d] / a0 * 100 for d in days]
    yi = [i[d] / b0 * 100 for d in days]
    lo, hi = min(ys + yi), max(ys + yi)
    span = (hi - lo) or 1

    def pts(arr):
        return " ".join(f"{pad + (W - pad - 4) * k / (len(arr) - 1):.1f},{4 + (H - pad - 4) * (hi - y) / span:.1f}"
                        for k, y in enumerate(arr))
    l1, l2 = T[lang]["chart_l"]
    return (f'<svg viewBox="0 0 {W} {H}" width="100%"><g font-size="7" fill="#404040">'
            f'<text x="{pad}" y="{H - 4}">{days[0][:7]}</text><text x="{W - 4}" y="{H - 4}" text-anchor="end">'
            f'{days[-1][:7]}</text></g>'
            f'<line x1="{pad}" y1="{H - pad}" x2="{W - 4}" y2="{H - pad}" stroke="#BFBFBF" stroke-width=".5"/>'
            f'<polyline fill="none" stroke="#7F7F7F" stroke-width="1" points="{pts(yi)}"/>'
            f'<polyline fill="none" stroke="#C00000" stroke-width="1.2" points="{pts(ys)}"/>'
            f'<g font-size="7"><rect x="{pad}" y="2" width="8" height="2" fill="#C00000"/><text x="{pad + 11}" y="5">'
            f'{l1}</text><rect x="{pad + 45}" y="2" width="8" height="2" fill="#7F7F7F"/><text x="{pad + 56}" y="5">'
            f'{l2}</text></g></svg>')


# ------------------------------------------------------------------ HTML
def css():
    F = A / "fonts"
    return f"""
@font-face {{ font-family: SegoeL; src: url({b64(F / 'selawkl.ttf', 'font/ttf')}); font-weight: 300 }}
@font-face {{ font-family: SegoeL; src: url({b64(F / 'selawk.ttf', 'font/ttf')}); font-weight: 700 }}
@font-face {{ font-family: Mont; src: url({b64(F / 'Montserrat.ttf', 'font/ttf')}); font-weight: 100 900 }}
@font-face {{ font-family: Dia; src: url({b64(F / 'DejaVuSans.ttf', 'font/ttf')}) }}
@page {{ size: 190.5mm 275.2mm; margin: 0 }}
* {{ box-sizing: border-box }}
body {{ margin: 0; font-family: SegoeL, sans-serif; font-weight: 300; color: #000; font-size: 8pt }}
b {{ font-weight: 700 }}
.page {{ width: 190.5mm; height: 275.2mm; position: relative; overflow: hidden; page-break-after: always }}
.abs {{ position: absolute }}
.hdr {{ left: 0; top: 0; width: 190.5mm; height: 37.8mm }}
.logo {{ left: 114.9mm; top: 4.7mm; width: 72.1mm; height: 14.2mm }}
.er {{ left: 3.5mm; top: 25.8mm; width: 90mm; height: 10.3mm; color: #fff; font-family: Mont; font-weight: 300;
      font-size: 20pt; letter-spacing: 3pt; line-height: 10.3mm; white-space: nowrap }}
.dt {{ left: 104.4mm; top: 28.1mm; width: 83.1mm; height: 7.3mm; color: #fff; font-family: Mont; font-weight: 300;
      font-size: 10.5pt; letter-spacing: 3pt; text-align: right; line-height: 7.3mm; white-space: nowrap }}
.ftr {{ left: 0; top: 268.9mm; width: 190.5mm; height: 6.2mm }}
.url {{ left: 3.5mm; top: 269.3mm; width: 182.8mm; height: 5.6mm; color: #fff; font-size: 7pt; letter-spacing: 3pt;
       text-align: center; line-height: 5.6mm }}
.pn {{ left: 145.5mm; top: 268.5mm; width: 42.9mm; height: 6.7mm; color: #fff; font-size: 8pt; text-align: right;
      line-height: 6.7mm; padding-right: 1.5mm }}
.tick {{ left: 15.7mm; top: 42mm; width: 45.6mm; height: 19.4mm; text-align: center; color: #C00000;
        font-weight: 700; font-size: 30pt; line-height: 19.4mm; letter-spacing: 2pt }}
.ilogo {{ left: 15.7mm; top: 42mm; width: 45.6mm; height: 19.4mm; object-fit: contain }}
.co {{ left: 78.3mm; top: 42.1mm; width: 107.9mm; height: 8.5mm; text-align: right; font-size: 14pt; font-weight: 700 }}
.tg {{ left: 82.2mm; top: 49.9mm; width: 104.3mm; height: 6.4mm; text-align: right; font-size: 9pt; font-style: italic }}
.ih {{ left: 77.6mm; top: 61.8mm; width: 108.6mm; height: 8.5mm; font-size: 14pt; font-weight: 700; color: #C00000;
      white-space: nowrap }}
.body {{ left: 75.5mm; top: 69.8mm; width: 111.1mm; height: 196mm; overflow: hidden }}
.sec h4 {{ font-size: 1em; font-weight: 700; margin: 1.3mm 0 .3mm; padding-left: 5mm; text-indent: -5mm }}
.dia {{ color: #FF0000; display: inline-block; width: 5mm; text-indent: 0; font-size: 7.5pt; font-family: Dia }}
.sec p {{ margin: 0 0 0 5mm; text-align: justify; line-height: 1.24 }}
.sec.nb p {{ margin-top: 1.2mm; padding-left: 5mm; text-indent: -5mm; margin-left: 0 }}
.fnm {{ margin: 2mm 0 0 5mm; font-size: 6.3pt; color: #404040; line-height: 1.25 }}
.side {{ left: 5mm; width: 67mm }}
.side table {{ width: 100%; border-collapse: collapse; font-size: 8pt }}
.side th {{ text-align: left; font-size: 11pt; font-weight: 700; padding: 0 0 1.2mm; border-bottom: .75pt solid #000 }}
.side td {{ padding: 1.55mm 0; border-bottom: .4pt solid #BFBFBF }}
.side td:first-child {{ font-weight: 700 }}
.side td:last-child {{ text-align: right }}
.sfn {{ left: 5mm; width: 67mm; font-size: 6.5pt; color: #404040; line-height: 1.3 }}
.ra {{ left: 5.1mm; top: 237.7mm; width: 66.1mm; font-size: 10pt; line-height: 1.45 }}
.ra .t {{ font-size: 14pt; font-weight: 700; margin-bottom: .8mm }}
.bar {{ left: 2.9mm; top: 39.9mm; width: 183mm; height: 7.9mm; font-size: 12pt; line-height: 7.9mm }}
.bar .dia {{ color: #C00000; width: auto; margin-right: 2mm; font-size: 11pt }}
.tbl {{ left: 8.7mm; top: 49mm; width: 173.1mm }}
table.t {{ width: 100%; border-collapse: collapse; font-size: 8pt; margin-bottom: 3.2mm; font-variant-numeric: tabular-nums }}
table.t th, table.t td {{ padding: .75mm 1mm; text-align: right; white-space: nowrap }}
table.t th:first-child, table.t td:first-child {{ text-align: left; white-space: normal }}
table.t tr.h th {{ font-weight: 700; border-bottom: .75pt solid #000; padding-top: 1.6mm }}
table.t tr.b td {{ font-weight: 700; border-top: .5pt solid #000 }}
table.t tr.sub td:first-child {{ padding-left: 4.5mm }}
table.t td {{ border-bottom: .3pt solid #D9D9D9 }}
.dense table.t td, .dense table.t th {{ padding-top: .45mm; padding-bottom: .45mm }}
.dense2 table.t {{ font-size: 7.3pt }}
.tsrc {{ margin-top: -1.6mm; padding-right: 1mm; text-align: right; font-size: 8pt; font-style: italic }}
.tnote {{ margin-top: 1.2mm; font-size: 6.5pt; color: #404040; line-height: 1.3 }}
"""


def _chrome(n, img):
    return (f'<img class="abs hdr" src="{img["hdr"]}"><img class="abs logo" src="{img["logo"]}">'
            f'<img class="abs ftr" src="{img["ftr"]}"><div class="abs url">http://www.victoria-sekuritas.co.id</div>'
            f'<div class="abs pn">{n}</div>')


def _side(top, title, rows):
    return (f'<div class="abs side" style="top:{top:.1f}mm"><table><tr><th colspan="2">{title}</th></tr>' +
            "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in rows) + "</table></div>")


ROW_MM, HEAD_MM = 6.55, 5.9


def stock_rows(info, lang, cur):
    r = []
    if info.get("price"):
        r.append(("Current Price", f"Rp{num(info['price'], lang, 0)}"))
    if info.get("shares"):
        r.append(("Shares Outstanding (mn)", num(info["shares"] / 1e6, lang, 0)))
    if info.get("mcap"):
        r.append(("Market cap (Rp bn)", num(info["mcap"] / 1e9, lang, 1)))
    if info.get("per") and info["per"] > 0:
        r.append(("PER TTM (x)", num(info["per"], lang, 2) + "x"))
    if info.get("pbv") and info["pbv"] > 0:
        r.append(("PBV (x)", num(info["pbv"], lang, 2) + "x"))
    if info.get("free_float") is not None:
        r.append(("Free Float (%)²⁾", num(info["free_float"], lang, 2) + "%"))
    return r


def build_html(data, P, table, info, nar, lang, logo_path=None, flags=()):
    title, secs, notes, _src = nar
    t = T[lang]
    kode = data["ticker"]
    cur = data.get("currency", "IDR")
    img = {"hdr": b64(A / "header.jpg", "image/jpeg"), "ftr": b64(A / "footer.jpg", "image/jpeg"),
           "logo": b64(A / "logo_vsi.png", "image/png")}
    today = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    prof = info.get("profil") or {}
    company = data.get("name") or prof.get("nama") or kode
    tag = prof.get("bidang_usaha_en" if lang == "en" else "bidang_usaha") or ""
    # kotak kiri: tinggi dihitung agar catatan kaki tepat di bawah tabel pemegang saham
    srows = stock_rows(info, lang, cur)
    y = 65.6
    side = _side(y, "Stock Information", srows) if srows else ""
    y += HEAD_MM + ROW_MM * len(srows) + 5.5 if srows else 0
    hold = [(html.escape(nice_name(n)), num(p, lang, 2) + "%") for n, p in info.get("holders") or []]
    if hold and info.get("public") is not None:
        hold.append((t["public"], num(info["public"], lang, 2) + "%"))
    if hold:
        side += _side(y, "Shareholders Composition¹⁾", hold)
        y += HEAD_MM + ROW_MM * len(hold) + 1.8
    sfn = []
    if hold and info.get("own_date"):
        sfn.append("¹⁾ " + t["fn_hold"].format(d=fdate(info["own_date"], lang)))
    if info.get("free_float") is not None and info.get("ff_date"):
        sfn.append("²⁾ " + t["fn_ff"].format(d=fdate(info["ff_date"], lang)))
    if info.get("per") or info.get("pbv"):
        eq_end = P.end_date.isoformat() if hasattr(P.end_date, "isoformat") else str(P.end_date)
        sfn.append(t["fn_val"].format(d=fdate(eq_end, lang)))
    if sfn:
        side += f'<div class="abs sfn" style="top:{y:.1f}mm">' + "<br>".join(sfn) + "</div>"
        y += 3.2 * len(sfn) + 3
    if info.get("low52") and info.get("high52"):
        pr = [(t["range"], f"Rp{num(info['low52'], lang, 0)} - Rp{num(info['high52'], lang, 0)}")]
        side += _side(y, t["perf"], pr)
        y += HEAD_MM + ROW_MM + 1
        ch = price_chart(info.get("chart") or {}, lang)
        if ch and y + 36 < 236:
            side += f'<div class="abs side" style="top:{y:.1f}mm;height:34mm">{ch}</div>'
    tick = (f'<img class="abs ilogo" src="{b64(logo_path, "image/png")}">' if logo_path else
            f'<div class="abs tick">{kode}</div>')
    body = "".join(
        (f'<div class="sec"><h4><span class="dia">❖</span>{html.escape(h)}</h4><p>{p}</p></div>' if h else
         f'<div class="sec nb"><p><span class="dia">❖</span>{p}</p></div>') for h, p in secs)
    if notes:
        body += '<div class="fnm">' + "<br>".join(html.escape(n) for n in notes) + "</div>"
    p1 = ('<div class="page">' + _chrome(1, img) +
          f'<div class="abs er">Equity Research</div><div class="abs dt">{fdate(today, lang)}</div>{tick}'
          f'<div class="abs co">{html.escape(company)}</div><div class="abs tg">{html.escape(tag)}</div>'
          f'<div class="abs ih" id="ih">{html.escape(title)}</div><div class="abs body" id="body">{body}</div>{side}'
          '<div class="abs ra"><div class="t">Research Analyst</div><b>Research Division</b><br>'
          'research@victoria-sekuritas.co.id<br>+62-21 3000 8898</div></div>')
    bar = lambda s: f'<div class="abs bar"><span class="dia">❖</span>{html.escape(s)}</div>'
    pt, n2 = perf_table(table, data, P, lang, flags)
    src = t["src"].format(k=kode)
    py = P.same_last_year().cum_label
    note = t["note"].format(py=py, cy=P.cum_label) + (t["note_nim"] if _family(table, data) == "bank" else "")
    # sumber & catatan menempel tepat di bawah tabel, rata kanan sejajar tepi kanan tabel
    p2 = ('<div class="page">' + _chrome(2, img) + bar(f"{t['p2']} – {company} ({kode})") +
          f'<div class="abs tbl">{pt}<div class="tsrc">{html.escape(src)}</div>'
          f'<div class="tnote">{html.escape(note)}</div></div></div>')
    tt, n3 = three_table(data, P, lang)
    p3 = ('<div class="page">' + _chrome(3, img) + bar(f"{t['p3']} – {company} ({kode})") +
          f'<div class="abs tbl">{tt}<div class="tsrc">{html.escape(src)}</div></div></div>')
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{kode} {P.cum_label}</title>'
            f'<style>{css()}</style></head><body>{p1}{p2}{p3}</body></html>')


FIT_JS = """() => {
  const b = document.getElementById('body'), ih = document.getElementById('ih');
  let fs = 8.0;
  while (b.scrollHeight > b.clientHeight + 1 && fs > 7.0) { fs -= 0.1; b.style.fontSize = fs + 'pt'; }
  let ts = 14;
  while (ih.scrollWidth > ih.clientWidth + 1 && ts > 11) { ts -= 0.5; ih.style.fontSize = ts + 'pt'; }
  const mm = 96 / 25.4, limit = 264 * mm;              // tabel + sumber + catatan tidak boleh menabrak footer
  let tfs = [];
  document.querySelectorAll('.tbl').forEach(t => {
    let f = parseFloat(getComputedStyle(t.querySelector('table')).fontSize) * 0.75;
    t.querySelectorAll('td, th').forEach(c => { c.style.paddingTop = c.style.paddingBottom = ''; });
    let pad = 0.75;
    while (t.offsetTop + t.offsetHeight > limit && (pad > 0.3 || f > 6.5)) {
      if (pad > 0.3) { pad -= 0.15; } else { f -= 0.2; }
      t.querySelectorAll('td, th').forEach(c => { c.style.paddingTop = c.style.paddingBottom = pad + 'mm'; });
      t.querySelectorAll('table').forEach(x => { x.style.fontSize = f + 'pt'; x.style.marginBottom = '2mm'; });
    }
    tfs.push(Math.round(f * 10) / 10);
  });
  return {fs, ts, tfs, overflow: b.scrollHeight > b.clientHeight + 1};
}"""


def render_pdf(html_text: str, out: Path) -> dict:
    from playwright.sync_api import sync_playwright
    from pypdf import PdfReader, PdfWriter
    tmp_html = out.with_suffix(".html")
    tmp_html.write_text(html_text, encoding="utf-8")
    body_pdf = out.with_name(out.stem + "_isi.pdf")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(tmp_html.resolve().as_uri())
        fit = pg.evaluate(FIT_JS)
        pg.pdf(path=str(body_pdf), width="190.5mm", height="275.2mm", print_background=True,
               prefer_css_page_size=True)
        b.close()
    w = PdfWriter()
    for page in PdfReader(str(body_pdf)).pages:
        w.add_page(page)
    w.add_page(PdfReader(str(A / "disclaimer.pdf")).pages[0])     # halaman terakhir: utuh dari OMED
    w.add_metadata({"/Title": out.stem, "/Author": "PT Victoria Sekuritas Indonesia", "/Creator": "VSI Research",
                    "/Producer": "VSI Research"})
    with open(out, "wb") as fh:
        w.write(fh)
    tmp_html.unlink(missing_ok=True)
    body_pdf.unlink(missing_ok=True)
    return fit


# ------------------------------------------------------------------ DOCX
def build_docx(data, P, table, info, nar, lang, out: Path, logo_path=None, flags=()):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor
    title, secs, notes, _ = nar
    t = T[lang]
    kode = data["ticker"]
    cur = data.get("currency", "IDR")
    RED, DIA = RGBColor(0xC0, 0, 0), RGBColor(0xFF, 0, 0)
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Mm(190.5), Mm(275.2)
    s.left_margin = s.right_margin = Mm(8.7)
    s.top_margin, s.bottom_margin = Mm(42), Mm(12)
    s.header_distance, s.footer_distance = Mm(0), Mm(0)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Segoe UI Light", Pt(8)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Segoe UI Light")
    st.paragraph_format.space_after = Pt(0)
    hp = s.header.paragraphs[0]
    hp.paragraph_format.left_indent = Mm(-8.7)
    hp.add_run().add_picture(str(A / "header.jpg"), width=Mm(190.5))
    fp = s.footer.paragraphs[0]
    fp.paragraph_format.left_indent = Mm(-8.7)
    fp.add_run().add_picture(str(A / "footer.jpg"), width=Mm(190.5))

    def para(text="", size=8, bold=False, color=None, italic=False, align=None, after=0):
        p = d.add_paragraph()
        if text:
            r = p.add_run(text)
            r.font.size, r.bold, r.italic = Pt(size), bold, italic
            if color:
                r.font.color.rgb = color
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(after)
        return p

    def rich(p, html_text):
        parts = re.split(r"(<b>.*?</b>|<i>.*?</i>)", html_text)
        for part in parts:
            if not part:
                continue
            bold, ital = part.startswith("<b>"), part.startswith("<i>")
            r = p.add_run(html.unescape(re.sub(r"<[^>]+>", "", part)))
            r.bold, r.italic = bold, ital

    def no_borders(tbl):
        tblPr = tbl._tbl.tblPr
        b = OxmlElement("w:tblBorders")
        for e in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = OxmlElement(f"w:{e}")
            el.set(qn("w:val"), "nil")
            b.append(el)
        tblPr.append(b)

    def compact(tbl):
        tblPr = tbl._tbl.tblPr
        mar = OxmlElement("w:tblCellMar")
        for side_, v in (("top", 0), ("bottom", 0), ("left", 40), ("right", 40)):
            el = OxmlElement(f"w:{side_}")
            el.set(qn("w:w"), str(v)), el.set(qn("w:type"), "dxa")
            mar.append(el)
        tblPr.append(mar)

    def bottom_line(cell, sz=4, color="BFBFBF"):
        tcPr = cell._tc.get_or_add_tcPr()
        b = OxmlElement("w:tcBorders")
        el = OxmlElement("w:bottom")
        el.set(qn("w:val"), "single"), el.set(qn("w:sz"), str(sz)), el.set(qn("w:color"), color)
        b.append(el)
        tcPr.append(b)

    # halaman 1: dua kolom (kiri info saham, kanan narasi)
    para(data.get("name") or kode, 14, True, align=WD_ALIGN_PARAGRAPH.RIGHT)
    prof = info.get("profil") or {}
    tag = prof.get("bidang_usaha_en" if lang == "en" else "bidang_usaha") or ""
    if tag:
        para(tag, 9, italic=True, align=WD_ALIGN_PARAGRAPH.RIGHT)
    lay = d.add_table(rows=1, cols=2)
    no_borders(lay)
    L, R = lay.rows[0].cells
    L.width, R.width = Mm(67), Mm(106)
    lp = L.paragraphs[0]
    if logo_path:
        lp.add_run().add_picture(str(logo_path), width=Mm(45))
    else:
        r = lp.add_run(kode)
        r.bold, r.font.size, r.font.color.rgb = True, Pt(30), RED

    def side(title_, rows):
        p = L.add_paragraph()
        r = p.add_run(title_)
        r.bold, r.font.size = True, Pt(11)
        tb = L.add_table(rows=0, cols=2)
        for a, b in rows:
            c = tb.add_row().cells
            c[0].text, c[1].text = a, b
            c[0].paragraphs[0].runs[0].bold = True
            c[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
            for x in c:
                bottom_line(x)

    srows = stock_rows(info, lang, cur)
    if srows:
        side("Stock Information", srows)
    hold = [(nice_name(n), num(p, lang, 2) + "%") for n, p in info.get("holders") or []]
    if hold and info.get("public") is not None:
        hold.append((t["public"], num(info["public"], lang, 2) + "%"))
    if hold:
        side("Shareholders Composition¹⁾", hold)
    fn = []
    if hold and info.get("own_date"):
        fn.append("¹⁾ " + t["fn_hold"].format(d=fdate(info["own_date"], lang)))
    if info.get("free_float") is not None and info.get("ff_date"):
        fn.append("²⁾ " + t["fn_ff"].format(d=fdate(info["ff_date"], lang)))
    for x in fn:
        r = L.add_paragraph().add_run(x)
        r.font.size, r.font.color.rgb = Pt(6.5), RGBColor(0x40, 0x40, 0x40)
    p = L.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    r = p.add_run("Research Analyst")
    r.bold, r.font.size = True, Pt(14)
    for i, x in enumerate(("Research Division", "research@victoria-sekuritas.co.id", "+62-21 3000 8898")):
        r = L.add_paragraph().add_run(x)
        r.font.size, r.bold = Pt(10), i == 0
    rp = R.paragraphs[0]
    r = rp.add_run(title)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(14), RED
    for h, body in secs:
        p = R.add_paragraph()
        p.paragraph_format.space_before = Pt(3)
        r = p.add_run("❖ ")
        r.font.color.rgb, r.font.size = DIA, Pt(7.5)
        if h:
            r2 = p.add_run(h)
            r2.bold = True
            p = R.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.left_indent = Mm(5)
        rich(p, body)
    for n in notes:
        r = R.add_paragraph().add_run(n)
        r.font.size, r.font.color.rgb = Pt(6.3), RGBColor(0x40, 0x40, 0x40)

    # halaman 2 & 3: tabel
    def table_page(heading, html_table):
        d.add_section(WD_SECTION.NEW_PAGE)
        p = para()
        r = p.add_run("❖ ")
        r.font.color.rgb, r.font.size = RED, Pt(11)
        r = p.add_run(heading)
        r.font.size = Pt(12)
        rows = re.findall(r"<tr class=\"([^\"]*)\">(.*?)</tr>", html_table)
        ncol = max(len(re.findall(r"<t[hd][^>]*>", x)) for _, x in rows)
        tb = d.add_table(rows=0, cols=ncol)
        no_borders(tb)
        tb.autofit = False
        compact(tb)
        first = 62 if ncol > 5 else 85
        widths = [Mm(first)] + [Mm((173 - first) / (ncol - 1))] * (ncol - 1)
        for j, w in enumerate(widths):
            tb.columns[j].width = w
        for cls, inner in rows:
            cells_ = re.findall(r"<t([hd])([^>]*)>(.*?)</t[hd]>", inner)
            row_ = tb.add_row()
            c = row_.cells
            for j, w in enumerate(widths):
                c[j].width = w
                c[j].paragraphs[0].paragraph_format.space_after = Pt(0)
            for j, (kind, attr, txt) in enumerate(cells_[:ncol]):
                c[j].text = html.unescape(re.sub(r"<[^>]+>", "", txt))
                run = c[j].paragraphs[0].runs[0] if c[j].paragraphs[0].runs else None
                if j:
                    c[j].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
                if run:
                    run.font.size = Pt(7)
                    run.bold = kind == "h" or "b" in cls.split()
                    m = re.search(r"color:#([0-9A-Fa-f]{6})", attr)
                    if m:
                        run.font.color.rgb = RGBColor.from_string(m.group(1).upper())
                    if j == 0 and "sub" in cls.split():
                        c[j].paragraphs[0].paragraph_format.left_indent = Mm(4.5)
                bottom_line(c[j], 6 if kind == "h" else 2, "000000" if kind == "h" else "D9D9D9")
        para(t["src"].format(k=kode), 8, italic=True, align=WD_ALIGN_PARAGRAPH.RIGHT)

    company = data.get("name") or kode
    table_page(f"{t['p2']} – {company} ({kode})", perf_table(table, data, P, lang, flags)[0])
    table_page(f"{t['p3']} – {company} ({kode})", three_table(data, P, lang)[0])
    # halaman terakhir: gambar halaman disclaimer OMED (tanpa kop/footer tambahan)
    s4 = d.add_section(WD_SECTION.NEW_PAGE)
    s4.top_margin = s4.bottom_margin = s4.left_margin = s4.right_margin = Mm(0)
    s4.header.is_linked_to_previous = s4.footer.is_linked_to_previous = False
    d.add_paragraph().add_run().add_picture(str(A / "disclaimer.jpg"), width=Mm(190.5), height=Mm(275.1))
    d.core_properties.author = "PT Victoria Sekuritas Indonesia"
    d.core_properties.title = f"{kode} {P.cum_label}"
    d.save(str(out))
    return out


# ------------------------------------------------------------------ titik masuk
def build(st, data, P, table, lang: str, fmt: str = "pdf") -> tuple[Path, str]:
    if fmt in ("pdf", "pptx") and (cfg.SETTINGS.get("report") or {}).get("layout", "v1") == "v2" or fmt == "pptx":
        from bot3_narrator import report_v2           # redesign C1-C24: isi Indonesia + judul Inggris
        return report_v2.build(st, data, P, table, fmt)
    from bot3_narrator import duet
    from core import market, stockdata
    lang = "en" if str(lang).lower().startswith("en") else "id"
    kode = data["ticker"]
    try:
        info = stockdata.info(data, stockdata.load(st), market.load_cache(st))
    except Exception as e:
        log.info("%s: stock info tidak lengkap: %s", kode, e)
        info = {}
    logo = None
    if info.get("logo_id"):
        try:
            logo = cfg.WORK_DIR / f"logo_{kode}.png"
            st.download(info["logo_id"], logo)
        except Exception as e:
            log.info("%s: logo tidak terunduh: %s", kode, e)
            logo = None
    flags = set(duet.flags_for(st, kode, P))
    need_duet = cfg.SETTINGS.get("commands", {}).get("require_duet", True)
    nar = narrative(st, data, P, table, lang, allow_fallback=not need_duet)
    if nar is None:                               # versi analis belum ada: masukkan ke antrean, laporan belum dikirim
        try:
            from bot3_narrator import narrative as nar_mod
            from core import docs
            data.setdefault("docs", {"facts": docs.load_facts(st, kode, P)})
            title, paras, _ = nar_mod.build(table, data)
            duet.queue(st, data, P, table, paras, title)
        except Exception as e:
            log.warning("%s %s: paket antrean gagal dibuat: %s", kode, P.label, e)
        raise ValueError(f"laporan lengkap {kode} {P.label} masih disusun. Silakan minta lagi nanti "
                         "(format Excel bisa diminta sekarang lewat /excel).")
    base = f"{kode} {P.cum_label} " + ("Laporan Lengkap" if lang == "id" else "Full Report")
    out = cfg.WORK_DIR / (base + (".docx" if fmt == "docx" else ".pdf"))
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "docx":
        build_docx(data, P, table, info, nar, lang, out, logo, flags)
    else:
        fit = render_pdf(build_html(data, P, table, info, nar, lang, logo, flags), out)
        if fit.get("overflow"):
            log.warning("%s %s: narasi terlalu panjang untuk halaman 1", kode, P.label)
    return out, nar[3]
