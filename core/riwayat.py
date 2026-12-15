"""Riwayat Dokumen: daftar dokumen yang SUDAH ADA di Google Drive, per emiten.

Ditulis Bot 1 ke spreadsheet privat `_Sistem/Riwayat Dokumen`:
- "Per Emiten"        : baris = emiten, kolom = periode laporan keuangan (1Q21 ... ) dan annual report (AR2021 ...),
                        ✓ = sudah ada di Drive. Bisa disalin utuh (Ctrl+A, Ctrl+C) ke tombol "Sinkron riwayat" bookmarklet.
- "Dokumen Pendukung" : daftar file annual report / pubex / presentasi / siaran pers per emiten.
- "Kunci"             : satu kolom kode ringkas (fs|KODE|2026-tw3, ar|KODE|2024, file|nama) untuk bookmarklet.
Sumbernya Drive itu sendiri, jadi file yang diunggah manual juga tercatat.
"""
import logging
import re
from datetime import datetime, timedelta, timezone

from core import config as cfg
from core.periods import all_periods_until

log = logging.getLogger(__name__)
F = cfg.FOLDERS
NAME = "Riwayat Dokumen"
EVERY_HOURS = 6            # tanpa perubahan: perbarui tiap 6 jam
MIN_MINUTES = 30           # ada file baru: perbarui paling sering tiap 30 menit
AR_YEAR = re.compile(r"FY\s?(20\d{2})", re.I)
ANY_YEAR = re.compile(r"(20\d{2})")


def due(state: dict, changed: bool) -> bool:
    last = state.get("riwayat_at")
    if not last:
        return True
    age = datetime.now(timezone.utc) - datetime.fromisoformat(last)
    return age >= (timedelta(minutes=MIN_MINUTES) if changed else timedelta(hours=EVERY_HOURS))


def collect(st, state: dict, wl: dict) -> tuple[list[dict], list[dict], list[str], list[str]]:
    from core.docs import SUPPORT_DIR, classify
    today = datetime.now(timezone.utc).date()
    years = int((cfg.SETTINGS.get("idx_scraper", {}).get("backfill") or {}).get("years", 5))
    y0 = today.year - years
    periods = all_periods_until(y0, today)
    from core.aturan_dokumen import min_fy
    ar_years = list(range(min_fy(today), today.year))        # annual report: 2 tahun buku terakhir (aturan bergeser)
    cols = ["kode"] + [p.label for p in periods] + [f"AR{y}" for y in ar_years] + ["dokumen_pendukung"]
    have = state.get("have", {})
    rows, docs_rows, keys = [], [], []
    for tk in sorted(wl):
        h = have.get(tk, {})
        r = {"kode": tk}
        for p in periods:
            ok = bool(h.get(p.key))
            r[p.label] = "✓" if ok else ""
            if ok:
                keys.append(f"fs|{tk}|{p.key}")
        ars, n = set(), 0
        base = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", create=False)
        folders = [(base, SUPPORT_DIR)] if base else []
        arc = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}/Arsip", create=False) if base else None
        if arc:
            folders.append((arc, f"{SUPPORT_DIR}/Arsip"))
        for fid, where in folders:
            for f in st.list(fid):
                if f["is_folder"] or not f["name"].lower().endswith(".pdf"):
                    continue
                kind = classify(f["name"]) or "lainnya"
                n += 1
                keys.append("file|" + f["name"])
                docs_rows.append({"kode": tk, "jenis": kind, "nama_file": f["name"], "folder": where})
                if kind == "annual_report":
                    m = AR_YEAR.search(f["name"]) or ANY_YEAR.search(f["name"])
                    if m:
                        ars.add(int(m.group(1)))
        for y in ar_years:
            r[f"AR{y}"] = "✓" if y in ars else ""
            if y in ars:
                keys.append(f"ar|{tk}|{y}")
        r["dokumen_pendukung"] = n
        rows.append(r)
    return rows, docs_rows, keys, cols


def build(st, state: dict, wl: dict, changed: bool = False, force: bool = False) -> str | None:
    wl_sig = ",".join(sorted(wl))
    if state.get("riwayat_wl") != wl_sig:          # watchlist berubah (emiten ditambah/dihapus): perbarui sekarang
        force = True
    if not (force or due(state, changed)):
        return None
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    rows, docs_rows, keys, cols = collect(st, state, wl)
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor=cfg.SETTINGS.get("theme", {}).get("header", "C00000"))

    def table(ws, columns, data, width=None):
        ws.append(columns)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for d in data:
            ws.append([d.get(k, "") for k in columns])
        for i, col in enumerate(columns, 1):
            w = width or max([len(str(col))] + [len(str(d.get(col, ""))) for d in data[:500]]) + 2
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 70)
        ws.freeze_panes = "B2"

    ws = wb.active
    ws.title = "Per Emiten"
    table(ws, cols, rows)
    for row in ws.iter_rows(min_row=2, min_col=2):
        for c in row:
            c.alignment = Alignment(horizontal="center")
    table(wb.create_sheet("Dokumen Pendukung"), ["kode", "jenis", "nama_file", "folder"], docs_rows)
    table(wb.create_sheet("Kunci"), ["kunci"], [{"kunci": k} for k in keys])
    info = wb.create_sheet("Petunjuk")
    for line in (
        f"Diperbarui otomatis oleh Bot 1: {datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=7))):%d %b %Y %H:%M} WIB.",
        "✓ = dokumen sudah ada di Google Drive (termasuk yang diunggah manual).",
        "Bookmarklet: buka sheet 'Per Emiten' (atau kolom 'Kunci'), Ctrl+A, Ctrl+C, lalu tempel di tombol 'Sinkron riwayat'.",
        "Boleh disalin ke Excel dan ditandai sendiri: isi sel periode dengan apa saja (mis. ✓ atau 1) bila dokumen",
        "itu tidak perlu diambil lagi; kosong, '-' atau '0' berarti belum ada.",
    ):
        info.append([line])
    info.column_dimensions["A"].width = 120
    path = cfg.WORK_DIR / "riwayat_dokumen.xlsx"
    wb.save(path)
    folder = st.folder(F["system"])
    try:
        url = st.publish_sheet(path, folder, NAME, public=False)
    except Exception as e:                     # jembatan lama tanpa aksi privat: simpan sebagai file .xlsx biasa
        log.warning("Riwayat Dokumen sebagai Google Sheet gagal (%s); disimpan sebagai .xlsx.", e)
        st.upload(path, folder, NAME + ".xlsx")
        url = ""
    state["riwayat_at"] = datetime.now(timezone.utc).isoformat()
    state["riwayat_wl"] = wl_sig
    state["riwayat_url"] = url or state.get("riwayat_url", "")
    log.info("Riwayat Dokumen diperbarui: %s emiten, %s kunci.", len(rows), len(keys))
    return url
