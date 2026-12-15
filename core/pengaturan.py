"""Google Sheet "Pengaturan Bot" di folder _Sistem: satu tempat untuk mengatur emiten & aturan rilis.

Tab yang dibaca bot (judul kolom di baris 1, urutan kolom bebas):
  Emiten             : Kode | Nama | Sektor | Rilis (Ya/Tahan/Tidak) | Narasi (Otomatis/Antrean Claude) |
                       Narasi Mulai (mis. FY26; kosong = bawaan) | Musiman (Ya/Tidak) | Template OK (Ya/Tidak) |
                       Catatan (tidak dibaca bot)
  Catatan Analis     : Kode | Periode | Catatan
  Struktur & Koreksi : Jenis (Struktur/Koreksi) | Kode | Periode atau Pos | Keterangan

- Bila sheet belum ada, bot membuatnya sekali dari aturan yang berlaku sekarang (watchlist.csv, review_ok.txt,
  catatan_analis.txt, struktur.txt, koreksi.txt, settings claude_manual). File lama tetap disimpan sebagai cadangan.
- Bot membaca sheet setiap putaran (<= 15 menit), jadi perubahan berlaku pada putaran berikutnya.
- Baris yang isinya tidak valid diabaikan: bot memakai versi valid terakhir untuk emiten itu dan mengirim
  pemberitahuan ke Discord (sekali per kesalahan).
- Bila sheet tidak terbaca (mis. jembatan Apps Script belum diperbarui), bot kembali memakai file txt/csv lama.
"""
import logging
import re

from core import config as cfg
from core.storage import get_storage

log = logging.getLogger(__name__)
NAME = "Pengaturan Bot"
LAST_OK = "pengaturan_terakhir.json"      # salinan valid terakhir (untuk baris yang rusak)
SECTORS = ["Energy", "Basic Materials", "Industrials", "Consumer Non-Cyclicals", "Consumer Cyclicals", "Healthcare",
           "Finance", "Property & Real Estate", "Technology", "Infrastructures", "Transportation & Logistic"]
RILIS = ["Ya", "Tahan", "Tidak"]
NARASI = ["Otomatis", "Antrean Claude"]
YN = ["Ya", "Tidak"]
EMITEN_COLS = ["Kode", "Nama", "Sektor", "Rilis", "Narasi", "Narasi Mulai", "Musiman", "Template OK", "Catatan"]
_state: dict = {}


# ------------------------------------------------------------------ baca
def load() -> dict | None:
    """{'emiten': {KODE: {...}}, 'notes': {(KODE, PERIODE): teks}, 'struktur': {...}, 'koreksi': {...}, 'url': ...}
    atau None bila sheet tidak bisa dipakai (bot memakai file lama)."""
    if "data" in _state:
        return _state["data"]
    _state["data"] = None
    st = get_storage()
    sysf = st.folder(cfg.FOLDERS["system"])
    try:
        tabs = st.read_sheet(sysf, NAME)
    except Exception as e:                              # jembatan lama: aksi read_sheet belum ada
        log.warning("Pengaturan Bot tidak terbaca (%s); memakai file txt/csv lama.", e)
        return None
    if tabs is None:
        try:
            _create(st, sysf)
            tabs = st.read_sheet(sysf, NAME)
        except Exception as e:
            log.warning("Pengaturan Bot belum bisa dibuat: %s", e)
            return None
        if tabs is None:
            return None
        _notify(f"Google Sheet **{NAME}** dibuat di folder _Sistem dari aturan yang berlaku sekarang. "
                f"Mulai sekarang ubah emiten & aturan rilis di sheet itu.")
    data = _parse(tabs, st, sysf)
    _state["data"] = data
    return data


def _rows(tabs, *names):
    for n in names:
        for k, v in tabs.items():
            if k.strip().lower() == n.lower() and v:
                head = [str(h).strip().lower() for h in v[0]]
                return [{head[i]: str(c).strip() for i, c in enumerate(r) if i < len(head) and head[i]}
                        for r in v[1:] if any(str(c).strip() for c in r)]
    return None


def _pick(val, allowed):
    v = (val or "").strip().lower()
    for a in allowed:
        if v == a.lower():
            return a
    return None


def _parse(tabs, st, sysf) -> dict | None:
    rows = _rows(tabs, "Emiten")
    if rows is None:
        _notify(f"Tab **Emiten** tidak ditemukan di {NAME}; bot memakai file watchlist.csv lama.")
        return None
    last = st.read_json(sysf, LAST_OK, {}) or {}
    last_em = last.get("emiten", {})
    em, errors = {}, []
    for i, r in enumerate(rows, start=2):
        kode = (r.get("kode") or "").upper()
        if not re.fullmatch(r"[A-Z]{4}", kode):
            errors.append(f"baris {i}: Kode '{r.get('kode')}' tidak valid (harus 4 huruf)")
            continue
        rilis = _pick(r.get("rilis") or "Ya", RILIS)
        narasi = _pick(r.get("narasi") or "Antrean Claude", NARASI)
        mus = _pick(r.get("musiman") or "Tidak", YN)
        tok = _pick(r.get("template ok") or "Tidak", YN)
        sektor = _pick(r.get("sektor"), SECTORS) or (r.get("sektor") or "").strip()
        bad = [nm for nm, v in (("Rilis", rilis), ("Narasi", narasi), ("Musiman", mus), ("Template OK", tok)) if v is None]
        if not r.get("nama"):
            bad.append("Nama kosong")
        mulai = (r.get("narasi mulai") or "").strip().upper()
        if mulai:
            try:
                from core.periods import Period
                Period.parse_label(mulai)
            except Exception:
                bad.append(f"Narasi Mulai '{mulai}' (contoh: FY26, 1Q27)")
        if bad:
            errors.append(f"baris {i} ({kode}): isian tidak valid pada " + ", ".join(bad)
                          + (" - memakai pengaturan valid terakhir" if kode in last_em else " - emiten dilewati"))
            if kode in last_em:
                em[kode] = last_em[kode]
            continue
        em[kode] = {"nama": r["nama"], "sektor": sektor, "rilis": rilis, "narasi": narasi,
                    "musiman": mus == "Ya", "template_ok": tok == "Ya", "narasi_mulai": mulai}
    notes, struktur, koreksi = {}, {}, {}
    for r in _rows(tabs, "Catatan Analis") or []:
        if r.get("kode") and r.get("periode") and r.get("catatan"):
            notes[(r["kode"].upper(), r["periode"].upper())] = r["catatan"]
    for r in _rows(tabs, "Struktur & Koreksi", "Struktur dan Koreksi") or []:
        jenis = (r.get("jenis") or "").lower()
        kode, kunci = (r.get("kode") or "").upper(), r.get("periode atau pos") or ""
        if not kode or not kunci:
            continue
        if jenis.startswith("struktur"):
            struktur[(kode, kunci.upper())] = r.get("keterangan") or ""
        elif jenis.startswith("koreksi") and (r.get("keterangan") or "rutin").lower().startswith("rutin"):
            koreksi.setdefault(kode, set()).add(kunci)
    if errors:
        key = "|".join(errors)
        if last.get("_errors") != key:                  # beri tahu sekali per kombinasi kesalahan
            _notify(f"{NAME}: {len(errors)} baris diabaikan -> " + "; ".join(errors[:8]), "warn")
    try:
        st.write_json(sysf, LAST_OK, {"emiten": em, "_errors": "|".join(errors)})
    except Exception as e:  # pragma: no cover
        log.warning("salinan pengaturan terakhir gagal disimpan: %s", e)
    return {"emiten": em, "notes": notes, "struktur": struktur, "koreksi": koreksi, "url": tabs.get("_url")}


def _notify(text, level="info"):
    try:
        from core import discord
        discord.status(text, level)
    except Exception as e:  # pragma: no cover
        log.info("notifikasi pengaturan: %s (%s)", text, e)


# ------------------------------------------------------------------ buat dari aturan sekarang
def _create(st, sysf):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from core import sysfiles as sf

    wl = sf.legacy_watchlist()
    ok = sf.legacy_review_ok()
    cm = (cfg.SETTINGS.get("claude_manual", {}) or {}).get("tickers") or []
    if isinstance(cm, str):
        cm = cm.replace(";", ",").split(",")
    cm = {str(x).strip().upper() for x in cm if str(x).strip()}

    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="C00000")

    def sheet(ws, heads, widths):
        ws.append(heads)
        for j, w in enumerate(widths):
            c = ws.cell(row=1, column=j + 1)
            c.font, c.fill = head_font, head_fill
            ws.column_dimensions[c.column_letter].width = w
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Emiten"
    sheet(ws, EMITEN_COLS, [8, 42, 24, 9, 16, 13, 10, 13, 40])
    for tk, v in sorted(wl.items()):
        ws.append([tk, v["nama"], v["sektor"], "Ya", "Antrean Claude" if ("ALL" in cm or tk in cm) else "Otomatis",
                   v.get("narasi_mulai", ""), "Ya" if v["musiman"] else "Tidak", "Ya" if tk in ok else "Tidak", ""])
    n = 1000
    for col, opts in (("C", SECTORS), ("D", RILIS), ("E", NARASI), ("G", YN), ("H", YN)):
        dv = DataValidation(type="list", formula1='"' + ",".join(opts) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{n}")

    ws2 = wb.create_sheet("Catatan Analis")
    sheet(ws2, ["Kode", "Periode", "Catatan"], [8, 10, 100])
    for (tk, per), txt in sorted(sf.legacy_analyst_notes().items()):
        ws2.append([tk, per, txt])

    ws3 = wb.create_sheet("Struktur & Koreksi")
    sheet(ws3, ["Jenis", "Kode", "Periode atau Pos", "Keterangan"], [12, 8, 40, 80])
    for (tk, per), txt in sorted(sf.legacy_structure_notes().items()):
        ws3.append(["Struktur", tk, per, txt])
    for tk, items in sorted(sf.legacy_corrections().items()):
        for it in sorted(items):
            ws3.append(["Koreksi", tk, it, "rutin"])
    dv = DataValidation(type="list", formula1='"Struktur,Koreksi"', allow_blank=True)
    ws3.add_data_validation(dv)
    dv.add("A2:A1000")

    ws4 = wb.create_sheet("Petunjuk")
    for line in [
        "Cara pakai (bot membaca sheet ini setiap putaran, paling lambat 15 menit):",
        "Rilis: Ya = dianalisis & dikirim ke Discord; Tahan = dianalisis tetapi tidak dikirim (masuk notifikasi); "
        "Tidak = emiten tidak dianalisis.",
        "Narasi: Antrean Claude = narasi ditulis lewat Claude Project lalu dicek bot; Otomatis = narasi bot langsung.",
        "Narasi Mulai: periode pertama yang dibuatkan narasi untuk emiten ini (mis. FY26, 1Q27); kosong = bawaan bot.",
        "Musiman: Ya = perbandingan kuartal (QoQ) diberi catatan musiman.",
        "Template OK: Ya = tabel emiten dengan template baru sudah ditinjau, tidak perlu ditahan lagi.",
        "Catatan: bebas, tidak dibaca bot.",
        "Catatan Analis: Kode | Periode (mis. 3Q26) | kalimat konteks yang disisipkan ke narasi.",
        "Struktur & Koreksi: Struktur = perubahan struktur grup (Periode); Koreksi = pos yang rutin (Nama pos seperti "
        "di tabel, Keterangan 'rutin').",
        "Baris yang isinya tidak valid diabaikan; bot memakai pengaturan valid terakhir dan memberi tahu di Discord.",
        "File lama (watchlist.csv, review_ok.txt, dll.) disimpan sebagai cadangan dan tidak lagi dibaca selama sheet ini ada.",
    ]:
        ws4.append([line])
    ws4.column_dimensions["A"].width = 140

    path = cfg.WORK_DIR / f"{NAME}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    st.publish_sheet(path, sysf, NAME, public=False)
    log.info("%s dibuat di _Sistem.", NAME)
