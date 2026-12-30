"""Bot 2: membaca file di folder emiten, menghitung QoQ/YoY, menulis Excel per emiten."""
import logging
import re

from core import config as cfg
from core import discord
from core.periods import Period
from core.storage import get_storage
from bot2_extractor import excel_out, metrics, store
from bot2_extractor.idx_excel import parse
from bot2_extractor.pdf_segments import extract_segments

log = logging.getLogger(__name__)
F = cfg.FOLDERS
REQUIRED = {"general": ["revenue", "net_profit"], "financing": ["revenue", "net_profit", "pbt"], "bank": ["core_income", "net_profit", "bs_loans", "bs_deposits"],
            "bank_sharia": ["core_income", "net_profit", "bs_loans", "bs_deposits"]}


def workbook_name(ticker: str) -> str:
    return f"{ticker} - Financial Data.xlsx"


def _period_folders(st, ticker):
    base = st.folder(f"{F['emiten']}/{ticker}")
    out = []
    for f in st.list(base):
        m = re.search(r"(1Q|2Q|3Q|FY)(\d{2})$", f["name"])
        if f["is_folder"] and m:
            p = Period.parse_label(m.group(1) + m.group(2))
            if p.year >= cfg.DATA["start_year"]:
                out.append((p, f["id"]))
    return base, sorted(out)


BANK_PARSER_REV = "ea-2026-12"   # naikkan bila pemetaan neraca bank berubah (memicu ekstrak ulang file bank)


FIX_REV = "2026-12b"             # perbaikan skala angka, dana tabarru', dan total aset salah ketik (29 Des 2026)


def needs_fix(entry: dict | None, currency: str, sig_old: dict | None) -> bool:
    """Data tersimpan yang jelas salah baca (aset terlalu kecil atau neraca tidak seimbang): ekstrak ulang sekali saja."""
    from bot2_extractor.idx_excel import MIN_ASSETS
    if not entry or (sig_old or {}).get("fix") == FIX_REV:
        return False
    c = entry.get("cur") or {}
    ta, tl, eq = (c.get(k) for k in ("bs_total_assets", "bs_total_liab", "bs_equity"))
    if not ta:
        return False
    if ta < MIN_ASSETS.get(currency, 0) / 10:
        return True
    return tl is not None and eq is not None and abs((tl + eq + (c.get("bs_syirkah") or 0)) / ta - 1) > 0.005


_hist: dict[str, dict] = {}                 # data riwayat per emiten, dibaca sekali per proses


def _acuan(data: dict, key: str) -> dict | None:
    """Laporan akhir tahun sebelumnya: dari data laporan, atau data riwayat untuk tahun sebelum data.start_year."""
    ref = store.akhir_tahun_lalu(data["periods"], key)
    if ref:
        return ref
    tk = data["ticker"]
    if tk not in _hist:
        from bot2_extractor import history
        _hist[tk] = history.load(tk)["periods"]
    return store.akhir_tahun_lalu(_hist[tk], key)


def perlu_ulang(data: dict, key: str) -> bool:
    """Periode tersimpan yang salah baca (needs_fix) atau salah mata uang."""
    e = data["periods"].get(key)
    if not e:
        return False
    cur = e.get("currency") or data.get("currency", "IDR")
    return needs_fix(e, cur, data["files"].get(key)) or store.beda_mata_uang(e, _acuan(data, key), cur) is not None


def run(ticker: str, force: bool = False) -> dict:
    st = get_storage()
    data = store.load(ticker)
    base, folders = _period_folders(st, ticker)
    updated = []
    for p, fid in folders:
        files = [f for f in st.list(fid) if not f["is_folder"] and not f["name"].startswith("_lama_")]
        xlsx = next((f for f in files if f["name"].lower().endswith(".xlsx")), None)
        from bot2_extractor.presentation import extract as read_pres, is_presentation
        pres = next((f for f in files if f["name"].lower().endswith(".pdf") and is_presentation(f["name"])), None)
        pdf = max((f for f in files if f["name"].lower().endswith(".pdf") and not is_presentation(f["name"])),
                  key=lambda f: f.get("size") or 0, default=None)
        if not xlsx:
            continue
        sig = {"xlsx": xlsx.get("md5"), "pdf": pdf.get("md5") if pdf else None, "pres": pres.get("md5") if pres else None}
        if str(data.get("template", "")).startswith("bank"):
            sig["v"] = BANK_PARSER_REV               # definisi aset produktif (NIM) berubah -> ekstrak ulang sekali
        old_sig = data["files"].get(p.key) or {}
        fix = perlu_ulang(data, p.key)
        if fix or old_sig.get("fix"):
            sig["fix"] = FIX_REV if fix else old_sig["fix"]
        if not force and not fix and old_sig == sig:
            continue
        local_x = cfg.WORK_DIR / f"{ticker}_{p.label}.xlsx"
        st.download(xlsx["id"], local_x)
        try:
            parsed = parse(local_x)
        except Exception as e:
            discord.status(f"{ticker} {p.label}: Excel file could not be read ({e}).", "error")
            continue
        if parsed["period"] != p.key:
            discord.status(f"{ticker} {p.label}: Excel content shows period {parsed['period']}, skipped.", "warn")
            continue
        if parsed["template"] == "unsupported":
            discord.status(f"{ticker}: report template ({parsed['industry']}) is not mapped yet. "
                           f"Send this file to the bot developer.", "warn")
            continue
        store.align(parsed, _acuan(data, p.key))
        missing = [k for k in REQUIRED.get(parsed["template"], []) if not parsed["cur"].get(k)]
        if missing:
            discord.status(f"{ticker} {p.label}: required items not found in Excel: {', '.join(missing)}. "
                           f"Mapping needs adjustment.", "warn")
        segments = None
        if pdf:
            local_p = cfg.WORK_DIR / f"{ticker}_{p.label}.pdf"
            st.download(pdf["id"], local_p)
            key = "nii" if parsed["template"].startswith("bank") else "revenue"
            try:
                segments = extract_segments(local_p, p.year, p.end_date.month, parsed["cur"].get(key),
                                            parsed["prior"].get(key))
            except Exception as e:
                log.warning("Segmen %s %s gagal dibaca: %s", ticker, p.label, e)
            if not segments:
                log.info("%s %s: tabel segmen di PDF tidak terbaca/tidak cocok, dilewati.", ticker, p.label)
        notes_found = _read_notes(local_p, local_x, parsed) if pdf else []
        _override_bank_noncore(parsed, notes_found)
        store.ingest(data, parsed, segments, sig)
        data["periods"][p.key]["evidence"] = _evidence(parsed, notes_found)
        # tanggal rilis (untuk PBV tanpa melihat ke depan) & kurs dari laporan itu sendiri (laporan USD)
        from datetime import date as _date
        ent = data["periods"][p.key]
        ent["release_date"] = parsed.get("release_date") or ent.get("release_date") or _date.today().isoformat()
        fx = parsed.get("fx_rate")
        if not fx and parsed.get("currency", "IDR") != "IDR" and pdf:
            from core.market import fx_from_pdf
            fx = fx_from_pdf(local_p)
        from core.market import normalize_fx
        ent["fx"] = normalize_fx(fx)               # Excel kadang menulis kurs dalam ribuan / terbalik
        from core.sysfiles import structure_notes
        manual = structure_notes().get((ticker, p.label))
        if manual:
            data["periods"][p.key]["structure_note"] = manual
        elif pdf:
            kw = _structure_keywords(local_p, p.year)
            if kw:
                data["periods"][p.key]["structure_kw"] = kw
        if pres and parsed["template"].startswith("bank"):
            local_s = cfg.WORK_DIR / f"{ticker}_{p.label}_pres.pdf"
            st.download(pres["id"], local_s)
            kpi = read_pres(local_s)
            if kpi:
                data["periods"][p.key]["presentation"] = kpi
            else:
                discord.status(f"{ticker} {p.label}: presentasi tidak memuat metrik yang terbaca dengan yakin.", "info")
        updated.append(p.key)

    if not data["periods"]:
        return data
    data["currency"] = data["periods"][max(data["periods"], key=Period.parse_key)].get("currency") or data["currency"]
    try:                                          # harga & PBV terkini (cache data pasar milik bot, read-only ke sumber)
        from core import market
        market.attach(data, market.load_cache(st))
    except Exception as e:  # pragma: no cover
        log.warning("%s: data pasar tidak terpasang: %s", ticker, e)
    if updated or force or not st.find(base, workbook_name(ticker)):
        tables = []
        for pk in sorted(data["periods"]):
            P = Period.parse_key(pk)
            try:
                tables.append(metrics.build(data, P))
            except Exception as e:
                log.exception("Tabel %s %s gagal dibuat: %s", ticker, pk, e)
        path = cfg.WORK_DIR / workbook_name(ticker)
        excel_out.save_workbook(path, tables, data, _grafik(st, data))
        st.upload(path, base, workbook_name(ticker))
        log.info("%s: workbook diperbarui (%d periode).", ticker, len(tables))
    store.save(data)
    data["_updated"] = updated
    return data


def _grafik(st, data: dict) -> list[dict]:
    """Grafik laporan periode terbaru untuk sheet "Grafik"; gagal = workbook tanpa sheet itu."""
    if not (cfg.SETTINGS.get("report") or {}).get("grafik"):
        return []
    try:
        from bot3_narrator import figur
        return figur.susun(st, data, Period.parse_key(max(data["periods"], key=lambda k: Period.parse_key(k))))
    except Exception as e:
        log.warning("%s: sheet Grafik dilewati: %s", data["ticker"], e)
        return []


def _structure_keywords(pdf_path, year: int):
    """Cari indikasi perubahan struktur grup di PDF; kembalikan potongan kalimat (tanpa menebak)."""
    import re as _re
    from pypdf import PdfReader
    words = cfg.SETTINGS.get("structure", {}).get("keywords", [])
    try:
        r = PdfReader(str(pdf_path))
        if r.is_encrypted:
            r.decrypt("")
        for page in r.pages[:120]:
            t = _re.sub(r"\s+", " ", page.extract_text() or "")
            low = t.lower()
            for w in words:
                for mt in _re.finditer(_re.escape(w.lower()), low):
                    i = mt.start()
                    window = t[max(0, i - 150):i + 200]
                    if str(year) in window:          # peristiwa tahun berjalan, bukan kebijakan akuntansi umum
                        return "laporan menyebut '" + t[max(0, i - 60):i + 120].strip() + "'"
    except Exception:
        return None
    return None


# ------------------------------------------------------------ bukti penyebab (catatan PDF + arus kas)
def _read_notes(pdf_path, xlsx_path, parsed) -> list:
    """Baca catatan PDF yang tervalidasi terhadap angka laporan laba rugi Excel."""
    from openpyxl import load_workbook
    from bot2_extractor.idx_excel import _pick
    from bot2_extractor import notes
    try:
        wb = load_workbook(xlsx_path, read_only=True)
        isr = _pick(wb, "Statement of profit or loss")
    except Exception:
        return []
    f = parsed.get("factor") or 1.0
    targets = {r["en"]: r["cur"] for r in isr if r["cur"]
               and not r["en"].lower().startswith(("total comprehensive", "other comprehensive", "basic", "diluted",
                                                   "comprehensive"))}
    cur = parsed["cur"]
    for k, name in (("noncore_income", "other operating income (total)"), ("opex", "operating expenses (total)"),
                    ("provision", "provision (total)")):
        if cur.get(k):
            targets[name] = cur[k] / f
    try:
        return notes.read_notes(pdf_path, targets, f)
    except Exception as e:
        log.warning("Catatan PDF gagal dibaca: %s", e)
        return []


def _override_bank_noncore(parsed, notes_found):
    """Bank: rincian pendapatan operasional lain dari catatan PDF (lebih akurat daripada pos 'lainnya' di Excel)."""
    if not parsed["template"].startswith("bank"):
        return
    note = next((n for n in notes_found if n["topic"] == "other_income" and n["matched"] == "other operating income (total)"), None)
    if not note or not note["groups"]:
        return
    comps, used = {}, set()
    for g in note["groups"]:
        low = " ".join(x["id"].lower() for x in g["items"])
        gain = sum(abs(x["cur"]) for x in g["items"] if x["id"].lower().startswith(("keuntungan", "kenaikan", "kerugian",
                                                                                    "penurunan", "gain", "loss")))
        if gain >= 0.8 * sum(abs(x["cur"]) for x in g["items"]):
            name = "Keuntungan surat berharga"
        elif any(w in low for w in ("rahn", "komisi", "provisi", "administrasi", "jasa", "imbalan", "fee")):
            name = "Pendapatan berbasis jasa"
        else:
            name = g["id"] or "Pendapatan lainnya"
        comps[name] = (comps.get(name, (0, 0))[0] + g["cur"], comps.get(name, (0, 0))[1] + g["prior"])
        used |= {id(x) for x in g["items"]}
    group_items = [x for g in note["groups"] for x in g["items"]]
    for x in note["items"]:
        if any(x["cur"] == y["cur"] and x["id"] == y["id"] for y in group_items) or \
                any(abs(x["cur"] - g["cur"]) < 1 for g in note["groups"]):
            continue
        comps[x["id"]] = (x["cur"], x["prior"])
    tot_c, tot_p = sum(v[0] for v in comps.values()), sum(v[1] for v in comps.values())
    if abs(tot_c - note["total"]["cur"]) > 0.005 * abs(note["total"]["cur"]):
        log.info("Rincian pendapatan lain dari catatan tidak menjumlah ke total, dilewati.")
        return
    for side in ("cur", "prior"):
        for k in [k for k in parsed[side] if k.startswith("noncore_comp::")]:
            del parsed[side][k]
    for name, (c, pr) in comps.items():
        parsed["cur"][f"noncore_comp::{name}"] = c
        parsed["prior"][f"noncore_comp::{name}"] = pr


def _evidence(parsed, notes_found) -> dict:
    """Ringkasan penyebab per topik, disimpan di gudang data dan dipakai narasi & prompt Claude."""
    from bot2_extractor import notes
    ev = {}
    for n in notes_found:
        d = notes.drivers(n, top=6, min_share=0.05)
        if not d:
            continue
        item = {"total": n["total"], "drivers": d, "page": n["page"],
                "groups": [{"label": notes._clean(g["id"]), "cur": g["cur"], "prior": g["prior"]}
                           for g in n.get("groups", []) if abs(g["cur"] - n["total"]["cur"]) > 1]}
        if n["topic"] == "tax":
            one = sum(x["cur"] for x in d if x["one_off"] and x["cur"] > 0 and not x["prior"])
            pbt = parsed["cur"].get("pbt")
            if one and pbt:
                item["etr_ex_oneoff"] = (n["total"]["cur"] - one) / pbt
                item["oneoff_tax"] = one
        ev[n["topic"]] = item
    for sec in ("investing", "financing"):
        key = "cf_cfi" if sec == "investing" else "cf_cff"
        d = notes.cash_flow_drivers(parsed.get("cf_lines", {}).get(sec, []), parsed["cur"].get(key) or 0)
        if d:
            ev[f"cf_{sec}"] = {"drivers": d}
    return ev
