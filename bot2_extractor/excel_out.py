"""Menulis workbook Excel per emiten: satu sheet per periode (terbaru di depan) + sheet Data."""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core import config as _cfg

_T = _cfg.SETTINGS.get("theme", {})
NAVY = _T.get("header", "C00000")           # warna header (merah Victoria Sekuritas)
GOLD = _T.get("header_growth", "8B0000")    # header kolom YoY/QoQ
GROWTH_FILL = _T.get("growth_fill", "FDECEC")
SECTION = _T.get("section_text", "C00000")
F = "Arial"
thin = Side(style="thin", color="D9D9D9")


def _fmt_num(currency):
    return '#,##0;(#,##0);"-"' if currency == "IDR" else '#,##0.0;(#,##0.0);"-"'


HL_FILL = _T.get("highlight", "E2F0D9")


def write_view_sheet(wb: Workbook, table: dict, company: str, ticker: str, currency: str) -> None:
    """Sheet periode format ringkas (sama dengan gambar Discord): kumulatif + YoY, kuartal + QoQ,
    neraca & arus kas ringkas, sorotan hijau untuk penggerak/perubahan signifikan."""
    view = table["view"]
    sheet_name = table["period"].label
    if sheet_name in wb.sheetnames:
        del wb[sheet_name]
    ws = wb.create_sheet(sheet_name, 0)
    status = table.get("status", "PASS")
    if status == "FAIL":
        ws.sheet_properties.tabColor = "C00000"
    elif status == "WARN":
        ws.sheet_properties.tabColor = "F4B183"
    cols = view["cols"]
    heads = [f"{company} - {ticker}.IJ" + ("  [PERLU DICEK]" if status == "FAIL" else ""), cols[0], cols[1], "YoY",
             cols[2], cols[3], "QoQ"]
    for j, h in enumerate(heads, start=1):
        c = ws.cell(row=1, column=j, value=h)
        c.font = Font(name=F, bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=GOLD if j in (4, 7) else NAVY)
        c.alignment = Alignment(horizontal="left" if j == 1 else "center", vertical="center")
    ws.row_dimensions[1].height = 22
    numfmt = _fmt_num(currency)
    scale, dec = view["scale"], view["decimals"]
    r = 2
    for row in view["rows"]:
        if row["kind"] == "sec":
            r += 1 if r > 2 else 0
            c = ws.cell(row=r, column=1, value=row["label_en"])
            c.font = Font(name=F, bold=True, size=10, color=SECTION)
            r += 1
            continue
        comp, bold = row["kind"] == "comp", row["kind"] == "total"
        font = dict(name=F, size=9 if comp else 10, bold=bold, color="595959" if comp else "000000")
        ws.cell(row=r, column=1, value=("     " if comp else "  ") + row["label_en"]).font = Font(**font)
        for v, col in zip(row["vals"], (2, 3, 5, 6)):
            cell = ws.cell(row=r, column=col)
            if v is not None:
                cell.value = round(v, 4) if row["fmt"] == "pct" else round(v / scale, dec)
            cell.number_format = "0.0%" if row["fmt"] == "pct" else numfmt
            cell.font = Font(**font)
            cell.alignment = Alignment(horizontal="right")
        for gcol, (a, b), g in zip((4, 7), (("B", "C"), ("E", "F")), row["growth"]):
            base, cur = f"{a}{r}", f"{b}{r}"
            if row["fmt"] == "pct":
                val = f'=IF(OR({base}="",{cur}=""),"",ROUND(({cur}-{base})*10000,0))'
                nf = '"▲ "#,##0" bps";"▼ "#,##0" bps";"■ 0 bps"'
            else:
                val = (f'=IF(OR({base}="",{cur}="",N({base})=0),"n.m.",IF(SIGN({base})<>SIGN({cur}),"n.m.",'
                       f'({cur}-{base})/ABS({base})))')
                nf = '"▲ "0.0%;"▼ "0.0%;"■ "0.0%'
            if g == "new":
                val = "new"
            elif g is None and row["fmt"] == "num":
                pair = row["vals"][0:2] if gcol == 4 else row["vals"][2:4]
                val = "n.m." if None not in pair else ""
            cell = ws.cell(row=r, column=gcol, value=val)
            cell.number_format = nf
            color = "7F7F7F"
            if isinstance(g, (int, float)) and g and row["pol"]:
                color = "2E7D32" if (g > 0) == (row["pol"] > 0) else "C00000"
            cell.font = Font(name=F, size=9 if comp else 10, bold=True, color=color)
            cell.alignment = Alignment(horizontal="right")
            cell.fill = PatternFill("solid", fgColor=GROWTH_FILL)
        if row.get("hl"):
            for col in range(1, 8):
                ws.cell(row=r, column=col).fill = PatternFill("solid", fgColor=HL_FILL)
        for col in range(1, 8):
            ws.cell(row=r, column=col).border = Border(bottom=thin)
        r += 1
    r += 1
    ws.cell(row=r, column=1, value="Source: Company (IDX), processed by Victoria Sekuritas Indonesia | "
                                   "Green rows = main drivers / significant changes").font = Font(name=F, size=9, bold=True)
    notes = [n for n in (view.get("pbv_note"), view.get("note")) if n]
    notes.append("Quarterly figures = current cumulative minus previous cumulative. n.m. = not meaningful. "
                 "Full ratios (DuPont, coverage, working capital) are in the 'Analisis' sheet.")
    for i, n in enumerate(notes, start=1):
        ws.cell(row=r + i, column=1, value=n).font = Font(name=F, size=8, italic=True, color="7F7F7F")
    ws.column_dimensions["A"].width = 50
    for col in range(2, 8):
        ws.column_dimensions[get_column_letter(col)].width = 13
    ws.freeze_panes = "B2"
    ws.sheet_view.showGridLines = False


def write_period_sheet(wb: Workbook, title: str, table: dict, company: str, ticker: str, currency: str,
                       scale: float) -> None:
    sheet_name = title or table["period"].label
    if sheet_name in wb.sheetnames:
        del wb[sheet_name]
    ws = wb.create_sheet(sheet_name, 0)
    cols = table["cols"]
    status = table.get("status", "PASS")
    if status == "FAIL":
        ws.sheet_properties.tabColor = "C00000"
    elif status == "WARN":
        ws.sheet_properties.tabColor = "F4B183"
    heads = [f"{company} - {ticker}.IJ" + ("  [PERLU DICEK]" if status == "FAIL" else ""), cols[0], cols[1], "YoY", cols[2], cols[3], cols[4], "QoQ", "YoY"]
    growth_cols = {4, 8, 9}
    for j, h in enumerate(heads, start=1):
        c = ws.cell(row=1, column=j, value=h)
        c.font = Font(name=F, bold=True, color="FFFFFF", size=10)
        c.fill = PatternFill("solid", fgColor=GOLD if j in growth_cols else NAVY)
        c.alignment = Alignment(horizontal="left" if j == 1 else "center", vertical="center")
    ws.row_dimensions[1].height = 22

    numfmt = _fmt_num(currency)
    row_of = {}
    r = 2
    for row in table["rows"]:
        kind = row["kind"]
        if kind in ("section", "subsection"):
            r += 1 if kind == "section" and r > 2 else 0
            c = ws.cell(row=r, column=1, value=row.get("label_en", row["label"]))
            c.font = Font(name=F, bold=True, size=10, italic=kind == "subsection", color=SECTION)
            if kind == "section" and row["label"].startswith("Balance Sheet"):
                # neraca = posisi akhir periode: judul kolom pakai bulan, bukan label periode laba rugi
                from bot2_extractor.view import _mlabel
                P = table["period"]
                py, pv = _mlabel(P.same_last_year()), _mlabel(P.prev())
                for j, h in enumerate([py, _mlabel(P), "YoY", py, pv, _mlabel(P), "QoQ", "YoY"], start=2):
                    hc = ws.cell(row=r, column=j, value=h)
                    hc.font = Font(name=F, bold=True, size=9, color="FFFFFF")
                    hc.fill = PatternFill("solid", fgColor=GOLD if j in growth_cols else NAVY)
                    hc.alignment = Alignment(horizontal="center")
            r += 1
            continue
        label = ("     " if kind == "comp" else "  ") + row.get("label_en", row["label"])
        c = ws.cell(row=r, column=1, value=label)
        c.font = Font(name=F, size=9 if kind == "comp" else 10, color="595959" if kind == "comp" else "000000")
        if row.get("key"):
            row_of[row["key"]] = r
        vcols = [2, 3, 5, 6, 7]
        for v, col in zip(row["vals"], vcols):
            cell = ws.cell(row=r, column=col)
            if row["fmt"] in ("x", "days"):
                if v is not None:
                    cell.value = round(v, 2) if row["fmt"] == "x" else round(v)
                cell.number_format = '0.00"x"' if row["fmt"] == "x" else '0'
            elif row["fmt"] == "pct":
                ro = row.get("ratio_of")
                if ro and ro[0] in row_of and ro[1] in row_of:
                    L = get_column_letter(col)
                    n, d = f"{L}{row_of[ro[0]]}", f"{L}{row_of[ro[1]]}"
                    cell.value = f'=IF(OR({n}="",{d}="",N({d})=0),"",{n}/{d})'
                elif v is not None:
                    cell.value = v
                cell.number_format = "0.00%"
            elif v is not None:
                cell.value = round(v / scale, table.get("decimals", 0))   # angka sesuai tampilan
                cell.number_format = numfmt
            cell.font = Font(name=F, size=9 if kind == "comp" else 10, color="595959" if kind == "comp" else "000000")
            cell.alignment = Alignment(horizontal="right")
        if row["fmt"] == "num":
            for gcol, (a, b) in zip((4, 8, 9), (("B", "C"), ("F", "G"), ("E", "G"))):
                base, cur = f"{a}{r}", f"{b}{r}"
                g = ws.cell(row=r, column=gcol,
                            value=f'=IF(OR({base}="",{cur}="",N({base})<=0,N({cur})<0),"n.m.",{cur}/{base}-1)')
                g.number_format = "0.00%"
                g.alignment = Alignment(horizontal="right")
                g.font = Font(name=F, size=9 if kind == "comp" else 10)
        for i in row.get("round_note") or []:
            from openpyxl.comments import Comment
            ws.cell(row=r, column=(4, 8, 9)[i]).comment = Comment(
                "Dihitung dari angka yang dibulatkan; beda >3% dari perhitungan presisi penuh.", "bot")
        for gcol in growth_cols:
            ws.cell(row=r, column=gcol).fill = PatternFill("solid", fgColor=GROWTH_FILL)
        for col in range(1, 10):
            ws.cell(row=r, column=col).border = Border(bottom=thin)
        r += 1

    r += 1
    ws.cell(row=r, column=1, value="Source: Company (IDX XBRL & financial statements), processed").font = \
        Font(name=F, size=9, bold=True)
    notes = ["Quarterly figures = current cumulative minus previous cumulative. n.m. = not meaningful "
             "(zero/negative base, swing to loss, or non-comparable basis)."] + list(table.get("footnotes") or [])
    for i, n in enumerate(notes, start=1):
        ws.cell(row=r + i, column=1, value=n).font = Font(name=F, size=8, italic=True, color="7F7F7F")
    ws.column_dimensions["A"].width = 48
    for col in range(2, 10):
        ws.column_dimensions[get_column_letter(col)].width = 12
    ws.freeze_panes = "B2"
    ws.sheet_view.showGridLines = False


def write_data_sheet(wb: Workbook, store: dict, scale: float) -> None:
    if "Data" in wb.sheetnames:
        del wb["Data"]
    ws = wb.create_sheet("Data")
    ws.append(["Period", "Item", "Name", "Current period", "Comparative", "Unit"])
    for c in ws[1]:
        c.font = Font(name=F, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
    unit = "IDR Bn" if store["currency"] == "IDR" else f"{store['currency']} Mn"
    names = store.get("names", {})
    for pk in sorted(store["periods"], reverse=True):
        e = store["periods"][pk]
        for k in sorted(set(e["cur"]) | set(e["prior"])):
            nm = names.get(k.split("::", 1)[1], k) if "::" in k else k
            cur, pr = e["cur"].get(k), e["prior"].get(k)
            ws.append([pk, k, nm, None if cur is None else cur / scale, None if pr is None else pr / scale, unit])
    for col, w in zip("ABCDEF", (10, 34, 48, 20, 20, 9)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = Font(name=F, size=9)
        row[3].number_format = row[4].number_format = "#,##0.0"


def write_validation_sheet(wb: Workbook, tables: list[dict]) -> None:
    ws = wb.create_sheet("Validasi")
    ws.append(["Periode", "Status", "Pemeriksaan", "Keterangan"])
    for c in ws[1]:
        c.font = Font(name=F, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
    color = {"PASS": "E2EFDA", "WARN": "FFF2CC", "FAIL": "F8CBAD"}
    for t in sorted(tables, key=lambda t: t["period"], reverse=True):
        for ch in t.get("checks", []) or [{"name": "-", "status": "PASS", "detail": ""}]:
            ws.append([t["period"].label, ch["status"], ch["name"], ch["detail"]])
            ws.cell(row=ws.max_row, column=2).fill = PatternFill("solid", fgColor=color[ch["status"]])
        for a in t.get("anomalies", []):
            ws.append([t["period"].label, "ANOMALI", a, ""])
    for col, w in zip("ABCD", (10, 10, 55, 55)):
        ws.column_dimensions[col].width = w


def _polos(c):
    """Gaya grafik laporan: tanpa garis kisi, tanpa isian, tanpa garis tepi."""
    from openpyxl.chart.shapes import GraphicalProperties
    from openpyxl.drawing.line import LineProperties

    def kosong():
        g = GraphicalProperties(noFill=True)
        g.line = LineProperties()
        g.line.noFill = True
        return g
    c.graphical_properties = kosong()
    c.plot_area.graphicalProperties = kosong()
    for ax in (c.x_axis, c.y_axis):
        ax.majorGridlines = None
        ax.delete = False
    c.y_axis.graphicalProperties = kosong()
    c.x_axis.tickLblPos = "low"


def write_chart_sheet(wb: Workbook, figs: list[dict]) -> None:
    """Satu sheet berisi semua grafik laporan (grafik Excel asli) beserta datanya di sebelah kanan."""
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.chart.label import DataLabelList
    from openpyxl.chart.shapes import GraphicalProperties
    ws = wb.create_sheet("Grafik")
    ws.sheet_view.showGridLines = False
    KOL, TINGGI, r = 12, 20, 1                                 # data mulai kolom L; tiap grafik 20 baris
    for fig in figs:
        ws.cell(row=r, column=1, value=f"Figure {fig['no']}. {fig['judul']}").font = Font(name=F, bold=True, size=10,
                                                                                         color=SECTION)
        ws.cell(row=r + TINGGI - 2, column=1, value=fig["sumber"]).font = Font(name=F, size=8, italic=True,
                                                                               color="7F7F7F")
        for j, h in enumerate([""] + [x["nama"] for x in fig["seri"]]):
            c = ws.cell(row=r + 1, column=KOL + j, value=h)
            c.font, c.fill = Font(name=F, bold=True, color="FFFFFF", size=9), PatternFill("solid", fgColor=NAVY)
        for i, l in enumerate(fig["label"]):
            ws.cell(row=r + 2 + i, column=KOL, value=l).font = Font(name=F, size=9)
            for j, x in enumerate(fig["seri"], 1):
                c = ws.cell(row=r + 2 + i, column=KOL + j, value=x["nilai"][i])
                c.font = Font(name=F, size=9)
                c.number_format = "#,##0" + ("." + "0" * fig["desimal"] if fig["desimal"] else "")
        n = len(fig["label"])
        kelompok = [[j] for j in range(len(fig["seri"]))] if fig.get("berdampingan") else [range(len(fig["seri"]))]
        for g, idx in enumerate(kelompok):
            idx = list(idx)
            garis = all(fig["seri"][j].get("tipe") in ("garis", "tangga") for j in idx)
            ch = LineChart() if garis else BarChart()
            if not garis:
                ch.type, ch.gapWidth = "col", 60
                if fig.get("tumpuk"):
                    ch.grouping, ch.overlap = "stacked", 100
            for j in idx:
                ch.add_data(Reference(ws, min_col=KOL + 1 + j, min_row=r + 1, max_row=r + 1 + n), titles_from_data=True)
            ch.set_categories(Reference(ws, min_col=KOL, min_row=r + 2, max_row=r + 1 + n))
            for x, j in zip(ch.series, idx):
                w = fig["seri"][j]["warna"].lstrip("#")
                if garis:
                    x.graphicalProperties = GraphicalProperties()
                    x.graphicalProperties.line.solidFill, x.graphicalProperties.line.width = w, 28575
                    x.marker.symbol, x.marker.size, x.smooth = "circle", 6, False
                    x.marker.graphicalProperties = GraphicalProperties(solidFill=w)
                    x.marker.graphicalProperties.line.noFill = True
                else:
                    x.graphicalProperties = GraphicalProperties(solidFill=w)
                    x.graphicalProperties.line.noFill = True
            if not fig.get("tumpuk"):
                ch.dataLabels = DataLabelList()
                ch.dataLabels.showVal = True
                for a in ("showSerName", "showCatName", "showLegendKey", "showPercent"):
                    setattr(ch.dataLabels, a, False)
                ch.dataLabels.position = "t" if garis else "outEnd"
            _polos(ch)
            if fig.get("sumbu_bebas"):
                from bot3_narrator.figur import _sumbu
                lo, hi, st = _sumbu([y for j in idx for y in fig["seri"][j]["nilai"]], False)
                ch.y_axis.scaling.min, ch.y_axis.scaling.max, ch.y_axis.majorUnit = lo, hi, st
            ch.legend.position = "b"
            ch.width, ch.height = (19.5, 8.6) if len(kelompok) == 1 else (9.7, 8.6)
            ws.add_chart(ch, f"{'A' if g == 0 else 'F'}{r + 1}")
        r += TINGGI
    for col in range(1, KOL - 1):
        ws.column_dimensions[get_column_letter(col)].width = 10
    for col in range(KOL, KOL + 6):
        ws.column_dimensions[get_column_letter(col)].width = 18


def save_workbook(path: Path, tables: list[dict], store: dict, figs: list[dict] | None = None) -> Path:
    from core.fmt import unit_info
    scale = unit_info(store["currency"])[0]
    wb = Workbook()
    wb.remove(wb.active)
    name = store.get("name", store["ticker"])
    for t in sorted(tables, key=lambda t: t["period"]):
        if t.get("view"):
            write_view_sheet(wb, t, name, store["ticker"], store["currency"])
        else:
            write_period_sheet(wb, "", t, name, store["ticker"], store["currency"], scale)
    if tables:                                    # analisis lengkap (semua rasio) untuk periode terbaru
        latest = max(tables, key=lambda t: t["period"])
        write_period_sheet(wb, "Analisis", latest, name, store["ticker"], store["currency"], scale)
        wb.move_sheet("Analisis", offset=len(wb.sheetnames))
    if figs:
        write_chart_sheet(wb, figs)
    write_data_sheet(wb, store, scale)
    write_validation_sheet(wb, tables)
    wb.save(path)
    return path
