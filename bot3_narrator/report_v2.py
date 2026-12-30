"""Laporan lengkap versi 2 (redesign C1-C24): PDF, PPTX (halaman PDF yang sama) dan nama file berjudul.

Halaman 1   : kop, Stock Information + Shareholders (kiri), judul Inggris 5-7 kata, narasi analis (Bahasa Indonesia).
Halaman 2   : Company Profile & Corporate Update: entitas anak atau komposisi pendapatan (kiri); profil, prospek,
              kejadian material dari Claude Duet (kanan).
Halaman 3+  : Tinjauan Makro Ekonomi, Tinjauan Industri, Analisis Keuangan: dua grafik per halaman (figur.py).
Berikutnya  : Performance Summary: laba rugi terkurasi + rincian otomatis pos yang bergerak tajam, rasio utama (bps).
              Performance Summary (lanjutan): neraca ringkas dengan rincian otomatis (YtD & QoQ).
Berikutnya  : Financial Statements: Balance Sheet, Income Statement, Cash Flow Statement dengan akun berbahasa Inggris
              (label resmi Excel IDX), gaya sama dengan ringkasan; pos yang direklasifikasi diberi tanda †.
Terakhir    : disclaimer OMED, utuh.

Aturan tampilan: Selawik; angka beban dalam kurung berwarna hitam, angka negatif sungguhan merah; pertumbuhan hijau
bila naik dan merah bila turun; perubahan rasio dalam bps. Pemeriksa rekonsiliasi tersembunyi (C22) dan pemeriksa
tata letak (C21) mencatat temuan ke Pelacak Masalah, tidak pernah ke berkas nasabah.
"""
import html
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core import config as cfg
from bot3_narrator import report_full as R

log = logging.getLogger(__name__)
A = R.A
ML, PW, PH = 9.0, 190.5, 275.2
CW = PW - 2 * ML
UP, DOWN, NEG = "#00A04A", "#E00000", "#E00000"
QMON = {0: "Mar", 1: "Jun", 2: "Sep", 3: "Dec"}


def S(key, default):
    return (cfg.SETTINGS.get("report") or {}).get(key, default)


# ------------------------------------------------------------------ format
def num(v, dec=1):
    return R.num(v, "id", dec)


def pct(v, dec=1, sign=False):
    return R.pctf(v, "id", dec, sign)


def grow(a, b):
    if a in (None, 0) or b is None:
        return None
    if (a > 0) != (b > 0):
        return "nm"
    g = (b / a - 1) * (1 if a > 0 else -1)
    return "nm" if abs(g) > 3 else g


def gcell(g, bps=False):
    if g is None:
        return "<td></td>"
    if g == "nm":
        return "<td>n.m.</td>"
    if bps:
        g = round(g)
        t = ("+" if g > 0 else "") + num(g, 0).replace("(", "-").replace(")", "") + " bps"
    else:
        t = pct(g, 1, True)
        if t.lstrip("+-") == pct(0, 1):                 # +0,0% / -0,0% = tidak berubah
            g, t = 0, pct(0, 1)
    c = UP if g > 0 else DOWN if g < 0 else "#000"
    return f'<td style="color:{c}">{t}</td>'


def vcell(x, div, cost=False, dec=1):
    """Sel angka: beban dalam kurung (hitam), negatif sungguhan merah dalam kurung."""
    if x is None:
        return "<td>-</td>"
    if cost:
        return f"<td>({num(abs(x) / div, dec).strip('()')})</td>"
    s = num(x / div, dec)
    return f'<td class="neg">{s}</td>' if x < 0 else f"<td>{s}</td>"


# ------------------------------------------------------------------ data laporan keuangan lengkap (Excel IDX)
SKIP_IS = re.compile(r"(comprehensive income|per share|other comprehensive|reclassified to profit|"
                     r"will not be reclassified|will be reclassified)", re.I)
COSTLIKE = re.compile(r"(expense|\bcosts?\b|cost of|payments?\b|paid\b|purchas|acquisition of|repayments?|"
                      r"impairment|allowance|placements? of)", re.I)
CONTRA = re.compile(r"^(allowance|accumulated|treasury)", re.I)
PARTY = re.compile(r"\s+(third|related) part(y|ies)$", re.I)
PARTY_ID = re.compile(r"\s+pihak (ketiga|berelasi)$", re.I)


def _cap(s):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:1].upper() + s[1:]


def _merge_parties(rows):
    """Pos pihak ketiga + pihak berelasi digabung (mis. Trade payables)."""
    out, idx = [], {}
    for r in rows:
        en = PARTY.sub("", r["en"])
        idn = PARTY_ID.sub("", r["id"])
        k = (en.lower(), idn.lower())
        if k in idx and (PARTY.search(r["en"]) or PARTY_ID.search(r["id"])):
            o = out[idx[k]]
            for side in ("cur", "prior"):
                if r[side] is not None:
                    o[side] = (o[side] or 0) + r[side]
            continue
        idx[k] = len(out)
        out.append({**r, "en": en, "id": idn})
    return out


def _xlsx_rows(path):
    import openpyxl
    from bot2_extractor import idx_excel as X
    meta = X.read_meta(path)
    f = float(meta.get("factor") or 1)
    wb = openpyxl.load_workbook(path, data_only=True)

    def sc(rows):
        return _merge_parties([{**r, "cur": None if r["cur"] is None else r["cur"] * f,
                                "prior": None if r["prior"] is None else r["prior"] * f} for r in rows])
    return {"bs": sc(X._pick(wb, "Statement of financial position")),
            "is": sc(X._pick(wb, "Statement of profit or loss")),
            "cf": sc(X._pick(wb, "Statement of cash flows"))}


def load_fs(st, data, P) -> dict:
    """Baris lengkap laporan periode P + neraca kuartal sebelumnya (untuk QoQ dan cek reklasifikasi)."""
    from bot2_extractor.extractor import _period_folders
    _, folders = _period_folders(st, data["ticker"])
    fmap = {p.key: fid for p, fid in folders}

    def get(per):
        fid = fmap.get(per.key)
        if not fid:
            return None
        x = next((f for f in st.list(fid) if not f.get("is_folder") and f["name"].lower().endswith(".xlsx")
                  and not f["name"].startswith("_lama_")), None)
        if not x:
            return None
        local = cfg.WORK_DIR / f"fs_{data['ticker']}_{per.key}.xlsx"
        st.download(x["id"], local)
        return _xlsx_rows(local)
    cur = get(P)
    if not cur:
        return {}
    prev = get(P.prev()) if P.idx != 0 else None
    out = dict(cur)
    out["prev_bs"] = {(r["en"].lower(), r["id"].lower()): (r["cur"], r["prior"]) for r in (prev or {}).get("bs", [])}
    out["has_prev"] = bool(prev)
    return out


# ------------------------------------------------------------------ NIM versi emiten
NIM_RE = re.compile(r"(?:\bNIM\b|net interest margin|marjin bunga bersih)[^%\d]{0,60}?(\d{1,2}(?:[.,]\d{1,2})?)\s*%", re.I)


def _nim_from_text(text):
    m = NIM_RE.search(text or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ".")) / 100
    return v if 0.005 <= v <= 0.15 else None


def apply_company_nim(st, data, P, table) -> bool:
    """NIM yang ditampilkan diambil dari emiten bila tersedia: presentasi (sudah di store) atau fakta terverifikasi dari
    dokumen emiten (siaran pers, paparan publik, laporan tahunan) untuk periode yang sama. Estimasi bot hanya dipakai
    bila emiten tidak menyebutkan NIM periode berjalan. Kolom yang tidak disebut emiten dikosongkan."""
    m = table.get("m") or {}
    if "r_nim" not in m or (m["r_nim"] or {}).get("source") == "company":
        return False
    want = {P.cum_label: 1, P.q_label: 4, P.same_last_year().cum_label: 0, P.same_last_year().q_label: 2,
            P.prev().q_label: 3}
    found = {}
    try:
        from core import docs
        facts = (docs.load_facts(st, data["ticker"], P) or []) + (docs.load_facts(st, data["ticker"],
                                                                              P.same_last_year()) or [])
    except Exception as e:
        log.info("%s: fakta NIM tidak terbaca: %s", data["ticker"], e)
        facts = []
    for f in facts:
        per = str(f.get("period") or "").upper().replace(" ", "")
        v = _nim_from_text(f.get("text") or f.get("teks"))
        if v is not None and per in want and want[per] not in found:
            found[want[per]] = v
    if 1 not in found and 4 not in found:
        return False
    vals = [found.get(i) for i in range(5)]
    m["r_nim_est"] = dict(m["r_nim"])
    m["r_nim"] = {**m["r_nim"], "vals": vals, "label": "NIM", "source": "company"}
    for r in table.get("rows") or []:
        if r.get("key") == "r_nim":
            r.update(label="NIM", vals=vals, source="company")
    return True


# ------------------------------------------------------------------ halaman 3: laba rugi terkurasi + rasio
DRILL = {"revenue": ("rev_seg", "always"), "cogs": ("cogs_comp", "flag"), "opex": ("opex_comp", "flag"),
         "non_operating": ("nonop_comp", "flag"), "core_income": ("core_inc_comp", "flag"),
         "core_cost": ("core_cost_comp", "flag"), "noncore_income": ("noncore_comp", "raw")}


def _flag(parent, child):
    share = abs(child[1] or 0) / abs(parent[1] or 1)
    moves = [grow(child[0], child[1]), grow(child[3], child[4]) if len(child) > 4 else None]
    return share >= S("drill_share", 0.05) and any(isinstance(g, float) and abs(g) >= S("drill_move", 0.20)
                                                   for g in moves)


def _raw_children(data, P, prefix):
    """Komponen apa adanya dari laporan (mis. pendapatan non-bunga bank: komisi, trading, dividen)."""
    from bot2_extractor.metrics import Calc
    c = Calc(data, P)
    names = data.get("names") or {}
    out = []
    for k in sorted(c.keys_with(prefix)):
        v = c.flow(k)
        if all(x in (None, 0) for x in v[:2] + v[4:]):
            continue
        out.append((_cap(names.get(k.split("::", 1)[1], k.split("::", 1)[1])), v))
    return out


def _children(table, data, P, key, parent_vals, issues):
    pre, mode = DRILL.get(key, (None, None))
    if not pre:
        return []
    if mode == "raw":
        kids = _raw_children(data, P, pre)
    else:
        kids = [(r["label"], r["vals"]) for r in table["rows"] if str(r.get("key", "")).startswith(pre + "::grp_")]
    if len(kids) < 2:
        return []
    flags = [_flag(parent_vals, v) for _, v in kids]
    if mode == "flag" and not any(flags):
        return []
    kids = sorted(zip(kids, flags), key=lambda x: -abs(x[0][1][1] or 0))
    keep, rest = kids[:S("max_children", 5)], kids[S("max_children", 5):]
    out = [(lbl, v, fl) for (lbl, v), fl in keep]
    # C22: rincian wajib menjumlah ke induknya; sisa masuk "Lainnya"
    rem = []
    for i, t in enumerate(parent_vals):
        if t is None or any(v[i] is None for _, v, _ in out):
            rem.append(None)
        else:
            rem.append(t - sum(v[i] for _, v, _ in out))
    if any(r is not None and t and abs(r) > abs(t) * 0.005 for r, t in zip(rem, parent_vals)):
        j = next((i for i, (lbl, _, _) in enumerate(out) if lbl.lower().startswith("lainnya")), None)
        if j is None:
            out.append(("Lainnya", rem, False))
        else:
            lbl, v, fl = out[j]
            out[j] = (lbl, [None if a is None or b is None else a + b for a, b in zip(v, rem)], fl)
        big = rem[1] is not None and parent_vals[1] and abs(rem[1]) > 0.25 * abs(parent_vals[1])
        if big and not rest:
            issues.append(f"Rincian {key} tidak lengkap: {pct(abs(rem[1] / parent_vals[1]))} tidak terjelaskan")
    return out


def perf_is(table, data, P, issues):
    from core.fmt import unit_info
    cur = data.get("currency", "IDR")
    div = unit_info(cur)[0]
    fam = R._family(table, data)
    m = table["m"]
    q_ok = bool(table.get("q_available"))
    py, prev = P.same_last_year(), P.prev()
    heads = [py.cum_label, P.cum_label, "YoY"] + ([py.q_label, prev.q_label, P.q_label, "QoQ"] if q_ok else [])
    unit = R.T["id"]["unit"].get(cur, cur)
    rows, notes = [f'<tr class="h"><th>Laba Rugi ({unit})</th>' + "".join(f"<th>{h}</th>" for h in heads) + "</tr>"], []

    def line(lbl, v, cls, cost):
        gv = [None if x is None else abs(x) for x in v] if cost else v
        cells = vcell(v[0], div, cost) + vcell(v[1], div, cost) + gcell(grow(gv[0], gv[1]))
        if q_ok:
            cells += vcell(v[2], div, cost) + vcell(v[3], div, cost) + vcell(v[4], div, cost) + gcell(grow(gv[3], gv[4]))
        return f'<tr class="{cls}"><td>{html.escape(lbl)}</td>{cells}</tr>'
    for k, lid, _len, style in R.IS_KEYS[fam]:
        e = m.get(k)
        if not isinstance(e, dict) or (e.get("vals") or [None, None])[1] is None:
            continue
        v = e["vals"]
        cost = k in R.COST
        rows.append(line(lid, v, "b" if style == "b" else "", cost))
        for lbl, cv, fl in _children(table, data, P, k, v, issues):
            ccost = cost or lbl.lower().startswith(("beban", "biaya", "expense", "cost"))
            rows.append(line(lbl + (" ▲" if fl else ""), cv, "sub" + (" flag" if fl else ""), ccost))
            if fl:
                g = grow(abs(cv[0] or 0) if ccost else cv[0], abs(cv[1] or 0) if ccost else cv[1])
                if isinstance(g, float):
                    notes.append(f"{lbl} {'naik' if g > 0 else 'turun'} {pct(abs(g))} YoY")
    return "".join(rows), notes, heads


def perf_ratios(table, data, P, heads):
    fam = R._family(table, data)
    m = table["m"]
    q_ok = bool(table.get("q_available"))
    out = ['<tr class="h"><th>Rasio Utama</th>' + "".join(f"<th>{h}</th>" for h in heads) + "</tr>"]
    for k, lid, _len, f_ in R.RATIO_KEYS[fam]:
        e = m.get(k)
        if not isinstance(e, dict) or not e.get("vals") or e["vals"][1] is None:
            continue
        x = e["vals"]
        if k == "r_nim":
            lid = "NIM" if e.get("source") == "company" else "NIM (estimasi)"

        def f(y):
            if y is None:
                return "-"
            return num(y, 2) + "x" if f_ == "x" else pct(y, 2 if f_ == "pct2" else 1)
        dif = (lambda a, b: None if a is None or b is None else (b - a) * 1e4) if f_ != "x" else (lambda a, b: None)
        cells = f"<td>{f(x[0])}</td><td>{f(x[1])}</td>{gcell(dif(x[0], x[1]), True)}"
        if q_ok:
            cells += f"<td>{f(x[2])}</td><td>{f(x[3])}</td><td>{f(x[4])}</td>{gcell(dif(x[3], x[4]), True)}"
        out.append(f"<tr><td>{html.escape(lid)}</td>{cells}</tr>")
    return "".join(out) if len(out) > 1 else ""


# ------------------------------------------------------------------ halaman 4: neraca ringkas dengan rincian otomatis
def _is_total(r):
    return r["id"].lower().startswith("jumlah") or r["en"].lower().startswith("total")


def _bs_cols(r, fs, P):
    """(Dec, akhir periode, akhir kuartal lalu, direklasifikasi?)"""
    cur, dec = r["cur"], r["prior"]
    if not fs.get("has_prev"):
        return dec, cur, dec, False
    pv = fs["prev_bs"].get((r["en"].lower(), r["id"].lower()))
    if pv is None:
        return dec, cur, None, False
    q, dec_prev = pv
    reclass = (P.prev().year == P.year and dec is not None and dec_prev is not None
               and abs(dec_prev - dec) > 0.01 * max(abs(dec), 1))
    return dec, cur, (None if reclass else q), reclass


def bs_summary(fs, data, P, issues):
    from core.fmt import unit_info
    cur_ = data.get("currency", "IDR")
    div = unit_info(cur_)[0]
    q_ok = fs.get("has_prev")
    pm = f"{QMON[P.prev().idx]}-{P.prev().yy}"
    now = f"{QMON[P.idx]}-{P.yy}"
    unit = R.T["id"]["unit"].get(cur_, cur_)
    head = (f'<tr class="h"><th>Neraca ({unit})</th><th>Dec-{int(P.yy) - 1:02d}</th><th>{now}</th><th>YtD</th>' +
            (f'<th class="gap"></th><th>{pm}</th><th>{now}</th><th>QoQ</th>' if q_ok else "") + "</tr>")
    out, notes, buf = [head], [], []
    rows = [r for r in fs.get("bs", []) if (r["cur"] or 0) or (r["prior"] or 0)]

    def line(lbl, d0, c, q, cls, contra=False):
        cells = vcell(d0, div, contra) + vcell(c, div, contra) + gcell(grow(d0, c))
        if q_ok:
            cells += '<td class="gap"></td>' + vcell(q, div, contra) + vcell(c, div, contra) + gcell(grow(q, c))
        return f'<tr class="{cls}"><td>{html.escape(lbl)}</td>{cells}</tr>'
    for r in rows:
        if not _is_total(r):
            buf.append(r)
            continue
        d0, c, q, _ = _bs_cols(r, fs, P)
        tot_lbl = _cap(re.sub(r"^jumlah\s+", "", r["id"], flags=re.I))
        picks, flagged = [], set()
        for x in buf:
            xd, xc, xq, _ = _bs_cols(x, fs, P)
            if CONTRA.search(x["en"]):                     # cadangan kerugian / akumulasi / saham treasuri: pengurang
                xd, xc, xq = [None if v is None else -abs(v) for v in (xd, xc, xq)]
            share = abs(xc or 0) / abs(c or 1)
            moves = [grow(xd, xc), grow(xq, xc)]
            fl = share >= S("drill_share", 0.05) and any(isinstance(g, float) and abs(g) >= S("drill_move", 0.20)
                                                         for g in moves)
            if share >= S("key_share", 0.15) or fl:
                picks.append((x, xd, xc, xq, share))
                if fl:
                    flagged.add(id(x))
        picks = sorted(picks, key=lambda p: -p[4])[:S("max_children", 5)]
        grp_flag = bool(flagged & {id(p[0]) for p in picks})
        out.append(line(tot_lbl + (" ▲" if grp_flag else ""), d0, c, q, "b" + (" flag" if grp_flag else "")))
        if picks and len(buf) > 1:
            sd = [0.0, 0.0, 0.0]
            for x, xd, xc, xq, _ in picks:
                fl = id(x) in flagged
                out.append(line(_cap(x["id"]) + (" ▲" if fl else ""), xd, xc, xq, "sub" + (" flag" if fl else ""),
                                bool(CONTRA.search(x["en"]))))
                sd = [sd[0] + (xd or 0), sd[1] + (xc or 0), sd[2] + (xq or 0)]
                if fl:
                    g = grow(xd, xc)
                    if isinstance(g, float):
                        notes.append(f"{_cap(x['id'])} {'naik' if g > 0 else 'turun'} {pct(abs(g))} YtD")
            rest = [None if a is None else a - b for a, b in zip((d0, c, q), sd)]
            if any(v and abs(v) > 0.005 * abs(c or 1) for v in rest if v is not None):
                out.append(line(f"{tot_lbl} lainnya", *rest, "sub"))
        # C22: komponen kelompok harus menjumlah ke totalnya (toleransi 1%)
        s = sum(-abs(x["cur"] or 0) if CONTRA.search(x["en"]) else (x["cur"] or 0) for x in buf)
        if buf and c and abs(s - c) > 0.01 * abs(c) and len(buf) > 1:
            issues.append(f"Neraca: komponen '{tot_lbl}' berjumlah {num(s / div)} vs total {num(c / div)}")
        buf = []
    return "".join(out), notes


# ------------------------------------------------------------------ halaman 5+: laporan keuangan lengkap
def fs_rows(fs, kind, P, reclass, div):
    """Daftar baris HTML (satu baris = satu <tr>) untuk dipecah antarhalaman."""
    src = [r for r in fs.get(kind, []) if (r["cur"] or 0) or (r["prior"] or 0)]
    if kind == "is":
        src = [r for r in src if not SKIP_IS.search(r["en"])]
    q_ok = kind == "bs" and fs.get("has_prev")
    ncol = 8 if q_ok else (4 if kind != "bs" else 4)
    out, buf = [], []

    def line(r, cls):
        en = _cap(r["en"].replace("Total net cash flows received from (used in) ", "Net cash flows from "))
        if kind == "bs":
            d0, c, q, rc = _bs_cols(r, fs, P)
            if rc:
                reclass.append(en)
                en += " †"
            contra = bool(CONTRA.search(r["en"]))
            cells = vcell(d0, div, contra) + vcell(c, div, contra) + gcell(grow(d0, c))
            if q_ok:
                cells += '<td class="gap"></td>' + vcell(q, div, contra) + vcell(c, div, contra) + gcell(grow(q, c))
            return f'<tr class="{cls}"><td>{html.escape(en)}</td>{cells}</tr>'
        cost = bool(COSTLIKE.search(r["en"])) and not _is_total(r)
        a, b = r["prior"], r["cur"]
        ga, gb = (abs(a) if a is not None else None, abs(b) if b is not None else None) if cost else (a, b)
        return (f'<tr class="{cls}"><td>{html.escape(en)}</td>{vcell(a, div, cost)}{vcell(b, div, cost)}'
                f'{gcell(grow(ga, gb))}</tr>')

    def heading(r):
        en = r["en"].lower()
        for k, h in (("operating", "Operating Activities"), ("investing", "Investing Activities"),
                     ("financing", "Financing Activities")):
            if k in en:
                return h
        return _cap(re.sub(r"^total\s+", "", r["en"], flags=re.I))
    bold_is = re.compile(r"^(gross profit|profit \(loss\)|total|net interest|operating profit|income \(loss\))", re.I)
    for r in src:
        tot = _is_total(r) or r["en"].lower().startswith("cash and cash equivalents cash flows, end")
        if kind == "is":
            out.append(line(r, "b" if (tot or bold_is.search(r["en"])) else ""))
            continue
        if not tot:
            buf.append(r)
            continue
        if buf:
            out.append(f'<tr class="grp"><td colspan="{ncol}">{html.escape(heading(r))}</td></tr>')
            out += [line(x, "sub") for x in buf]
            buf = []
        out.append(line(r, "b"))
    out += [line(x, "sub") for x in buf]
    return out


def fs_heads(kind, P, q_ok, unit="Rp Billion"):
    py = P.same_last_year()
    if kind == "bs":
        now = f"{QMON[P.idx]}-{P.yy}"
        return (f'<tr class="h"><th>Balance Sheet ({unit})</th><th>Dec-{int(P.yy) - 1:02d}</th><th>{now}</th>'
                f'<th>YtD</th>' + (f'<th class="gap"></th><th>{QMON[P.prev().idx]}-{P.prev().yy}</th><th>{now}</th>'
                                   f'<th>QoQ</th>' if q_ok else "") + "</tr>")
    t = "Income Statement" if kind == "is" else "Cash Flow Statement"
    return f'<tr class="h"><th>{t} ({unit})</th><th>{py.cum_label}</th><th>{P.cum_label}</th><th>YoY</th></tr>'


# ------------------------------------------------------------------ narasi
def _nar(res: dict) -> dict:
    from bot3_narrator import duet
    part = res.get("id") or {}
    return {"title": duet.headline(res) or (part.get("judul") or ""),
            "secs": [(p.get("judul", ""), R._md(p.get("isi", ""))) for p in part.get("poin") or []],
            "notes": list(part.get("catatan_kaki") or []), "res": res}


def get_narrative(st, data, P, table, issues):
    """Narasi Duet (versi 2 atau 1). Ditolak -> dikembalikan ke Duet dengan evaluasi (C23)."""
    from bot3_narrator import duet
    kode = data["ticker"]
    pkg = None
    try:
        f = st.find(st.folder(f"{duet.DIR}/antrean"), f"{duet.key(kode, P)}.json")
        if f:
            local = cfg.WORK_DIR / f"pkg_{duet.key(kode, P)}.json"
            st.download(f["id"], local)
            pkg = json.loads(local.read_text(encoding="utf-8"))
    except Exception as e:
        log.info("%s: paket Duet tidak terbaca: %s", kode, e)
    res, why = duet.read_result(st, kode, P, pkg)
    if res:
        return _nar(res)
    if why and why not in ("belum ada narasi Duet", "folder hasil belum ada"):
        issues.append(f"Narasi Duet ditolak: {why}"[:300])
        try:
            duet.send_back(st, kode, P, pkg, why)
        except Exception as e:
            log.warning("%s: narasi gagal dikembalikan ke Duet: %s", kode, e)
    return None


# ------------------------------------------------------------------ HTML
def css():
    F = A / "fonts"
    b = R.b64
    return f"""
@font-face{{font-family:SL;src:url({b(F / 'selawkl.ttf', 'font/ttf')});font-weight:300}}
@font-face{{font-family:SL;src:url({b(F / 'selawk.ttf', 'font/ttf')});font-weight:700}}
@font-face{{font-family:SS;src:url({b(F / 'selawksl.ttf', 'font/ttf')});font-weight:300}}
@font-face{{font-family:SS;src:url({b(F / 'selawk.ttf', 'font/ttf')});font-weight:700}}
@font-face{{font-family:Mont;src:url({b(F / 'Montserrat.ttf', 'font/ttf')});font-weight:100 900}}
@font-face{{font-family:Dia;src:url({b(F / 'DejaVuSans.ttf', 'font/ttf')})}}
@page{{size:{PW}mm {PH}mm;margin:0}}*{{box-sizing:border-box}}
body{{margin:0;font-family:SL,sans-serif;font-weight:300;color:#000;font-size:8pt}}
b{{font-weight:700}}
.page{{width:{PW}mm;height:{PH}mm;position:relative;overflow:hidden;page-break-after:always}}
.abs{{position:absolute}}
.hdr{{left:0;top:0;width:{PW}mm;height:37.8mm}}
.logo{{left:114.9mm;top:4.7mm;width:72.1mm;height:14.2mm}}
.er{{left:{ML}mm;top:25.8mm;color:#fff;font-family:Mont;font-weight:300;font-size:20pt;letter-spacing:3pt;line-height:10.3mm;white-space:nowrap}}
.dt{{right:{ML}mm;top:28.1mm;color:#fff;font-family:Mont;font-weight:300;font-size:10.5pt;letter-spacing:3pt;line-height:7.3mm;white-space:nowrap}}
.ftr{{left:0;top:268.9mm;width:{PW}mm;height:6.2mm}}
.url{{left:0;width:{PW}mm;top:269.3mm;color:#fff;font-size:7pt;letter-spacing:3pt;text-align:center;line-height:5.6mm}}
.pn{{right:{ML}mm;top:268.5mm;color:#fff;font-size:8pt;line-height:6.7mm}}
.tick{{left:{ML}mm;top:42mm;width:60mm;height:19.4mm;color:#C00000;font-weight:700;font-size:30pt;line-height:19.4mm;letter-spacing:2pt;text-align:center}}
.ilogo{{left:{ML}mm;top:42mm;width:60mm;height:19.4mm;object-fit:contain}}
.co{{left:78mm;top:42.1mm;width:{PW - ML - 78}mm;text-align:right;font-size:14pt;font-weight:700}}
.tg{{left:78mm;top:49.9mm;width:{PW - ML - 78}mm;text-align:right;font-size:9pt;font-style:italic}}
.ih{{left:76mm;top:61.8mm;width:{PW - ML - 76}mm;font-size:14pt;font-weight:700;color:#C00000;white-space:nowrap}}
.body{{left:76mm;top:69.8mm;width:{PW - ML - 76}mm;height:{262 - 69.8}mm;overflow:hidden;font-size:9pt}}
.sec h4{{font-size:1em;font-weight:700;margin:1.6mm 0 .4mm;padding-left:5mm;text-indent:-5mm}}
.dia{{color:#FF0000;display:inline-block;width:5mm;text-indent:0;font-size:7.5pt;font-family:Dia}}
.sec p{{margin:0 0 0 5mm;text-align:justify;hyphens:auto;line-height:1.32}}
.side{{left:{ML}mm;top:65.6mm;width:62mm}}
.side table{{width:100%;border-collapse:collapse;font-size:8pt;margin-bottom:4.5mm}}
.side th{{text-align:left;font-size:11pt;font-weight:700;padding:0 0 1.2mm;border-bottom:.75pt solid #000}}
.side td{{padding:1.3mm 0;border-bottom:.4pt solid #BFBFBF;vertical-align:top;line-height:1.25}}
.side td:last-child{{text-align:right;white-space:nowrap;padding-left:2mm}}
.sfn{{font-size:6.5pt;color:#404040;line-height:1.35;margin-top:-2.5mm}}
.ra{{left:{ML}mm;top:237.7mm;width:62mm;font-size:10pt;line-height:1.45}}.ra .t{{font-size:14pt;font-weight:700}}
.fnm{{margin:2mm 0 0 5mm;font-size:6.5pt;color:#404040;line-height:1.3}}
.bar{{left:{ML}mm;top:39.9mm;width:{CW}mm;font-size:12pt;line-height:7.9mm;white-space:nowrap;overflow:hidden}}
.bar .dia{{color:#C00000;width:auto;margin-right:2mm;font-size:11pt}}
.flow{{left:{ML}mm;top:50mm;width:{CW}mm;height:{262 - 50}mm;overflow:hidden}}
.flow h3{{font-size:11pt;font-weight:700;margin:3.5mm 0 1.8mm;padding-bottom:1.2mm;border-bottom:.75pt solid #000}}
.flow h3:first-child{{margin-top:0}}
.flow p{{font-size:9pt;margin:0 0 2mm;text-align:justify;hyphens:auto;line-height:1.32}}
.flow ul{{margin:0 0 1mm;padding-left:5mm}}.flow li{{font-size:9pt;margin:0 0 1.2mm;line-height:1.32;text-align:justify}}
.flow li::marker{{content:"❖  ";color:#FF0000;font-family:Dia;font-size:7pt}}
.flow .cont .sec h4,.flow.cont .sec h4{{font-size:9pt;font-weight:700;margin:1.6mm 0 .4mm;padding-left:5mm;text-indent:-5mm}}
.flow .cont .sec p,.flow.cont .sec p{{font-size:9pt;margin:0 0 0 5mm}}
.cols2{{display:grid;grid-template-columns:1fr 1fr;gap:7mm}}
.lbl{{font-weight:700;font-size:9pt;margin:0 0 1mm}}.lbl.pos{{color:{UP}}}.lbl.neg{{color:#C00000}}
table.t{{width:100%;border-collapse:collapse;font-family:SS,sans-serif;font-size:8pt;margin:0 0 1mm;font-variant-numeric:tabular-nums}}
table.t th,table.t td{{padding:.9mm 1.2mm;text-align:right;white-space:nowrap;letter-spacing:.1pt}}
table.t th:first-child,table.t td:first-child{{text-align:left;white-space:normal}}
table.t tr.h th{{font-weight:700;border-bottom:.75pt solid #000;padding-top:1.4mm}}
table.t td{{border-bottom:.3pt solid #D9D9D9}}
table.t tr.b td{{font-weight:700;border-top:.5pt solid #000}}
table.t tr.sub td:first-child{{padding-left:4.5mm}}
table.t tr.flag td:first-child{{color:#C00000}}
table.t td.neg{{color:{NEG}}}
table.t .gap{{width:4mm;padding:0;border:none}}
table.t tr.grp td{{font-weight:700;padding-top:1.6mm;border-bottom:.5pt solid #7F7F7F;text-align:left}}
.src{{text-align:right;font-size:8pt;font-style:italic;margin:0 0 1mm}}
.l2{{left:{ML}mm;top:50mm;width:62mm}}
.flow.r2{{left:76mm;width:{PW - ML - 76}mm;height:204mm}}
.fn2{{left:{ML}mm;top:256mm;width:{CW}mm;height:11mm;overflow:hidden;font-size:6.5pt;color:#404040;line-height:1.35;columns:2;column-gap:7mm}}
.blk{{height:108.6mm;overflow:hidden}}.flow.gfk{{height:217.5mm}}
.cap{{border-top:.75pt solid #000;border-bottom:.75pt solid #000;font-size:9pt;line-height:5.4mm;padding:0 1mm;margin-bottom:1.5mm;white-space:nowrap}}
.cap b{{display:inline-block;width:17mm}}
.flow .blk .src{{text-align:left;font-size:6.6pt;margin:.4mm 0 1.4mm;line-height:1.25}}
.flow .blk p{{font-size:1em;margin:0 0 1.1mm;line-height:1.28}}
.blk h4{{font-size:11.5pt;font-weight:700;color:#C00000;line-height:1.2;margin:0 0 1.2mm;white-space:nowrap;overflow:hidden}}
.crt h2{{font-size:19pt;font-weight:300;line-height:1.18;color:#C00000;margin:1mm 0 5mm}}
.ck{{display:grid;grid-template-columns:43mm 1fr;gap:6mm;border-top:.75pt solid #C00000;padding:4mm 0 4.6mm}}
.ck .n{{font-size:22pt;font-weight:700;color:#C00000;line-height:1.1}}.ck .n span{{display:block;font-size:8.5pt;font-weight:300;color:#000;line-height:1.3;margin-top:1.4mm}}
.ck h4{{font-size:12pt;font-weight:700;margin:0 0 1.4mm;line-height:1.2}}.flow.crt .ck p{{font-size:10pt;line-height:1.42;margin:0;text-align:left}}
.note{{font-size:6.5pt;color:#404040;line-height:1.35;margin:0 0 4mm}}
.fn{{font-size:6.5pt;color:#404040;line-height:1.35;margin-top:2mm}}
"""


def _imgs():
    return {"hdr": R.b64(A / "header.jpg", "image/jpeg"), "ftr": R.b64(A / "footer.jpg", "image/jpeg"),
            "logo": R.b64(A / "logo_vsi.png", "image/png")}


def _chrome(n, img):
    return (f'<img class="abs hdr" src="{img["hdr"]}"><img class="abs logo" src="{img["logo"]}">'
            f'<img class="abs ftr" src="{img["ftr"]}"><div class="abs url">http://www.victoria-sekuritas.co.id</div>'
            f'<div class="abs pn">{n}</div>')


def _bar(t):
    return f'<div class="abs bar"><span class="dia">❖</span>{html.escape(t)}</div>'


def _secs_html(secs):
    return "".join(
        (f'<div class="sec"><h4><span class="dia">❖</span>{html.escape(h)}</h4><p>{p}</p></div>' if h else
         f'<div class="sec"><p>{p}</p></div>') for h, p in secs)


def page_cont(nar, company, kode, img, n):
    """Lanjutan narasi bila poin tidak muat di halaman 1 (tanpa mengecilkan huruf di bawah batas)."""
    rest = nar["secs"][nar["split"]:]
    body = _secs_html(rest)
    if nar["notes"]:
        body += '<div class="fnm">' + "<br>".join(html.escape(x) for x in nar["notes"]) + "</div>"
    return (f'<div class="page">{_chrome(n, img)}{_bar(f"Highlight (lanjutan) – {company} ({kode})")}'
            f'<div class="abs flow cont">{body}</div></div>')


def page1(data, P, info, nar, img, logo_path):
    kode = data["ticker"]
    cur = data.get("currency", "IDR")
    t = R.T["id"]
    today = datetime.now(timezone(timedelta(hours=7))).date().isoformat()
    prof = info.get("profil") or {}
    company = data.get("name") or prof.get("nama") or kode
    tag = prof.get("bidang_usaha") or ""
    kv = lambda rows: "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in rows)
    side = ""
    srows = R.stock_rows(info, "id", cur)
    if srows:
        side += f'<table><tr><th colspan="2">Stock Information</th></tr>{kv(srows)}</table>'
    pemegang, maks = list(info.get("holders") or []), int(S("max_holders", 10))
    if len(pemegang) > maks + 1:                       # daftar panjang diringkas supaya kolom kiri muat
        pemegang = pemegang[:maks] + [[f"{len(pemegang) - maks} pemegang saham lainnya", sum(p for _, p in
                                                                                            pemegang[maks:])]]
    hold = [(html.escape(n if n[0].isdigit() else R.nice_name(n)), num(p, 2) + "%") for n, p in pemegang]
    if hold and info.get("public") is not None:
        hold.append((t["public"], num(info["public"], 2) + "%"))
    if hold:
        side += f'<table><tr><th colspan="2">Shareholders Composition¹⁾</th></tr>{kv(hold)}</table>'
    sfn = []
    if hold and info.get("own_date"):
        sfn.append("¹⁾ " + t["fn_hold"].format(d=R.fdate(info["own_date"], "id")))
    if info.get("free_float") is not None and info.get("ff_date"):
        sfn.append("²⁾ " + t["fn_ff"].format(d=R.fdate(info["ff_date"], "id")))
    if info.get("per") or info.get("pbv"):
        sfn.append(t["fn_val"].format(d=R.fdate(P.end_date.isoformat(), "id")))
    if sfn:
        side += '<div class="sfn">' + "<br>".join(sfn) + "</div>"
    ch = R.price_chart(info.get("chart") or {}, "id")              # tampil hanya bila data IHSG & harga lengkap
    if ch:
        side += f'<div style="margin-top:3mm">{ch}</div>'
    tick = (f'<img class="abs ilogo" src="{R.b64(logo_path, "image/png")}">' if logo_path else
            f'<div class="abs tick">{kode}</div>')
    split = nar.get("split")
    body = _secs_html(nar["secs"][:split] if split else nar["secs"])
    if nar["notes"] and not split:
        body += '<div class="fnm">' + "<br>".join(html.escape(n) for n in nar["notes"]) + "</div>"
    return ('<div class="page">' + _chrome(1, img) +
            f'<div class="abs er">Equity Research</div><div class="abs dt">{R.fdate(today, "id")}</div>{tick}'
            f'<div class="abs co">{html.escape(company)}</div><div class="abs tg">{html.escape(tag)}</div>'
            f'<div class="abs ih" id="ih">{html.escape(nar["title"])}</div><div class="abs body" id="body">{body}</div>'
            f'<div class="abs side" id="side">{side}</div>'
            '<div class="abs ra" id="ra"><div class="t">Research Analyst</div><b>Research Division</b><br>'
            'research@victoria-sekuritas.co.id<br>+62-21 3000 8898</div></div>'), company


def _kiri2(data, P, table):
    """Kolom kiri halaman 2: entitas anak (config/entitas_anak.yaml) atau komposisi pendapatan dari laporan."""
    import yaml
    f = cfg.CONFIG_DIR / "entitas_anak.yaml"
    e = ((yaml.safe_load(f.read_text(encoding="utf-8")) or {}) if f.exists() else {}).get(data["ticker"])
    if e:
        judul, kol = "Entitas Anak", "Kepemilikan"
        rows = [(html.escape(a), num(b, 2) + "%") for a, b in e["daftar"].items()]
        per = f"per {R.fdate(str(e['per']), 'id')}. Sumber: Laporan Keuangan Perusahaan."
        fn = f"{html.escape(e['catatan'])} {per}" if e.get("catatan") else per[:1].upper() + per[1:]
    else:
        judul, kol = "Komposisi Pendapatan", P.cum_label
        rev = ((table["m"].get("revenue") or {}).get("vals") or [None, None])[1]
        seg = [(r["label"], r["vals"][1]) for r in table["rows"] if str(r.get("key", "")).startswith("rev_seg::grp_")]
        seg = sorted([x for x in seg if x[1]], key=lambda x: -x[1])
        if len(seg) < 2 or not rev or abs(sum(v for _, v in seg) / rev - 1) > 0.02:
            return ""
        rows = [(html.escape(a), num(v / rev * 100, 1) + "%") for a, v in seg[:8]]
        fn = f"Porsi terhadap pendapatan {P.cum_label}. Sumber: Laporan Keuangan Perusahaan."
    return (f'<table><tr><th>{judul}</th><th style="text-align:right">{kol}</th></tr>'
            + "".join(f"<tr><td>{x}</td><td>{y}</td></tr>" for x, y in rows) + f'</table><div class="sfn">{fn}</div>')


def page2(nar, company, kode, img, n, kiri=""):
    res = nar.get("res") or {}
    if not res.get("profil") and not res.get("prospek") and not res.get("kejadian"):
        return ""
    ul = lambda xs: "<ul>" + "".join(f"<li>{R._md(x)}</li>" for x in xs) + "</ul>"
    k = res.get("kejadian") or {}
    body = ""
    if nar.get("split"):                                  # poin narasi yang tidak muat di halaman 1
        body += f'<h3>Highlight (lanjutan)</h3><div class="cont">{_secs_html(nar["secs"][nar["split"]:])}'
        if nar["notes"]:
            body += '<div class="fnm">' + "<br>".join(html.escape(x) for x in nar["notes"]) + "</div>"
        body += "</div>"
    if res.get("profil"):
        body += "<h3>Company Profile</h3>" + "".join(f"<p>{R._md(x)}</p>" for x in str(res["profil"]).split("\n") if
                                                     x.strip())
    if res.get("prospek"):
        body += f"<h3>Manajemen &amp; Prospek</h3>{ul(res['prospek'])}"
    if k.get("positif"):
        body += f"<h3>Kejadian Material – Positif</h3>{ul(k['positif'])}"
    if k.get("perhatian") or k.get("permasalahan"):
        body += f"<h3>Kejadian Material – Negatif</h3>{ul((k.get('perhatian') or []) + (k.get('permasalahan') or []))}"
    fn = list(res.get("catatan_kaki_hal2") or [])
    fn = '<div class="abs fn2">' + "".join(f"<div>{html.escape(x)}</div>" for x in fn) + "</div>" if fn else ""
    kelas = "abs flow r2" if kiri else "abs flow"
    return (f'<div class="page">{_chrome(n, img)}{_bar(f"Company Profile & Corporate Update – {company} ({kode})")}'
            + (f'<div class="abs side l2">{kiri}</div>' if kiri else "") + f'<div class="{kelas}">{body}</div>{fn}</div>')


def pages_grafik(figs, img, n) -> list[str]:
    """Dua grafik per halaman; bagian berikutnya menyambung di halaman yang sama bila jumlahnya ganjil."""
    from bot3_narrator import gambar
    from bot3_narrator.figur import BAGIAN
    out = []
    for i in range(0, len(figs), 2):
        dua = figs[i:i + 2]
        nama = list(dict.fromkeys(BAGIAN[x["bagian"]] for x in dua))
        judul = "Tinjauan Makro Ekonomi dan Industri" if nama == [BAGIAN["makro"], BAGIAN["industri"]] else \
            " dan ".join(nama)
        isi = "".join(
            f'<div class="blk"><div class="cap"><b>Figure {x["no"]}.</b>{html.escape(x["judul"])}</div><h4>{html.escape(x.get("kepala") or "")}</h4>{gambar.kotak(x["no"] - 1)}'
            f'<div class="src">{html.escape(x["sumber"])}</div>' + "".join(f"<p>{R._md(t)}</p>" for t in x["teks"])
            + "</div>" for x in dua)
        out.append(f'<div class="page">{_chrome(n + len(out), img)}{_bar(judul)}<div class="abs flow gfk" '
                   f'style="font-size:9pt">{isi}</div></div>')
    return out


def page_cerita(nar, company, kode, img, n) -> str:
    """Satu halaman alur cerita dari Duet: empat blok, masing-masing dengan satu angka kunci."""
    from bot3_narrator import duet
    res = nar.get("res") or {}
    blok = duet.blok_cerita(res)
    if not blok:
        return ""
    c = res["cerita"]
    isi = "".join(f'<div class="ck"><div class="n">{html.escape(b["angka"])}<span>{html.escape(b["keterangan"])}</span></div>'
                  f'<div class="i"><h4>{html.escape(b["judul"])}</h4><p>{R._md(b["isi"])}</p></div></div>' for b in blok)
    src = f'<div class="src">Sumber: {html.escape(str(c.get("sumber")))}, VSI Research.</div>' if c.get("sumber") else ""
    return (f'<div class="page">{_chrome(n, img)}{_bar(f"Cerita di Balik Angka – {company} ({kode})")}'
            f'<div class="abs flow crt"><h2>{html.escape(str(c.get("judul") or ""))}</h2>{isi}{src}</div></div>')


def build_html(st, data, P, table, info, nar, logo_path, fs, cap, issues):
    from bot3_narrator import gambar
    figs = nar.get("grafik") or []
    img = _imgs()
    kode = data["ticker"]
    p1, company = page1(data, P, info, nar, img, logo_path)
    pages = [p1]
    p2 = page2(nar, company, kode, img, 2, _kiri2(data, P, table) if S("grafik", False) else "")
    if p2:
        pages.append(p2)
    elif nar.get("split"):
        pages.append(page_cont(nar, company, kode, img, 2))
    crt = page_cerita(nar, company, kode, img, len(pages) + 1) if figs else ""
    pages += [crt] if crt else []
    pages += pages_grafik(figs, img, len(pages) + 1)
    src = f'<div class="src">Sumber: Laporan Keuangan Perusahaan ({kode}), VSI Research</div>'
    src_en = f'<div class="src">Source: Company Financial Statements ({kode}), VSI Research</div>'
    is_html, is_notes, heads = perf_is(table, data, P, issues)
    rt = perf_ratios(table, data, P, heads)
    note = ["Kuartalan dihitung dari selisih laporan kumulatif; angka tahun lalu disajikan kembali sesuai laporan "
            "terbaru. Angka dalam kurung adalah beban; angka merah adalah nilai negatif."]
    if is_notes:
        note.append("▲ = dirinci otomatis karena bergerak tajam (≥20% dan ≥5% dari pos induknya): " + "; ".join(is_notes) + ".")
    fam = R._family(table, data)
    if fam == "bank" and (table["m"].get("r_nim") or {}).get("source") == "company":
        note.append("NIM sesuai yang dilaporkan perseroan; kolom yang tidak disebutkan perseroan dikosongkan.")
    elif fam == "bank":
        note.append("NIM (estimasi) = pendapatan bunga bersih disetahunkan dibagi rata-rata aset produktif (kredit, "
                    "penempatan dan giro pada bank lain, surat berharga, reverse repo, tagihan); dapat berbeda dengan NIM "
                    "yang dilaporkan perseroan.")
    n = len(pages) + 1
    pages.append(f'<div class="page">{_chrome(n, img)}{_bar(f"Performance Summary – {company} ({kode})")}'
                 f'<div class="abs flow"><table class="t">{is_html}</table>{src}'
                 f'<div class="note">{html.escape(" ".join(note))}</div>'
                 + (f'<table class="t">{rt}</table>{src}' if rt else "") + "</div></div>")
    if fs.get("bs"):
        bs_html, bs_notes = bs_summary(fs, data, P, issues)
        n += 1
        nb = ("▲ = dirinci otomatis karena bergerak tajam: " + "; ".join(bs_notes) + ".") if bs_notes else ""
        pages.append(f'<div class="page">{_chrome(n, img)}{_bar(f"Performance Summary (lanjutan) – {company} ({kode})")}'
                     f'<div class="abs flow"><table class="t">{bs_html}</table>{src}'
                     + (f'<div class="note">{html.escape(nb)}</div>' if nb else "") + "</div></div>")
        from core.fmt import unit_info
        div = unit_info(data.get("currency", "IDR"))[0]
        unit = R.T["en"]["unit"].get(data.get("currency", "IDR"), data.get("currency", "IDR"))
        reclass = []
        blocks = [("bs", fs_rows(fs, "bs", P, reclass, div)), ("is", fs_rows(fs, "is", P, reclass, div)),
                  ("cf", fs_rows(fs, "cf", P, reclass, div))]
        fs_pages, curp, used = [], "", 0
        for kind, rows in blocks:
            head = fs_heads(kind, P, kind == "bs" and fs.get("has_prev"), unit)
            i = 0
            while i < len(rows):
                room = cap - used - 3
                if room < 8:
                    fs_pages.append(curp)
                    curp, used = "", 0
                    continue
                chunk = rows[i:i + room]
                h = head if not i else head.replace(f"({unit})", f"({unit}, cont.)")
                curp += (f'<table class="t" style="margin-top:{"0" if not used else "4mm"}">{h}{"".join(chunk)}</table>'
                         f"{src_en}")
                used += len(chunk) + 3
                i += len(chunk)
        if reclass:
            curp += ('<div class="note">† Disajikan berbeda di laporan kuartal sebelumnya (reklasifikasi oleh perseroan), '
                     'sehingga kolom kuartal lalu dan QoQ tidak dibandingkan: ' + html.escape(", ".join(reclass)) + ".</div>")
        fs_pages.append(curp)
        for c in fs_pages:
            n += 1
            pages.append(f'<div class="page">{_chrome(n, img)}{_bar(f"Financial Statements – {company} ({kode})")}'
                         f'<div class="abs flow">{c}</div></div>')
    return (f'<!doctype html><html lang="id"><head><meta charset="utf-8"><title>{kode} {P.cum_label}</title>'
            f"<style>{css()}{gambar.css() if figs else ''}</style></head><body>{''.join(pages)}"
            f"{gambar.skrip(figs) if figs else ''}</body></html>")


# ------------------------------------------------------------------ render + QA tata letak (C21)
FIT_QA = """() => {
  const mm = 96 / 25.4, res = [];
  const b = document.getElementById('body'), ih = document.getElementById('ih');
  let fs = 9.0;
  while (b && b.scrollHeight > b.clientHeight + 1 && fs - 0.1 >= %(min_fs)s - 1e-6) { fs -= 0.1; b.style.fontSize = fs + 'pt'; }
  let fit = -1;                                    // jumlah poin narasi yang muat utuh di halaman 1
  if (b && b.scrollHeight > b.clientHeight + 1) {
    const lim = b.getBoundingClientRect().bottom - 2; fit = 0;
    b.querySelectorAll('.sec').forEach(s => { if (s.getBoundingClientRect().bottom <= lim) fit++; });
  }
  const kecil = (e, isi, awal, batas) => {         // teks panjang dikecilkan sedikit supaya muat di kotaknya
    let z = awal;
    while (e.scrollHeight > e.clientHeight + 1 && z - 0.1 >= batas - 1e-6) { z -= 0.1; isi.forEach(p => p.style.fontSize = z + 'pt'); }
  };
  document.querySelectorAll('.blk').forEach(e => kecil(e, e.querySelectorAll('p'), 9.2, 8.2));
  document.querySelectorAll('.flow.r2').forEach(e => kecil(e, e.querySelectorAll('p,li'), 9, 8.0));
  let ts = 14;
  while (ih && ih.scrollWidth > ih.clientWidth + 1 && ts > 11) { ts -= 0.5; ih.style.fontSize = ts + 'pt'; }
  document.querySelectorAll('.page').forEach((pg, i) => {
    pg.querySelectorAll('.flow,.body,.blk').forEach(f => {
      if (f.scrollHeight > f.clientHeight + 1) res.push({hal: i + 1, jenis: 'melebihi', mm: Math.round((f.scrollHeight - f.clientHeight) / mm)});
    });
    const s = pg.querySelector('#side'), r = pg.querySelector('#ra');
    if (s && r && s.getBoundingClientRect().bottom > r.getBoundingClientRect().top - 2) res.push({hal: i + 1, jenis: 'kolom kiri menabrak Research Analyst'});
    if (ih && pg.contains(ih) && ih.scrollWidth > ih.clientWidth + 1) res.push({hal: i + 1, jenis: 'judul terlalu panjang'});
    pg.querySelectorAll('td,th').forEach(e => {
      if (getComputedStyle(e).whiteSpace === 'nowrap' && e.scrollWidth > e.clientWidth + 1) res.push({hal: i + 1, jenis: 'sel terpotong', teks: e.textContent.slice(0, 30)});
    });
    pg.querySelectorAll('.bar,.cap,.blk h4').forEach(e => { if (e.scrollWidth > e.clientWidth + 1) res.push({hal: i + 1, jenis: 'judul halaman/grafik terpotong', teks: e.textContent.slice(0, 40)}); });
  });
  return {fs, ts, fit, issues: res};
}"""


def render(html_text: str, out: Path) -> dict:
    from playwright.sync_api import sync_playwright
    from pypdf import PdfReader, PdfWriter
    tmp = out.with_suffix(".html")
    tmp.write_text(html_text, encoding="utf-8")
    body_pdf = out.with_name(out.stem + "_isi.pdf")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(tmp.resolve().as_uri())
        pg.wait_for_timeout(300)
        isu = []
        if 'id="grafik"' in html_text:                    # grafik digambar mesin.js sebelum tata letak diperiksa
            pg.wait_for_function("window.GRAFIK !== undefined", timeout=60000)
            isu = pg.evaluate("window.GRAFIK")
        qa = pg.evaluate(FIT_QA % {"min_fs": S("min_body_pt", 8.2)})
        pg.pdf(path=str(body_pdf), width=f"{PW}mm", height=f"{PH}mm", print_background=True, prefer_css_page_size=True)
        b.close()
    qa["issues"] = qa.get("issues", []) + [{"hal": "grafik", "jenis": "gambar", "teks": x} for x in isu]
    w = PdfWriter()
    for page in PdfReader(str(body_pdf)).pages:
        w.add_page(page)
    w.add_page(PdfReader(str(A / "disclaimer.pdf")).pages[0])              # halaman terakhir: utuh dari OMED
    w.add_metadata({"/Title": out.stem, "/Author": "PT Victoria Sekuritas Indonesia", "/Creator": "VSI Research",
                    "/Producer": "VSI Research"})
    with open(out, "wb") as fh:
        w.write(fh)
    tmp.unlink(missing_ok=True)
    body_pdf.unlink(missing_ok=True)
    return qa


def layout(st, data, P, table, info, nar, logo, fs, cap, pdf):
    """C21: render, lalu sesuaikan sendiri: narasi yang tidak muat pindah ke halaman lanjutan; baris laporan keuangan
    per halaman diturunkan bila melebihi area. Mengembalikan (hasil QA terakhir, temuan rincian)."""
    for _ in range(6):
        page_issues = []
        qa = render(build_html(st, data, P, table, info, nar, logo, fs, cap, page_issues), pdf)
        if qa.get("fit", -1) >= 0 and (nar.get("split") or len(nar["secs"])) > 1:
            k = qa["fit"] if not nar.get("split") else min(nar["split"] - 1, qa["fit"])
            nar["split"] = max(1, k)
            continue
        over = [x for x in qa.get("issues", []) if x.get("jenis") == "melebihi" and x["hal"] > 1]
        if not over:
            break
        cap -= 4
    return qa, page_issues


def to_pptx(pdf: Path, out: Path) -> Path:
    """/pptx: setiap halaman PDF menjadi satu slide (isi identik dengan PDF)."""
    import pypdfium2 as pdfium
    from pptx import Presentation
    from pptx.util import Mm
    prs = Presentation()
    prs.slide_width, prs.slide_height = Mm(PW), Mm(PH)
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        img = doc[i].render(scale=200 / 72).to_pil()
        png = out.with_name(f"{out.stem}_{i + 1}.png")
        img.save(png)
        s = prs.slides.add_slide(prs.slide_layouts[6])
        s.shapes.add_picture(str(png), 0, 0, width=prs.slide_width, height=prs.slide_height)
        png.unlink(missing_ok=True)
    prs.core_properties.title = out.stem
    prs.core_properties.author = "PT Victoria Sekuritas Indonesia"
    prs.save(str(out))
    return out


# ------------------------------------------------------------------ C22: rekonsiliasi tersembunyi spreadsheet vs laporan
def reconcile(data, P, fs, issues):
    """Angka bot (spreadsheet/ringkasan) dibandingkan dengan total di laporan keuangan resmi (toleransi 0,5%)."""
    e = ((data.get("periods") or {}).get(P.key) or {}).get("cur") or {}

    def find(kind, *names):
        for r in fs.get(kind, []):
            if r["en"].lower().strip() in names:
                return r["cur"]
        return None
    pairs = [("bs_total_assets", find("bs", "total assets")), ("bs_total_liab", find("bs", "total liabilities")),
             ("bs_equity", find("bs", "total equity"))]
    for k, ref in pairs:
        v = e.get(k)
        if v is not None and ref and abs(v - ref) > 0.005 * abs(ref):
            issues.append(f"Rekonsiliasi {k}: bot {num(v / 1e9)} vs laporan {num(ref / 1e9)} (Rp miliar)")


def _log_issues(st, kode, P, issues):
    if not issues:
        return
    log.warning("%s %s: %d temuan QA/rekonsiliasi: %s", kode, P.label, len(issues), "; ".join(issues)[:500])
    try:
        from core import pelacak
        d = pelacak.load(st, kode)
        for x in issues[:10]:
            pelacak.add(d, kode, P.label, x[:300], "Laporan lengkap v2", "Bot", "QA",
                        "Periksa pemetaan/tata letak", "Laporan tetap dibuat; temuan tidak tampil di berkas")
        pelacak.save(st, d)
    except Exception as e:
        log.info("Pelacak tidak diperbarui: %s", e)


def _logo_hitam(path) -> bool:
    """Logo yang latar transparannya tersimpan sebagai hitam (keempat sudut hitam pekat)."""
    from PIL import Image
    im = Image.open(path).convert("RGBA")
    w, h = im.size
    return all(a > 200 and max(r, g, b) < 16 for r, g, b, a in
               (im.getpixel(p) for p in ((1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2))))


def file_base(kode, P, title):
    t = re.sub(r"[^\w .-]", "", title or "", flags=re.UNICODE)
    t = re.sub(r"\s+", " ", t).strip()[:80] or "Laporan Lengkap"
    return f"{kode}_{P.cum_label}_{t}"


def grafik(st, data, P, nar) -> list[dict]:
    """Grafik laporan; teksnya dari Claude Duet bila ada dan lolos pemeriksaan, selain itu dari angka grafik."""
    if not S("grafik", False):
        return []
    from bot3_narrator import duet, figur
    figs = figur.susun(st, data, P)
    tulis = (nar.get("res") or {}).get("grafik") or {}
    for x in figs:
        t = duet.isi_grafik(tulis.get(x["id"]))
        if t["paragraf"]:
            x["teks"] = t["paragraf"]
            x["kepala"] = t["judul"] or x["kepala"]
            if t["sumber"]:
                x["sumber"] = x["sumber"].replace(", VSI Research.", f"; {t['sumber']}, VSI Research.", 1)
    return figs


# ------------------------------------------------------------------ titik masuk
def build(st, data, P, table, fmt: str = "pdf", narasi: dict | None = None) -> tuple[Path, str]:
    """narasi = hasil Duet yang sudah diperiksa (pratinjau): antrean Duet dan Pelacak Masalah tidak disentuh."""
    from bot3_narrator import duet
    from core import market, stockdata
    kode = data["ticker"]
    issues = []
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
            if _logo_hitam(logo):
                issues.append("Logo berlatar hitam: halaman 1 memakai kode saham sampai berkas logonya diganti")
                logo = None
        except Exception as e:
            log.info("%s: logo tidak terunduh: %s", kode, e)
            logo = None
    try:
        apply_company_nim(st, data, P, table)
    except Exception as e:
        log.info("%s: NIM emiten tidak dipakai: %s", kode, e)
    nar = _nar(narasi) if narasi else get_narrative(st, data, P, table, issues)
    if nar is None:
        try:
            from bot3_narrator import narrative as nar_mod
            from core import docs
            data.setdefault("docs", {"facts": docs.load_facts(st, kode, P)})
            title, paras, _ = nar_mod.build(table, data)
            duet.queue(st, data, P, table, paras, title)
        except Exception as e:
            log.warning("%s %s: paket antrean gagal dibuat: %s", kode, P.label, e)
        _log_issues(st, kode, P, issues)
        raise ValueError(f"laporan lengkap {kode} {P.label} masih disusun. Silakan minta lagi nanti "
                         "(format Excel bisa diminta sekarang lewat /excel).")
    nar["grafik"] = grafik(st, data, P, nar)
    try:
        fs = load_fs(st, data, P)
    except Exception as e:
        log.warning("%s %s: laporan keuangan lengkap tidak terbaca: %s", kode, P.label, e)
        fs = {}
    if fs:
        reconcile(data, P, fs, issues)
    base = file_base(kode, P, nar["title"])
    pdf = cfg.WORK_DIR / f"{base}.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    cap = int(S("fs_rows_per_page", 40))
    qa, page_issues = layout(st, data, P, table, info, nar, logo, fs, cap, pdf)
    issues += page_issues
    issues += [f"Tata letak hal. {x['hal']}: {x['jenis']}" + (f" ({x.get('teks') or x.get('mm', '')})" if
               x.get("teks") or x.get("mm") else "") for x in qa.get("issues", [])]
    if narasi:
        log.warning("%s %s: pratinjau, temuan: %s", kode, P.label, "; ".join(issues) or "tidak ada")
    else:
        _log_issues(st, kode, P, issues)
    if qa.get("issues") and S("qa", "warn") == "block":
        raise ValueError(f"laporan lengkap {kode} {P.label} sedang dirapikan tim. Silakan minta lagi nanti.")
    if fmt == "pptx":
        return to_pptx(pdf, pdf.with_suffix(".pptx")), "duet"
    return pdf, "duet"
