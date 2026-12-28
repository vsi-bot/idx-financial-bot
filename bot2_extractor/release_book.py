"""Spreadsheet per rilis (satu emiten, satu periode) dengan RUMUS HIDUP: setiap angka di tabel, analisis, jembatan laba,
kontribusi dan PBV dihitung dengan rumus dari sheet Data, yang memuat angka laporan keuangan apa adanya.

Sheet: Tabel | Analisis | Penyesuaian | Historis PBV | Rincian Lengkap | Data | Catatan
- Data: angka laporan (satuan penuh). Arus (laba rugi, arus kas): kumulatif laporan kini, tahun lalu, dan dua laporan
  sebelumnya di tahun berjalan (kuartal = selisih kumulatif). Posisi (neraca): akhir tahun lalu, kini, kuartal lalu.
- Tabel: tampilan sama dengan gambar Discord, seluruhnya rumus ke Data (dibagi satuan tampilan di Data!B3).
- Analisis: margin, kontribusi komponen, jembatan laba (YoY & QoQ), dan cek rekonsiliasi komponen = total.
File .xlsx ini juga diubah menjadi Google Sheet publik (lihat storage.publish_sheet).
"""
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L

from bot2_extractor.excel_out import GOLD, GROWTH_FILL, HL_FILL, NAVY, SECTION, write_period_sheet

FONT = "Arial"
HEAD = PatternFill("solid", fgColor=NAVY)
HEADG = PatternFill("solid", fgColor=GOLD)
PINK = PatternFill("solid", fgColor=GROWTH_FILL)
GREEN = PatternFill("solid", fgColor=HL_FILL)
WHITE = Font(name=FONT, bold=True, color="FFFFFF")
B = Font(name=FONT, bold=True)
N = Font(name=FONT)
GREY = Font(name=FONT, color="595959")
SEC = Font(name=FONT, bold=True, color=SECTION)
PCT = '0.0%;-0.0%;0.0%'
BPS = '+#,##0" bps";-#,##0" bps";0" bps"'
EXTRA = ["net_revenue", "core_cost", "total_op_income", "pbt", "gross_profit", "operating_profit", "net_profit", "revenue", "tax", "opex",
         "core_income", "core_cost", "nii", "noncore_income", "provision", "np_nci", "non_operating", "cogs"]
BRIDGE_G = [("gross_profit", "Laba kotor", 1), ("opex", "Beban usaha", -1), ("non_operating", "Pos non-operasional", 1),
            ("tax", "Beban pajak", -1), ("np_nci", "Kepentingan nonpengendali", -1)]
BRIDGE_F = [("revenue", "Pendapatan", 1), ("core_cost", "Beban bunga & keuangan", -1), ("opex", "Beban operasional", -1),
            ("provision", "CKPN", -1), ("tax", "Beban pajak", -1), ("np_nci", "Kepentingan nonpengendali", -1)]
BRIDGE_B = [("nii", "Pendapatan bunga/bagi hasil bersih", 1), ("noncore_income", "Pendapatan operasional lain", 1),
            ("opex", "Beban operasional", -1), ("provision", "Beban pencadangan", -1), ("tax", "Beban pajak", -1)]


def _hdr(ws, row, heads, gcols=()):
    for j, h in enumerate(heads, 1):
        c = ws.cell(row=row, column=j, value=h)
        c.font, c.fill = WHITE, HEADG if j in gcols else HEAD
        c.alignment = Alignment(horizontal="left" if j == 1 else "center", vertical="center", wrap_text=True)


def _is_stock(key, vals):
    return key.startswith("bs_") or key == "cf_end_cash" or (vals[1] is not None and vals[3] == vals[1]
                                                              and not key.startswith(("rev", "cogs", "core", "non")))


def build(path: Path, table: dict, store: dict) -> Path:
    view, P = table["view"], table["period"]
    tk, cur = store["ticker"], store["currency"]
    scale, unit = view["scale"], ("Rp miliar" if cur == "IDR" else f"{cur} juta")
    q = view["q_available"]
    wb = Workbook()
    wsT = wb.active
    wsT.title = "Tabel"
    wsA, wsP, wsH = wb.create_sheet("Analisis"), wb.create_sheet("Penyesuaian"), wb.create_sheet("Historis PBV")
    wsD = wb.create_sheet("Data")

    # ------------------------------------------------------------------ Data
    wsD["A1"] = f"{store.get('name', tk)} ({tk}) - data laporan keuangan {P.label} (satuan penuh {cur})"
    wsD["A1"].font = B
    wsD["A3"], wsD["B3"] = "Satuan tampilan (pembagi)", scale
    wsD["A4"] = ("Kolom C-F untuk pos arus = kumulatif: tahun lalu | kini | laporan kuartal sebelumnya | dua laporan "
                 "sebelumnya. Untuk pos posisi (neraca) = akhir tahun lalu | kini | akhir kuartal lalu.")
    wsD["A4"].font = GREY
    _hdr(wsD, 5, ["Kunci", "Pos", f"{view['cols'][0]} / awal", f"{view['cols'][1]} (kini)", "Laporan/posisi sebelumnya",
                  "Dua laporan sebelumnya", "Jenis"])
    drow, r = {}, 6
    rows = [x for x in view["rows"] if x["kind"] != "sec"]
    for x in rows:
        k, v = x.get("key") or x["label_en"], x["vals"]
        kind = "rasio" if x["fmt"] in ("pct", "x") else "posisi" if _is_stock(k, v) else "arus"
        c_, d_ = v[0], v[1]
        if kind == "arus":
            e_ = (d_ - v[3]) if (d_ is not None and v[3] is not None and P.idx > 0) else None
            f_ = (e_ - v[2]) if (e_ is not None and v[2] is not None and P.idx > 1) else (0 if P.idx == 1 else None)
        else:
            e_, f_ = v[2], None
        for j, val in enumerate([k, x.get("label") or x["label_en"], c_, d_, e_, f_, kind], 1):
            wsD.cell(row=r, column=j, value=val).font = N
        drow[k] = r
        r += 1
    for k in EXTRA:                                         # pos pendukung analisis yang tidak tampil di tabel
        m = table["m"].get(k)
        if k in drow or not m:
            continue
        v = m["vals"]
        e_ = (v[1] - v[4]) if (v[1] is not None and v[4] is not None and P.idx > 0) else None
        f_ = (e_ - v[3]) if (e_ is not None and v[3] is not None and P.idx > 1) else (0 if P.idx == 1 else None)
        for j, val in enumerate([k, m.get("label") or k, v[0], v[1], e_, f_, "arus"], 1):
            wsD.cell(row=r, column=j, value=val).font = GREY
        drow[k] = r
        r += 1
    for col in "CDEF":
        for i in range(6, r):
            wsD[f"{col}{i}"].number_format = '#,##0;(#,##0);"-"'
    wsD.column_dimensions["A"].width, wsD.column_dimensions["B"].width = 34, 44
    for col in "CDEF":
        wsD.column_dimensions[col].width = 20

    # ------------------------------------------------------------------ Historis PBV
    hist = ((store.get("market") or {}).get("hist")) or []
    _hdr(wsH, 1, ["Tanggal", "Harga penutupan", "Saham tercatat", "Laporan acuan", f"Ekuitas induk ({cur})",
                  "Kurs (IDR per unit)", "Sumber kurs", "BVPS (Rp)", "PBV (x)"])
    for i, h in enumerate(hist, 2):
        vals = [h["date"], h["close"], h["shares"], h.get("period"), h.get("equity"), h.get("fx"), h.get("fx_source")]
        for j, val in enumerate(vals, 1):
            wsH.cell(row=i, column=j, value=val).font = N
        wsH.cell(row=i, column=8, value=f'=IFERROR(E{i}*F{i}/C{i},"")').number_format = '#,##0.00'
        wsH.cell(row=i, column=9, value=f'=IFERROR(IF(H{i}>0,B{i}/H{i},"n.a."),"n.a.")').number_format = '0.00"x"'
        wsH.cell(row=i, column=3).number_format = '#,##0'
        wsH.cell(row=i, column=5).number_format = '#,##0'
    last_pbv = f"'Historis PBV'!I{len(hist) + 1}" if hist else None
    for j, w in enumerate([12, 14, 18, 12, 20, 14, 22, 12, 10], 1):
        wsH.column_dimensions[L(j)].width = w

    # ------------------------------------------------------------------ Tabel (rumus)
    heads = [f"{store.get('name', tk)} - {tk}.IJ ({unit})", view["cols"][0], view["cols"][1], "YoY"]
    if q:
        heads += [view["cols"][2], view["cols"][3], "QoQ"]
    _hdr(wsT, 1, heads, gcols={4, 7})
    r = 2
    for x in view["rows"]:
        if x["kind"] == "sec":
            m = re.search(r"YtD: (\S+) vs (\S+) \| QoQ: (\S+) vs (\S+)\)", x["label_en"])
            if m:                                          # neraca: kolom = posisi akhir periode, bukan periode laba rugi
                bh = [x["label_en"].split(" (")[0], m.group(1), m.group(2), "YtD"]
                if q:
                    bh += [m.group(3), m.group(4), "QoQ"]
                _hdr(wsT, r, bh, gcols={4, 7})
            else:
                wsT.cell(row=r, column=1, value=x["label_en"]).font = SEC
            r += 1
            continue
        k = x.get("key") or x["label_en"]
        j = drow[k]
        kind = wsD.cell(row=j, column=7).value
        lab = ("    " if x["kind"] == "comp" else "") + x["label_en"]
        c1 = wsT.cell(row=r, column=1, value=lab)
        c1.font = GREY if x["kind"] == "comp" else B if x["kind"] == "total" else N
        S = "Data!$B$3"
        if x["fmt"] == "x":                               # PBV
            wsT.cell(row=r, column=3, value=f"={last_pbv}" if last_pbv else "n.a.").number_format = '0.00"x"'
            if q:
                wsT.cell(row=r, column=6, value=f"={last_pbv}" if last_pbv else "n.a.").number_format = '0.00"x"'
        elif x["fmt"] == "pct":
            f = {2: f"=Data!C{j}", 3: f"=Data!D{j}", 4: f'=IFERROR((C{r}-B{r})*10000,"-")'}
            if q:
                f.update({5: f'=IF(Data!E{j}="","-",Data!E{j})', 6: f"=Data!D{j}", 7: f'=IFERROR((F{r}-E{r})*10000,"-")'})
            for col, fm in f.items():
                c = wsT.cell(row=r, column=col, value=fm)
                c.number_format = BPS if col in (4, 7) else PCT
        else:
            f = {2: f'=IF(Data!C{j}="","-",Data!C{j}/{S})', 3: f'=IF(Data!D{j}="","-",Data!D{j}/{S})',
                 4: f'=IFERROR(IF(Data!C{j}>0,Data!D{j}/Data!C{j}-1,"n.m."),"-")'}
            if q:
                if kind == "arus":
                    f[5] = f'=IF(Data!E{j}="","-",(Data!E{j}-N(Data!F{j}))/{S})'
                    f[6] = f'=IF(Data!E{j}="","-",(Data!D{j}-Data!E{j})/{S})'
                else:
                    f[5] = f'=IF(Data!E{j}="","-",Data!E{j}/{S})'
                    f[6] = f'=IF(Data!D{j}="","-",Data!D{j}/{S})'
                f[7] = f'=IFERROR(IF(E{r}>0,F{r}/E{r}-1,"n.m."),"-")'
            for col, fm in f.items():
                c = wsT.cell(row=r, column=col, value=fm)
                c.number_format = PCT if col in (4, 7) else ('#,##0;(#,##0);"-"' if cur == "IDR" else '#,##0.0;(#,##0.0);"-"')
        for col in range(1, len(heads) + 1):
            cell = wsT.cell(row=r, column=col)
            if x.get("hl"):
                cell.fill = GREEN
            elif col in (4, 7):
                cell.fill = PINK
            if col > 1 and cell.font != B:
                cell.font = GREY if x["kind"] == "comp" else B if x["kind"] == "total" else N
        r += 1
    wsT.cell(row=r + 1, column=1, value="Sumber: Perusahaan (IDX), diolah Victoria Sekuritas Indonesia. Semua sel adalah "
                                         "rumus ke sheet Data; baris hijau = penggerak utama/perubahan signifikan.").font = GREY
    if view.get("pbv_note"):
        wsT.cell(row=r + 2, column=1, value="* " + view["pbv_note"]).font = GREY
    if view.get("note"):
        wsT.cell(row=r + 3, column=1, value="** " + view["note"]).font = GREY
    wsT.column_dimensions["A"].width = 46
    for col in range(2, 8):
        wsT.column_dimensions[L(col)].width = 13
    wsT.freeze_panes = "B2"

    # ------------------------------------------------------------------ Analisis
    def ref(k, col):
        return f"Data!{col}{drow[k]}" if k in drow else None

    def qv(k, which):                                     # nilai kuartal dari kumulatif (rumus)
        j = drow.get(k)
        if not j:
            return None
        return f"(Data!D{j}-Data!E{j})" if which == "cur" else f"(Data!E{j}-N(Data!F{j}))"

    r = 1
    wsA.cell(row=r, column=1, value="Margin & rasio (rumus)").font = SEC
    r += 1
    _hdr(wsA, r, ["Rasio", view["cols"][0], view["cols"][1], "Perubahan (bps)"], gcols={4})
    r += 1
    bank = table["template"].startswith("bank")
    fin = table["template"] == "financing"
    ratios = ([("CIR (beban operasional / pendapatan bersih)", "opex", "net_revenue"), ("Margin laba sebelum pajak", "pbt",
               "revenue"), ("Margin laba bersih", "net_profit", "revenue"), ("Tarif pajak efektif", "tax", "pbt")] if fin else
              [("CIR (beban operasional / pendapatan operasional)", "opex", "total_op_income"),
               ("Tarif pajak efektif", "tax", "pbt"), ("Marjin laba bersih / pendapatan operasional", "net_profit",
                                                        "total_op_income")] if bank else
              [("Margin laba kotor", "gross_profit", "revenue"), ("Margin laba operasional", "operating_profit", "revenue"),
               ("Margin laba bersih", "net_profit", "revenue"), ("Tarif pajak efektif", "tax", "pbt")])
    for name, a, b in ratios:
        if a not in drow or b not in drow:
            continue
        wsA.cell(row=r, column=1, value=name).font = N
        for col, dc in ((2, "C"), (3, "D")):
            wsA.cell(row=r, column=col, value=f'=IFERROR({ref(a, dc)}/{ref(b, dc)},"-")').number_format = PCT
        wsA.cell(row=r, column=4, value=f'=IFERROR((C{r}-B{r})*10000,"-")').number_format = BPS
        r += 1

    r += 1
    wsA.cell(row=r, column=1, value="Kontribusi komponen terhadap perubahan pos induk (dipakai di narasi bila 0-100%)").font = SEC
    r += 1
    _hdr(wsA, r, ["Komponen", "Pos induk", "Perubahan komponen", "Perubahan induk", "Kontribusi YoY", "Kontribusi QoQ"])
    r += 1
    comps = [x for x in rows if x["kind"] == "comp" and x.get("parent") in drow and x["fmt"] == "num"]
    for x in comps:
        k, p = x.get("key"), x["parent"]
        wsA.cell(row=r, column=1, value=x.get("label") or x["label_en"]).font = N
        wsA.cell(row=r, column=2, value=wsD.cell(row=drow[p], column=2).value).font = GREY
        wsA.cell(row=r, column=3, value=f'=IFERROR((N({ref(k, "D")})-N({ref(k, "C")}))/Data!$B$3,"-")').number_format = '#,##0.0;(#,##0.0)'
        wsA.cell(row=r, column=4, value=f'=IFERROR(({ref(p, "D")}-{ref(p, "C")})/Data!$B$3,"-")').number_format = '#,##0.0;(#,##0.0)'
        wsA.cell(row=r, column=5, value=f'=IFERROR(C{r}/D{r},"-")').number_format = PCT
        if q and drow.get(k):
            wsA.cell(row=r, column=6, value=f'=IF(Data!E{drow[k]}="","-",IFERROR(({qv(k, "cur")}-{qv(k, "prev")})/'
                                             f'({qv(p, "cur")}-{qv(p, "prev")}),"-"))').number_format = PCT
        r += 1

    for gi, title in ((0, "YoY"), (1, "QoQ")):
        if gi == 1 and not q:
            continue
        r += 1
        wsA.cell(row=r, column=1, value=f"Jembatan laba bersih {title} (dampak ke laba = tanda x perubahan)").font = SEC
        r += 1
        _hdr(wsA, r, ["Pos", "Tanda", f"Dampak ke laba ({unit})", "Porsi dari total penopang / penekan"])
        r += 1
        top = r
        for k, name, sign in (BRIDGE_B if bank else BRIDGE_F if table["template"] == "financing" else BRIDGE_G):
            if k not in drow:
                continue
            wsA.cell(row=r, column=1, value=name).font = N
            wsA.cell(row=r, column=2, value=sign)
            dlt = (f"({ref(k, 'D')}-{ref(k, 'C')})" if gi == 0 else f"({qv(k, 'cur')}-{qv(k, 'prev')})")
            wsA.cell(row=r, column=3, value=f'=IFERROR(B{r}*{dlt}/Data!$B$3,0)').number_format = '#,##0.0;(#,##0.0)'
            r += 1
        bot = r - 1
        for i in range(top, r):
            wsA.cell(row=i, column=4, value=f'=IFERROR(IF(C{i}>0,C{i}/SUMIF(C${top}:C${bot},">0"),'
                                               f'C{i}/SUMIF(C${top}:C${bot},"<0")),"-")').number_format = PCT
        wsA.cell(row=r, column=1, value="Perubahan laba bersih (cek = jumlah dampak)").font = B
        np_d = (f"({ref('net_profit', 'D')}-{ref('net_profit', 'C')})" if gi == 0
                else f"({qv('net_profit', 'cur')}-{qv('net_profit', 'prev')})") if "net_profit" in drow else "0"
        wsA.cell(row=r, column=3, value=f"=IFERROR({np_d}/Data!$B$3,0)").number_format = '#,##0.0;(#,##0.0)'
        wsA.cell(row=r, column=4, value=f'=IF(ABS(C{r}-SUM(C{top}:C{bot}))<=MAX(1,ABS(C{r})*0.05),"OK",'
                                         f'"Selisih "&TEXT(C{r}-SUM(C{top}:C{bot}),"#,##0.0")&" (pos lain)")')
        r += 1

    r += 1
    wsA.cell(row=r, column=1, value="Rekonsiliasi: jumlah komponen = pos induk").font = SEC
    r += 1
    _hdr(wsA, r, ["Pos induk", "Jumlah komponen", "Pos induk", "Status"])
    r += 1
    for p in sorted({x["parent"] for x in comps}):
        ks = [drow[x["key"]] for x in comps if x["parent"] == p]
        wsA.cell(row=r, column=1, value=wsD.cell(row=drow[p], column=2).value).font = N
        wsA.cell(row=r, column=2, value="=(" + "+".join(f"N(Data!D{j})" for j in ks) + ")/Data!$B$3").number_format = '#,##0.0'
        wsA.cell(row=r, column=3, value=f"=Data!D{drow[p]}/Data!$B$3").number_format = '#,##0.0'
        wsA.cell(row=r, column=4, value=f'=IF(ABS(B{r}-C{r})<=0.1,"OK","SELISIH")')
        r += 1
    wsA.column_dimensions["A"].width = 52
    for col in "BCDEF":
        wsA.column_dimensions[col].width = 18

    # ------------------------------------------------------------------ Penyesuaian
    _hdr(wsP, 1, ["Pos sekali terjadi / penyesuaian", f"Nilai ({unit})", "Sumber", "Dampak"])
    ev = table.get("evidence") or {}
    tax = ev.get("tax") or {}
    r = 2
    for d in [x for x in tax.get("drivers", []) if x.get("one_off")]:
        wsP.cell(row=r, column=1, value=d.get("label_id") or d.get("label_en")).font = N
        wsP.cell(row=r, column=2, value=d["cur"] / scale).number_format = '#,##0.0'
        wsP.cell(row=r, column=3, value=f"Catatan laporan keuangan, hlm. {tax.get('page')}").font = GREY
        if "tax" in drow and "pbt" in drow:
            wsP.cell(row=r, column=4, value=f'="Tarif pajak efektif tanpa pos ini: "&TEXT((Data!D{drow["tax"]}-B{r}*Data!$B$3)'
                                             f'/Data!D{drow["pbt"]},"0.0%")')
        r += 1
    if r == 2:
        wsP.cell(row=2, column=1, value="Tidak ada pos sekali terjadi yang teridentifikasi dari catatan laporan keuangan.").font = GREY
    wsP.column_dimensions["A"].width, wsP.column_dimensions["C"].width, wsP.column_dimensions["D"].width = 60, 34, 40

    # ------------------------------------------------------------------ Cek Akun (cek & imbang per akun penting)
    _three_statement(wb.create_sheet("3-Statement", 1), table, store)
    _cek_akun(wb.create_sheet("Cek Akun"), table, cur)

    # ------------------------------------------------------------------ rincian lengkap (semua pos & rasio bot)
    try:
        write_period_sheet(wb, "Rincian Lengkap", table, store.get("name", tk), tk, cur, scale)
        wb.move_sheet("Rincian Lengkap", offset=len(wb.sheetnames))
    except Exception:
        pass
    wb.move_sheet("Data", offset=len(wb.sheetnames))
    wb.active = 0
    wb.save(path)
    return path


def _cek_akun(ws, table: dict, cur: str):
    """Tiap identitas: komponen (angka laporan, satuan penuh) -> jumlah hitung (rumus) vs angka laporan -> selisih
    & status (rumus). Toleransi = maks(0,1% x angka laporan, 0,05 satuan tampilan). Inti: >0,5% = GAGAL."""
    unit = 1e9 if cur == "IDR" else 1e6
    ws["A1"] = f"Cek & imbang per akun penting ({table['period'].label}) - satuan penuh {cur}"
    ws["A1"].font = B
    ws["A2"] = ("Inti (neraca seimbang, laba, laba induk + NCI, struktur laba pembiayaan) menahan rilis bila selisih > 0,5%. "
                "Pendukung hanya peringatan. Toleransi pembulatan: 0,1% atau 0,05 satuan tampilan.")
    ws["A2"].font = GREY
    ws["B3"], ws["C3"] = "Toleransi absolut", 0.05 * unit
    ws["C3"].number_format = "#,##0"
    r = 5
    items = [ch for ch in table.get("checks", []) if ch.get("total")]
    if not items:
        ws.cell(row=r, column=1, value="Tidak ada cek identitas untuk periode ini.").font = GREY
    for ch in items:
        _hdr(ws, r, [ch["name"], "Tanda", "Nilai laporan", "Jenis"])
        ws.cell(row=r, column=4, value="Inti" if ch["core"] else "Pendukung")
        r += 1
        first = r
        for lab, v, sg in ch["parts"]:
            ws.cell(row=r, column=1, value="    " + lab).font = N
            ws.cell(row=r, column=2, value=sg)
            ws.cell(row=r, column=3, value=v).number_format = "#,##0;(#,##0)"
            r += 1
        last = r - 1
        ws.cell(row=r, column=1, value="Jumlah hitung").font = B
        ws.cell(row=r, column=3, value=f"=SUMPRODUCT(B{first}:B{last},C{first}:C{last})").number_format = "#,##0;(#,##0)"
        ws.cell(row=r + 1, column=1, value=ch["total"][0] + " (laporan)").font = B
        ws.cell(row=r + 1, column=3, value=ch["total"][1]).number_format = "#,##0;(#,##0)"
        ws.cell(row=r + 2, column=1, value="Selisih").font = B
        ws.cell(row=r + 2, column=3, value=f"=C{r}-C{r + 1}").number_format = "#,##0;(#,##0)"
        ws.cell(row=r + 3, column=1, value="Status").font = B
        tol = f"MAX(0.001*ABS(C{r + 1}),$C$3)"
        fail = f'IF(ABS(C{r + 2})<=0.005*ABS(C{r + 1}),"PERINGATAN","GAGAL")' if ch["core"] else '"PERINGATAN"'
        st = ws.cell(row=r + 3, column=3, value=f'=IF(ABS(C{r + 2})<={tol},"SESUAI",{fail})')
        st.font = B
        r += 5
    ws.column_dimensions["A"].width = 62
    for col, w in (("B", 10), ("C", 24), ("D", 14)):
        ws.column_dimensions[col].width = w


VSI_RED = "C00000"
VSI_RED_FILL = PatternFill("solid", fgColor=VSI_RED)
VSI_SOFT = PatternFill("solid", fgColor="F8E5E5")       # baris total
VSI_GRP = Font(name=FONT, bold=True, color=VSI_RED)


def _three_statement(ws, table: dict, store: dict, years: int = 4):
    """Laba rugi, neraca, arus kas 4 tahun buku ke belakang + kumulatif periode berjalan (bahasa Inggris, tanpa
    proyeksi), palet merah VSI. Tahun yang belum ada datanya ditulis n.a."""
    from openpyxl.styles import Border, Side
    from bot2_extractor import statements
    from core.fmt import unit_info, unit_header
    st3 = statements.build(store, table["period"], years=years)
    div = unit_info(st3["currency"])[0]
    dec = 0 if st3["currency"] == "IDR" else 1
    fmt = "#,##0;(#,##0);-" if dec == 0 else "#,##0.0;(#,##0.0);-"
    thin = Side(style="thin", color="D9D9D9")
    top = Side(style="thin", color="000000")
    ws.sheet_view.showGridLines = False
    ws["A1"] = f"{store.get('name') or store['ticker']} - Three Financial Statements ({unit_header(st3['currency'])})"
    ws["A1"].font = Font(name=FONT, bold=True, size=12, color=VSI_RED)
    ws["A2"] = ("Prior-year interim figures as restated in the latest report. Derived lines (e.g. Other Assets) = total "
                "less components. n.a. = not yet available in the bot's records.")
    ws["A2"].font = GREY
    r = 4
    ncol = 1
    for sec in st3["sections"]:
        heads = [sec["title"]] + sec["cols"]
        ncol = max(ncol, len(heads))
        for j, h in enumerate(heads, 1):
            c = ws.cell(row=r, column=j, value=h)
            c.font, c.fill = WHITE, VSI_RED_FILL
            c.alignment = Alignment(horizontal="left" if j == 1 else "center", vertical="center")
        r += 1
        for row in sec["rows"]:
            bold = row["style"] == "b"
            c = ws.cell(row=r, column=1, value=("    " if row["style"] == "s" else "") + row["label"])
            c.font = B if bold else (GREY if row["style"] == "s" else N)
            c.border = Border(bottom=thin, top=top if bold else None)
            if bold:
                c.fill = VSI_SOFT
            for j, v in enumerate(row["vals"], start=2):
                cell = ws.cell(row=r, column=j, value="n.a." if v is None else round(v / div, dec))
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right")
                cell.font = (B if bold else (GREY if v is None else N))
                cell.border = Border(bottom=thin, top=top if bold else None)
                if bold:
                    cell.fill = VSI_SOFT
            r += 1
        r += 1
    bad = [c for c in st3["checks"] if not c["ok"]]
    ws.cell(row=r, column=1, value=("Balance check: OK (assets = liabilities + equity, tolerance 5%)" if not bad else
                                    "Balance check FAILED: " + ", ".join(f"{c['kolom']} {c['selisih_pct']}%" for c in bad)
                                    )).font = GREY
    ws.column_dimensions["A"].width = 46
    for j in range(2, ncol + 1):
        ws.column_dimensions[L(j)].width = 13
    ws.freeze_panes = "B5"
