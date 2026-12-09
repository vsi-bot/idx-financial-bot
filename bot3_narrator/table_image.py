"""Gambar tabel (PNG) untuk Discord: format ringkas 6 kolom dengan panah berwarna dan sorotan hijau.

Kolom: [Kum. tahun lalu, Kum. kini, YoY | Kuartal sebelumnya, Kuartal kini, QoQ].
Kolom kuartal disembunyikan otomatis bila datanya belum ada.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from core import config as _cfg  # noqa: E402

_T = _cfg.SETTINGS.get("theme", {})
RED = "#" + _T.get("header", "C00000")
DARK = "#" + _T.get("header_growth", "8B0000")
PINK = "#" + _T.get("growth_fill", "FDECEC")
SECTION = "#" + _T.get("section_text", "C00000")
GREEN_BG = "#" + _T.get("highlight", "E2F0D9")
GOOD, BAD, NEUTRAL = "#2E7D32", "#C00000", "#7F7F7F"
BOOST = float(_cfg.SETTINGS.get("table", {}).get("font_boost_pt", 4))   # huruf & angka diperbesar (pt)
K = (8.1 + BOOST) / 8.1
FOOT = (7.5 + BOOST) * float(_cfg.SETTINGS.get("table", {}).get("footnote_scale", 1.0))  # ikut ukuran huruf tabel  # catatan kaki                                                 # skala tata letak mengikuti ukuran huruf
SOURCE = "Source: Company (IDX), processed by Victoria Sekuritas Indonesia | Green rows = main drivers / significant changes"


def _num(v, dec):
    if v is None:
        return "-"
    s = f"{abs(v):,.{dec}f}"
    return f"({s})" if v < 0 else s


def _val(v, fmt, scale, dec):
    if fmt == "x":
        return "-" if v is None else f"{v:,.2f}x"
    if fmt == "pct":
        return "-" if v is None else f"{v * 100:.1f}%"
    return _num(None if v is None else round(v / scale, dec), dec)


def _growth(g, fmt, pol, a=None, b=None):
    """Teks & warna kolom pertumbuhan: ▲/▼ + persen (atau bps), hijau = baik, merah = buruk, abu = netral."""
    if fmt == "x":
        return "", NEUTRAL
    if g is None:
        return ("n.m." if a is not None and b is not None and fmt != "pct" else "-"), NEUTRAL
    if g == "nm":
        return "n.m.", NEUTRAL
    if g == "new":
        return "new", NEUTRAL
    if fmt == "pct":
        if g == 0:
            return "■ 0 bps", NEUTRAL
        arrow = "▲" if g > 0 else "▼"
        col = NEUTRAL if pol == 0 else (GOOD if (g > 0) == (pol > 0) else BAD)
        return f"{arrow} {abs(g):,} bps", col
    if abs(g) < 0.0005:
        return "■ 0.0%", NEUTRAL
    arrow = "▲" if g > 0 else "▼"
    col = NEUTRAL if pol == 0 else (GOOD if (g > 0) == (pol > 0) else BAD)
    return f"{arrow} {abs(g) * 100:.1f}%", col


def short_name(company: str) -> str:
    import re
    s = re.sub(r"^\s*PT\.?\s+", "", company or "")
    s = re.sub(r"\s*\((Persero|Perseroan)\)\s*", " ", s, flags=re.I)
    s = re.sub(r"\s+Tbk\.?\s*$", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def render(table: dict, company: str, ticker: str, currency: str, out: Path, **_) -> Path:
    view = table["view"]
    company = short_name(company)
    rows, cols, scale, dec = view["rows"], view["cols"], view["scale"], view["decimals"]
    q = view["q_available"]
    heads = [f"{company} - {ticker}.IJ", cols[0], cols[1], "YoY"] + ([cols[2], cols[3], "QoQ"] if q else [])
    # Lebar kolom mengikuti panjang teks (bukan ikut diperbesar), supaya saat gambar dikecilkan ke lebar layar
    # (Discord/HP) huruf tetap besar & terbaca tanpa zoom.
    WF = float(_cfg.SETTINGS.get("table", {}).get("width_factor", 1.3))   # ruang lega: gambar lebih lebar
    cw = 0.56 * (8.1 + BOOST) / 72 * WF                             # perkiraan lebar 1 huruf (inci)
    LAB = int(_cfg.SETTINGS.get("table", {}).get("label_chars", 37))
    nums = [_val(x, r["fmt"], scale, dec) for r in rows if r["kind"] != "sec" for x in r["vals"]]
    ncol = max(7, max((len(t) for t in nums), default=7)) + 1.6
    gcol = 11.2
    lcol = min(LAB, max(len(r["label_en"]) + (3 if r["kind"] == "comp" else 1) for r in rows if r["kind"] != "sec")) + 1
    widths = [w * cw for w in [lcol, ncol, ncol, gcol] + ([ncol, ncol, gcol] if q else [])]
    gcols = {3, 6} if q else {3}
    row_h, head_h = 0.235 * K, 0.38 * K
    W = sum(widths)
    import textwrap
    # catatan kaki ditandai bintang: baris yang dirujuk diberi *, ** dst. dan catatan di bawah memakai tanda sama
    marks, raw = {}, [SOURCE]
    for key, n in (("pbv", view.get("pbv_note")), (view.get("note_key"), view.get("note"))):
        if n:
            star = "*" * (len(raw))
            if key:
                marks[key] = star
            raw.append(f"{star} {n}")
    W0 = sum(widths)
    per_line = max(40, int(W0 * 72 / (FOOT * 0.52)))         # perkiraan jumlah huruf per baris
    foot = []
    for i, n in enumerate(raw):
        for ln in textwrap.wrap(n, per_line):
            foot.append((ln, i == 0))
    line_h = FOOT / 72 * 1.45
    H = head_h + row_h * (len(rows) + 0.4) + line_h * (len(foot) + 0.6)
    fig = plt.figure(figsize=(W, H), dpi=200)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    xs = [sum(widths[:i]) for i in range(len(widths))]
    for j, h in enumerate(heads):
        ax.add_patch(Rectangle((xs[j], 0), widths[j], head_h, color=DARK if j in gcols else RED, lw=0))
        lim = int(lcol * WF * 0.86)                                 # judul tebal & lebih besar: ticker selalu terlihat
        tail = f" - {ticker}.IJ"
        title = h if j or len(h) <= lim else company[:max(4, lim - len(tail) - 1)].rstrip() + "…" + tail
        ax.text(xs[j] + (0.08 * K if j == 0 else widths[j] / 2), head_h / 2, title, va="center",
                ha="left" if j == 0 else "center", fontsize=8.6 + BOOST, fontweight="bold", color="white")
    y = head_h
    for r in rows:
        if r["kind"] == "sec":
            ax.text(0.06 * K, y + row_h * 0.6, r["label_en"], fontsize=8.1 + BOOST, fontweight="bold", color=SECTION, va="center")
            y += row_h
            continue
        for j in gcols:
            ax.add_patch(Rectangle((xs[j], y), widths[j], row_h, color=PINK, lw=0))
        if r.get("hl"):
            ax.add_patch(Rectangle((0, y), W, row_h, color=GREEN_BG, lw=0))
        comp, bold = r["kind"] == "comp", r["kind"] == "total"
        col = "#595959" if comp else "black"
        fs = (7.5 if comp else 8.1) + BOOST
        fw = "bold" if bold else "normal"
        lab = r["label_en"].replace("(attributable to parent)", "(to parent)").replace("Pre-Provision Operating Profit (PPOP)", "Pre-Provision Op. Profit (PPOP)")
        star = marks.get(r.get("key"), "")
        lim = int(lcol * WF - (4 if comp else 2)) - len(star)
        lab = (lab if len(lab) <= lim else lab[:lim - 1].rstrip() + "…") + star
        ax.text((0.34 if comp else 0.14) * K, y + row_h / 2, lab, fontsize=fs, color=col, va="center", fontweight=fw)
        v = r["vals"]
        cells = [(1, _val(v[0], r["fmt"], scale, dec)), (2, _val(v[1], r["fmt"], scale, dec))]
        g = [_growth(r["growth"][0], r["fmt"], r["pol"], v[0], v[1])]
        if q:
            cells += [(4, _val(v[2], r["fmt"], scale, dec)), (5, _val(v[3], r["fmt"], scale, dec))]
            g.append(_growth(r["growth"][1], r["fmt"], r["pol"], v[2], v[3]))
        if r["fmt"] == "x" and r.get("na"):          # PBV tak bisa dihitung (mis. kurs tidak dicantumkan)
            cells = [(j, "n.a." if j in (2, 5) else t) for j, t in cells]
        for j, txt in cells:
            ax.text(xs[j] + widths[j] - 0.08 * K, y + row_h / 2, txt, fontsize=fs, color=col, va="center", ha="right",
                    fontweight=fw)
        for j, (txt, gc) in zip(sorted(gcols), g):
            ax.text(xs[j] + widths[j] - 0.1 * K, y + row_h / 2, txt, fontsize=fs, color=gc, va="center", ha="right",
                    fontweight="bold")
        ax.plot([0, W], [y + row_h, y + row_h], color="#E7E6E6", lw=0.5)
        if bold:
            ax.plot([0, W], [y, y], color="#7F7F7F", lw=0.8)
        y += row_h
    for x in xs[1:]:
        ax.plot([x, x], [head_h, y], color="#E7E6E6", lw=0.5)
    if q:
        ax.plot([xs[4]] * 2, [0, y], color="#7F7F7F", lw=1.0)
    ax.plot([0, W, W, 0, 0], [0, 0, y, y, 0], color="#BFBFBF", lw=0.8)
    for i, (ln, bold) in enumerate(foot):
        ax.text(0.06, y + line_h * (i + 0.8), ln, fontsize=FOOT, fontweight="bold" if bold else "normal",
                color="black" if bold else "#595959", fontstyle="normal" if bold else "italic", va="center")
    fig.savefig(out, dpi=200, facecolor="white")
    plt.close(fig)
    return out
