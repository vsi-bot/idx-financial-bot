"""Scraper IDX berjadwal: cari dokumen baru emiten watchlist, unduh, periksa, taruh di Drive Inbox.

Satu putaran (tiap 10 menit, jam kerja):
1. Cari  : pengumuman IDX 2 hari terakhir (annual report, pubex, presentasi, siaran pers, laporan keuangan)
           + daftar laporan keuangan per emiten yang belum lapor.
2. Unduh : semua file baru per emiten (Tahap 1 -> 2 -> 3), diperiksa (benar PDF/XLSX, ukuran wajar, tanpa makro).
3. Simpan: ke `Inbox/KODE/` dengan nama yang dikenali Bot 1 (laporan keuangan -> folder periode,
           dokumen pendukung -> `Dokumen Pendukung`). Bot 1 tidak perlu diubah.
4. Catat : status emiten (lengkap/sebagian/belum), riwayat run & file -> Google Sheet "Progres Scraper IDX".
5. Lapor : mode tes -> progres ke Discord tiap putaran; selalu -> peringatan bila file belum masuk 45 menit.

Jalankan:  python -m bot1_collector.idx_watch loop   (dipakai workflow scraper.yml)
           python -m bot1_collector.idx_watch once   (satu putaran, untuk uji manual)
"""
import hashlib
import io
import json
import logging
import re
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode, unquote, urlsplit

from core import config as cfg
from core.periods import Period, all_periods_until

log = logging.getLogger(__name__)
C = cfg.SETTINGS.get("idx_scraper", {})
B = C.get("backfill") or {}
F = cfg.FOLDERS
WIB = timezone(timedelta(hours=7))
STATE = "scraper_state.json"
HISTORY = "scraper_riwayat.json"
MAX_BYTES = 35 * 1024 * 1024          # batas jembatan Apps Script
MIN_BYTES = 1024
LABEL = {"annual_report": "Annual Report", "pubex": "Public Expose", "presentasi": "Presentation",
         "siaran_pers": "Press Release", "lk": "Laporan Keuangan"}
EXIT_CHAIN, EXIT_NEW_IP, EXIT_OFF_HOURS = 0, 10, 2


def now_wib() -> datetime:
    return datetime.now(WIB)


def iso(d: datetime) -> str:
    return d.astimezone(WIB).isoformat(timespec="seconds")


def parse_dt(s) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=WIB)       # waktu IDX tanpa zona = WIB
    except ValueError:
        return None


def g(d: dict, *names, default=None):
    """Ambil field JSON IDX tanpa peduli huruf besar/kecil (IDX tidak konsisten)."""
    if not isinstance(d, dict):
        return default
    low = {k.lower(): v for k, v in d.items()}
    for n in names:
        v = low.get(n.lower())
        if v not in (None, ""):
            return v
    return default


# ------------------------------------------------------------------ pemeriksaan file
def safe_name(name: str, ext: str) -> str:
    stem = PurePosixPath(unquote(name or "").replace("\\", "/")).name
    stem = re.sub(r"\.(pdf|xlsx)$", "", stem, flags=re.I)
    stem = re.sub(r"[^A-Za-z0-9 ._()\-]+", "_", stem).strip(" ._") or "dokumen"
    return f"{stem[:140]}.{ext}"


def check_file(data: bytes, ext: str) -> str | None:
    """Kembalikan alasan penolakan, atau None bila file aman disimpan. File tidak pernah dibuka/dijalankan."""
    if len(data) < MIN_BYTES:
        return f"terlalu kecil ({len(data)} byte)"
    if len(data) > MAX_BYTES:
        return f"terlalu besar ({len(data) // 1048576} MB, batas 35 MB)"
    if data[:1024].lstrip().lower().startswith((b"<!doctype", b"<html")):
        return "yang diterima halaman web, bukan file"
    if ext == "pdf":
        return None if b"%PDF-" in data[:1024] else "bukan PDF asli"
    if ext == "xlsx":
        if not data.startswith(b"PK\x03\x04"):
            return "bukan XLSX asli"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                    return "struktur XLSX tidak valid"
                if any(n.lower().endswith("vbaproject.bin") for n in names):
                    return "berisi makro (ditolak)"
                if any(n.startswith("/") or ".." in n.split("/") for n in names):
                    return "isi arsip mencurigakan"
                if sum(i.file_size for i in z.infolist()) > 300 * 1024 * 1024:
                    return "isi arsip terlalu besar"
        except zipfile.BadZipFile:
            return "XLSX rusak"
        return None
    return "jenis file tidak diizinkan"


def ext_of(name: str) -> str | None:
    m = re.search(r"\.(pdf|xlsx)$", (name or "").split("?")[0], re.I)
    return m.group(1).lower() if m else None


# ------------------------------------------------------------------ status & antrean
def load(st):
    s = st.read_json(F["system"], STATE, None) or {}
    s.setdefault("items", {})
    s.setdefault("fs_checked", {})
    s.setdefault("blocked_since", None)
    s.setdefault("blocked_streak", 0)
    s.setdefault("blocked_alerted", False)
    s.setdefault("api_used", {"date": "", "n": 0})
    s.setdefault("runs", 0)
    s.setdefault("sheet_url", "")
    h = st.read_json(F["system"], HISTORY, None) or {}
    h.setdefault("runs", [])
    h.setdefault("files", [])
    return s, h


def add_item(state, url, ticker, kind, title, published, name, period=None, new=None, backfill=False,
             year=None, sort=None) -> bool:
    from bot1_collector.idx_fetch import safe_url
    try:
        url = safe_url(url)
    except ValueError as e:
        log.warning("Lampiran dilewati: %s", e)
        return False
    ext = ext_of(name) or ext_of(urlsplit(url).path)
    if not ext or url in state["items"]:
        return False
    state["items"][url] = {"ticker": ticker, "kind": kind, "title": (title or "")[:200], "period": period,
                           "published": published, "first_seen": iso(now_wib()), "status": "antre",
                           "attempts": 0, "ext": ext, "orig": safe_name(name or urlsplit(url).path, ext)}
    if backfill:
        state["items"][url].update(backfill=True, year=year, sort=sort or str(published or "")[:10])
    if new is not None:
        new.append(url)
    return True


def target_name(it: dict) -> str:
    """Nama file di Inbox yang dikenali Bot 1."""
    tk, ext, orig = it["ticker"], it["ext"], it["orig"]
    if it["kind"] == "lk":
        if ext == "xlsx" and re.search(r"FinancialStatement-\d{4}-", orig, re.I):
            return orig                                        # nama asli IDX sudah dikenali
        return safe_name(f"{tk}_{it['period']}_{orig}", ext)  # pola KODE_3Q26_... (USER_RE Bot 1)
    if it["kind"] == "annual_report" and it.get("year"):
        day = f"FY{it['year']}"                                 # mis. "BBCA Annual Report FY2024 - ..."
    else:
        day = (parse_dt(it.get("published")) or parse_dt(it["first_seen"])).strftime("%Y%m%d")
    return safe_name(f"{tk} {LABEL[it['kind']]} {day} - {orig}", ext)


def emiten_status(state, days=3) -> dict:
    cut = now_wib() - timedelta(days=days)
    out = {}
    for it in state["items"].values():
        if it["status"] == "lewati" or it.get("backfill") or (parse_dt(it["first_seen"]) or cut) < cut:
            continue
        e = out.setdefault(it["ticker"], {"total": 0, "selesai": 0, "gagal": 0})
        e["total"] += 1
        e["selesai"] += it["status"] == "selesai"
        e["gagal"] += it["status"] == "gagal"
    for e in out.values():
        e["status"] = "lengkap" if e["selesai"] == e["total"] else ("sebagian" if e["selesai"] else "belum")
    return out


def age_min(it: dict) -> float:
    ref = parse_dt(it.get("published")) or parse_dt(it["first_seen"])
    first = parse_dt(it["first_seen"])
    if ref and first and ref > first:          # jam terbit di masa depan/aneh: pakai waktu pertama terlihat
        ref = first
    return (now_wib() - ref).total_seconds() / 60 if ref else 0


# ------------------------------------------------------------------ pencarian
def classify_title(title: str) -> str | None:
    t = (title or "").lower()
    if re.search(C.get("skip_titles", "$^"), t):
        return None
    for kind, rx in (C.get("kinds") or {}).items():
        if re.search(rx, t):
            return kind
    return None


def discover_announcements(fx, wl, state, new, priority, ticker="", date_from=None, date_to=None,
                           backfill=False) -> int:
    today = now_wib()
    size = int(C.get("announcement_page_size", 100))
    seen_ids, n_rows = set(), 0
    date_from = date_from or (today - timedelta(days=C.get("announcement_lookback_days", 2))).strftime("%Y%m%d")
    date_to = date_to or today.strftime("%Y%m%d")
    for page in range(10 if backfill else 5):
        params = {"kodeEmiten": ticker, "emitenType": "*", "indexFrom": page * size, "pageSize": size,
                  "dateFrom": date_from, "dateTo": date_to, "lang": "id", "keyword": ""}
        data, _ = fx.get(f"{C['announcement_api']}?{urlencode(params)}")
        replies = g(json.loads(data), "Replies", "Results", default=[]) or []
        fresh = 0
        for rep in replies:
            p = g(rep, "pengumuman", default=rep)
            rid = g(p, "Id2", "Id", "NoPengumuman") or json.dumps(p, sort_keys=True)[:200]
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            fresh += 1
            tk = str(g(p, "Kode_Emiten", "KodeEmiten", default="")).strip().upper()
            if tk not in wl:
                continue
            title = g(p, "JudulPengumuman", "PerihalPengumuman", "Judul", default="")
            kind = classify_title(title)
            if not kind:
                continue
            if kind == "lk":                     # laporan keuangan diambil dari daftar laporan (ada Excel-nya)
                if not backfill:
                    priority.add(tk)
                continue
            pub = g(p, "TglPengumuman", "CreatedDate")
            for a in g(rep, "attachments", "Attachments", default=[]) or []:
                url = g(a, "FullSavePath", "File_Path", "PDFFilename")
                name = g(a, "OriginalFilename", "File_Name", "PDFFilename", default="") or (url or "")
                if url:
                    add_item(state, url, tk, kind, title, pub, name, new=new, backfill=backfill)
        n_rows += fresh
        if len(replies) < size or not fresh:
            break
    return n_rows


def _bot1_have(st) -> dict:
    return (st.read_json(F["system"], "state.json", None) or {}).get("have", {})


def discover_fs(fx, st, wl, state, new, priority, limit=None) -> int:
    from bot1_collector.idx_scraper import pick_attachments
    have = _bot1_have(st)
    today = now_wib()
    periods = all_periods_until(cfg.DATA["start_year"], today.date())[-2:]
    cands = []
    for p in periods:
        fast = (today.date() - p.end_date).days <= C.get("fs_fast_days", 120)
        gap = timedelta(minutes=C.get("fs_fast_minutes", 20)) if fast else timedelta(hours=C.get("fs_slow_hours", 12))
        for tk in wl:
            if have.get(tk, {}).get(p.key) or state["fs_checked"].get(tk, {}).get(p.key) == "ada":
                continue
            last = parse_dt(state["fs_checked"].get(tk, {}).get(p.key))
            if tk not in priority and last and today - last < gap:
                continue
            cands.append((tk not in priority, last.timestamp() if last else 0, tk, p))
    cands.sort()
    checked = 0
    for _, _, tk, p in cands[: limit if limit is not None else C.get("fs_checks_per_cycle", 25)]:
        params = {"indexFrom": 1, "pageSize": 12, "year": p.year, "reportType": "rdf", "EmitenType": "s",
                  "periode": p.code, "kodeEmiten": tk, "SortColumn": "KodeEmiten", "SortOrder": "asc"}
        data, _ = fx.get(f"{cfg.SCRAPER['api_path']}?{urlencode(params)}")
        checked += 1
        res = [r for r in (g(json.loads(data), "Results", default=[]) or [])
               if str(g(r, "KodeEmiten", default="")).strip().upper() == tk]
        atts = pick_attachments(g(res[0], "Attachments", default=[]) or []) if res else []
        state["fs_checked"].setdefault(tk, {})[p.key] = "ada" if atts else iso(today)
        for a in atts:
            add_item(state, a.get("File_Path") or "", tk, "lk", f"Laporan Keuangan {p.label}",
                     g(a, "File_Modified", "FileModified"), a.get("File_Name") or "", period=p.label, new=new)
    return checked


# ------------------------------------------------------------------ isi mundur (dokumen lama)
def backfill_tasks(wl, state, have) -> list[tuple]:
    """Tugas isi mundur yang belum selesai, urut dari yang TERBARU ke yang terlama."""
    if not B.get("enabled"):
        return []
    today = now_wib().date()
    y0 = today.year - int(B.get("years", 5))
    done = set(state.setdefault("backfill", {}).get("done", []))
    order = {tk: i for i, tk in enumerate(wl)}
    out = []
    for p in all_periods_until(y0, today)[:-2]:                 # 2 periode terakhir sudah diurus jalur biasa
        for tk in wl:
            key = f"fs|{tk}|{p.key}"
            if key in done or have.get(tk, {}).get(p.key) or state["fs_checked"].get(tk, {}).get(p.key) == "ada":
                continue
            out.append((p.end_date, order[tk], key))
    for tk in wl:
        for y in range(y0, today.year):                          # annual report tahun buku y terbit ~April y+1
            if f"ar|{tk}|{y}" not in done:
                out.append((min(date(y + 1, 4, 30), today), order[tk], f"ar|{tk}|{y}"))
        for y in range(y0, today.year + 1):                      # pubex, presentasi, siaran pers per tahun
            if f"ann|{tk}|{y}" not in done:
                out.append((min(date(y, 12, 31), today), order[tk], f"ann|{tk}|{y}"))
    out.sort(key=lambda t: (-t[0].toordinal(), t[1]))
    return out


def discover_backfill(fx, st, wl, state, new) -> int:
    from bot1_collector.idx_fetch import Blocked
    from bot1_collector.idx_scraper import pick_attachments
    bf = state.setdefault("backfill", {})
    bf.setdefault("done", [])
    bf.setdefault("attempts", {})
    bf.setdefault("started", iso(now_wib()))
    tasks = backfill_tasks(wl, state, _bot1_have(st))
    calls = 0
    for _, _, key in tasks[: int(B.get("calls_per_cycle", 12))]:
        kind, tk, ref = key.split("|")
        try:
            if kind == "fs":
                p = Period.parse_key(ref)
                params = {"indexFrom": 1, "pageSize": 12, "year": p.year, "reportType": "rdf", "EmitenType": "s",
                          "periode": p.code, "kodeEmiten": tk, "SortColumn": "KodeEmiten", "SortOrder": "asc"}
                data, _ = fx.get(f"{cfg.SCRAPER['api_path']}?{urlencode(params)}")
                res = [r for r in (g(json.loads(data), "Results", default=[]) or [])
                       if str(g(r, "KodeEmiten", default="")).strip().upper() == tk]
                atts = pick_attachments(g(res[0], "Attachments", default=[]) or []) if res else []
                if atts:
                    state["fs_checked"].setdefault(tk, {})[p.key] = "ada"
                for a in atts:
                    add_item(state, a.get("File_Path") or "", tk, "lk", f"Laporan Keuangan {p.label}",
                             g(a, "File_Modified", "FileModified"), a.get("File_Name") or "", period=p.label,
                             new=new, backfill=True, sort=p.end_date.isoformat())
            elif kind == "ar":
                y = int(ref)
                params = {"indexFrom": 1, "pageSize": 12, "year": y, "reportType": C.get("annual_report_type", "rda"),
                          "EmitenType": "s", "periode": "audit", "kodeEmiten": tk, "SortColumn": "KodeEmiten",
                          "SortOrder": "asc"}
                data, _ = fx.get(f"{cfg.SCRAPER['api_path']}?{urlencode(params)}")
                res = [r for r in (g(json.loads(data), "Results", default=[]) or [])
                       if str(g(r, "KodeEmiten", default="")).strip().upper() == tk]
                pdfs = sorted([a for a in (g(res[0], "Attachments", default=[]) or []) if res and
                               ext_of(a.get("File_Name") or a.get("File_Path") or "") == "pdf"],
                              key=lambda a: -(a.get("File_Size") or 0))[:5] if res else []
                for a in pdfs:
                    add_item(state, a.get("File_Path") or "", tk, "annual_report", f"Annual Report {y}",
                             g(a, "File_Modified", "FileModified"), a.get("File_Name") or "", new=new,
                             backfill=True, year=y, sort=f"{y + 1}-04-30")
            else:
                y = int(ref)
                end = min(date(y, 12, 31), now_wib().date())
                discover_announcements(fx, {tk: {}}, state, new, set(), ticker=tk, date_from=f"{y}0101",
                                       date_to=end.strftime("%Y%m%d"), backfill=True)
            bf["done"].append(key)          # tahun berjalan cukup sekali: selanjutnya diurus jalur pengumuman harian
        except Blocked:
            raise
        except Exception as e:
            n = bf["attempts"][key] = bf["attempts"].get(key, 0) + 1
            log.warning("Isi mundur %s gagal (%s): %s", key, n, e)
            if n >= 3:
                bf["done"].append(key)
        calls += 1
    bf["remaining"] = max(0, len(tasks) - calls)
    return calls


def dest_folder(it: dict) -> str:
    """Dokumen baru -> Inbox (diproses Bot 1). Dokumen lama -> arsip langsung, agar tidak membanjiri Bot 2/Gemini."""
    tk = it["ticker"]
    inbox = f"{F['inbox']}/{tk}"
    if not it.get("backfill"):
        return inbox
    if it["kind"] == "lk":
        p = Period.parse_label(it["period"])
        return inbox if p.year >= cfg.DATA["start_year"] else f"{F['emiten']}/{tk}/{F['period_format'].format(label=p.label)}"
    if it["kind"] == "annual_report":
        recent = it.get("year") == now_wib().year - 1
    else:
        pub = parse_dt(it.get("published"))
        recent = bool(pub) and (now_wib() - pub).days <= int(B.get("archive_after_days", 180))
    from core.docs import SUPPORT_DIR
    return inbox if recent else f"{F['emiten']}/{tk}/{SUPPORT_DIR}/Arsip"


def backfill_summary(state) -> dict:
    bf = state.get("backfill") or {}
    files = [i for i in state["items"].values() if i.get("backfill")]
    return {"selesai_tugas": len(set(bf.get("done", []))), "sisa_tugas": bf.get("remaining", "belum dihitung"),
            "file_masuk": sum(i["status"] == "selesai" for i in files),
            "file_antre": sum(i["status"] == "antre" for i in files), "mulai": bf.get("started", "")}


# ------------------------------------------------------------------ unduh
def download_pending(fx, st, state, hist, wl, blocked_now: bool) -> dict:
    stats = {"diunduh": 0, "gagal": 0, "tertunda": 0, "tahap": set()}
    stats["isi_mundur"] = 0
    pend = [(u, it) for u, it in state["items"].items() if it["status"] == "antre"]
    live = [x for x in pend if not x[1].get("backfill")]
    old = [x for x in pend if x[1].get("backfill")]
    first = {}
    for _, it in live:                                         # per emiten: yang paling lama menunggu didahulukan
        first[it["ticker"]] = min(first.get(it["ticker"], it["first_seen"]), it["first_seen"])
    live.sort(key=lambda x: (first[x[1]["ticker"]], x[1]["ticker"], x[1]["first_seen"]))
    old.sort(key=lambda x: x[1].get("sort") or "", reverse=True)   # isi mundur: dokumen terbaru dulu
    tmp = cfg.WORK_DIR / "idx_scraper"
    tmp.mkdir(parents=True, exist_ok=True)
    budget = C.get("max_downloads_per_cycle", 40)
    budget_old = int(B.get("downloads_per_cycle", 20))
    for url, it in live + old:                                 # dokumen baru SELALU didahulukan
        if it.get("backfill"):
            allow_api = False                                  # kuota Tahap 3 hanya untuk dokumen baru
            if budget_old <= 0 or fx.blocked or blocked_now:
                continue
            budget_old -= 1
        else:
            allow_api = age_min(it) >= C.get("tahap3_after_minutes", 20) or it["attempts"] >= 2
            if budget <= 0 or (blocked_now and not allow_api) or (fx.blocked and not (allow_api and fx.api)):
                stats["tertunda"] += 1
                continue
            budget -= 1
        try:
            data, tier = fx.get(url, binary=True, allow_api=allow_api)
        except Exception as e:
            it["attempts"] += 1
            it["last_error"] = str(e)[:200]
            stats["tertunda"] += 1
            continue
        err = check_file(data, it["ext"])
        if err:
            it["attempts"] += 1
            it["last_error"] = err
            if it["attempts"] >= 4 or err.startswith("terlalu besar"):   # file >35 MB tidak dicoba ulang
                it["status"] = "gagal"
                stats["gagal"] += 1
            else:
                stats["tertunda"] += 1
            continue
        name = target_name(it)
        local = tmp / name
        local.write_bytes(data)
        try:
            st.upload(local, st.folder(dest_folder(it)), name)
        except Exception as e:                                  # Drive/jembatan sibuk: coba lagi putaran berikutnya
            it["attempts"] += 1
            it["last_error"] = f"simpan ke Drive gagal: {str(e)[:150]}"
            stats["tertunda"] += 1
            continue
        finally:
            local.unlink(missing_ok=True)
        done = now_wib()
        it.update(status="selesai", tahap=tier, done_at=iso(done), name=name, size=len(data),
                  sha256=hashlib.sha256(data).hexdigest())
        it.pop("last_error", None)
        stats["isi_mundur" if it.get("backfill") else "diunduh"] += 1
        stats["tahap"].add(tier)
        hist["files"].append({"masuk_inbox": iso(done), "terbit": it.get("published") or "", "kode": it["ticker"],
                              "jenis": LABEL[it["kind"]], "periode": it.get("period") or "", "nama_file": name,
                              "tahap": tier, "ukuran_kb": round(len(data) / 1024),
                              "menit_sejak_terbit": "" if it.get("backfill") else round(age_min(it)),
                              "isi_mundur": "ya" if it.get("backfill") else "", "tujuan": dest_folder(it),
                              "sha256": it["sha256"]})
    return stats


# ------------------------------------------------------------------ laporan: Discord & spreadsheet
def _webhook():
    import os
    return os.getenv("DISCORD_WEBHOOK_SCRAPER", "").strip() or cfg.DISCORD_WEBHOOK_URL


def post(text: str, level: str = "info"):
    from core import discord
    color = discord.COLORS.get(level)
    url = _webhook()
    if not url and not cfg.DISCORD_DRY_RUN:
        log.warning("Webhook Discord kosong; pesan tidak terkirim: %s", text[:200])
        return
    old = cfg.DISCORD_WEBHOOK_URL
    cfg.DISCORD_WEBHOOK_URL = url
    try:
        discord._post({"embeds": [{"description": text[:4000], "color": color}]})
    finally:
        cfg.DISCORD_WEBHOOK_URL = old


def alerts(state) -> list[str]:
    lim = C.get("alert_minutes", 45)
    msgs = []
    late = [it for it in state["items"].values() if it["status"] in ("antre", "gagal")
            and not it.get("alerted") and not it.get("backfill") and age_min(it) >= lim
            and now_wib() - parse_dt(it["first_seen"]) >= timedelta(minutes=9)]   # minimal sudah dicoba ulang sekali
    by_tk = {}
    for it in late:
        by_tk.setdefault(it["ticker"], []).append(it)
        it["alerted"] = True
    for tk, items in sorted(by_tk.items()):
        lines = [f"• {LABEL[i['kind']]}{(' ' + i['period']) if i.get('period') else ''}: `{i['orig']}` "
                 f"({round(age_min(i))} menit, {i.get('last_error') or 'belum tercoba'})" for i in items[:10]]
        msgs.append(f"⚠️ **{tk}**: {len(items)} file belum masuk Inbox lewat {lim} menit.\n" + "\n".join(lines) +
                    f"\nUnggah manual ke `Inbox/{tk}/` bila mendesak.")
    since = parse_dt(state.get("blocked_since"))
    if since and not state.get("blocked_alerted") and (now_wib() - since).total_seconds() / 60 >= lim:
        state["blocked_alerted"] = True
        msgs.append(f"⛔ Scraper tidak bisa membaca daftar IDX sejak {since:%H:%M} WIB (diblokir Cloudflare). "
                    f"File baru mungkin belum terdeteksi; unggah manual ke `Inbox` bila mendesak. "
                    f"Bot terus mencoba dan pindah ke server GitHub baru otomatis.")
    return msgs


def build_sheet(st, state, hist) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor=cfg.SETTINGS.get("theme", {}).get("header", "C00000"))

    def sheet(ws, cols, rows):
        ws.append(cols)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for r in rows:
            ws.append([r.get(k, "") for k in cols])
        for i, col in enumerate(cols, 1):
            w = max([len(str(col))] + [len(str(r.get(col, ""))) for r in rows[-300:]]) + 2
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(w, 60)
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Status Emiten"
    em = emiten_status(state)
    sheet(ws, ["kode", "status", "selesai", "total", "gagal"],
          [{"kode": k, **v} for k, v in sorted(em.items())])
    sheet(wb.create_sheet("Riwayat Run"),
          ["waktu", "mode", "tahap", "cloudflare", "ditemukan", "diunduh", "tertunda", "gagal", "isi_mundur_file",
           "isi_mundur_cek", "durasi_detik", "kuota_tahap3", "catatan"], list(reversed(hist["runs"][-2000:])))
    sheet(wb.create_sheet("Riwayat File"),
          ["masuk_inbox", "terbit", "menit_sejak_terbit", "kode", "jenis", "periode", "nama_file", "tahap",
           "ukuran_kb", "isi_mundur", "tujuan", "sha256"], list(reversed(hist["files"][-3000:])))
    queue = [{"kode": i["ticker"], "jenis": LABEL[i["kind"]], "file": i["orig"], "terbit": i.get("published") or "",
              "menit": round(age_min(i)), "percobaan": i["attempts"], "status": i["status"],
              "galat": i.get("last_error", "")} for i in state["items"].values() if i["status"] in ("antre", "gagal")]
    sheet(wb.create_sheet("Antrean"), ["kode", "jenis", "file", "terbit", "menit", "percobaan", "status", "galat"],
          queue)
    if B.get("enabled"):
        b = backfill_summary(state)
        per = {}
        for i in state["items"].values():
            if i.get("backfill"):
                r = per.setdefault((i["ticker"], LABEL[i["kind"]]), {"kode": i["ticker"], "jenis": LABEL[i["kind"]],
                                                                      "masuk": 0, "antre": 0, "gagal": 0})
                r["masuk" if i["status"] == "selesai" else ("gagal" if i["status"] == "gagal" else "antre")] += 1
        ws2 = wb.create_sheet("Isi Mundur")
        ws2.append([f"Isi mundur {B.get('years', 5)} tahun · mulai {b['mulai'][:16]} · tugas selesai "
                    f"{b['selesai_tugas']} · sisa {b['sisa_tugas']} · file masuk {b['file_masuk']} · antre {b['file_antre']}"])
        ws2.append([])
        rows = [per[k] for k in sorted(per)]
        cols = ["kode", "jenis", "masuk", "antre", "gagal"]
        ws2.append(cols)
        for c in ws2[3]:
            c.font, c.fill = head, fill
        for r in rows:
            ws2.append([r[k] for k in cols])
    path = cfg.WORK_DIR / "progres_scraper.xlsx"
    wb.save(path)
    return st.publish_sheet(path, st.folder(F["system"]), C.get("sheet_name", "Progres Scraper IDX"), public=False)


def progress_text(run: dict, state, em: dict) -> str:
    cf = {"lolos": "✅ lolos", "diblokir": "⛔ diblokir", "sebagian": "⚠️ sebagian"}.get(run["cloudflare"],
                                                                                      run["cloudflare"])
    lines = [f"🔄 **Scraper IDX** · {run['waktu'][11:16]} WIB · putaran #{state['runs']}",
             f"Cloudflare: {cf} · {run['tahap'] or '-'}",
             f"Ditemukan baru: {run['ditemukan']} · Diunduh: {run['diunduh']} · Tertunda: {run['tertunda']} · "
             f"Gagal: {run['gagal']}",
             f"Kuota Tahap 3 hari ini: {run['kuota_tahap3']}"]
    if B.get("enabled"):
        b = backfill_summary(state)
        lines.append(f"Isi mundur {B.get('years', 5)} thn: +{run.get('isi_mundur_file', 0)} file putaran ini · "
                     f"total {b['file_masuk']} file · tugas {b['selesai_tugas']} selesai, {b['sisa_tugas']} sisa")
    if em:
        lines.append("Status emiten (3 hari): " + ", ".join(f"{k} {v['status']} ({v['selesai']}/{v['total']})"
                                                            for k, v in sorted(em.items())[:25]))
    if run["catatan"]:
        lines.append(f"Catatan: {run['catatan'][:500]}")
    if state.get("sheet_url"):
        lines.append(f"[Spreadsheet progres]({state['sheet_url']})")
    return "\n".join(lines)


# ------------------------------------------------------------------ satu putaran
def cycle(st, fx, wl) -> dict:
    from bot1_collector.idx_fetch import Blocked, TIER_NAME
    t0 = time.monotonic()
    state, hist = load(st)
    state["runs"] += 1
    today = now_wib().strftime("%Y-%m-%d")
    if state["api_used"].get("date") != today:
        state["api_used"] = {"date": today, "n": 0}

    def budget():
        if state["api_used"]["n"] >= C.get("tahap3_daily_limit", 40):
            return False
        state["api_used"]["n"] += 1
        return True

    fx.api_budget = budget
    fx.new_cycle()
    new, priority, notes = [], set(), []
    discovery_ok = True
    try:
        discover_announcements(fx, wl, state, new, priority)
    except Blocked:
        discovery_ok = False
    except Exception as e:
        notes.append(f"pengumuman: {str(e)[:150]}")
    try:
        if not fx.blocked:
            discover_fs(fx, st, wl, state, new, priority)
    except Blocked:
        discovery_ok = False
    except Exception as e:
        notes.append(f"laporan keuangan: {str(e)[:150]}")
    if not discovery_ok and state["blocked_streak"] + 1 >= 2 and fx.api:   # diblokir 2 putaran: cari lewat Tahap 3
        try:
            params = {"kodeEmiten": "", "emitenType": "*", "indexFrom": 0,
                      "pageSize": C.get("announcement_page_size", 100),
                      "dateFrom": (now_wib() - timedelta(days=1)).strftime("%Y%m%d"),
                      "dateTo": now_wib().strftime("%Y%m%d"), "lang": "id", "keyword": ""}
            data, _ = fx.get(f"{C['announcement_api']}?{urlencode(params)}", allow_api=True)
            discover_announcements(_Cached(data), wl, state, new, priority)
            discovery_ok = True
        except Exception as e:
            notes.append(f"Tahap 3 (pencarian): {str(e)[:150]}")

    bf_calls = 0
    if discovery_ok and not fx.blocked and B.get("enabled"):
        try:
            bf_calls = discover_backfill(fx, st, wl, state, [])
        except Blocked:
            notes.append("isi mundur ditunda (diblokir)")
        except Exception as e:
            notes.append(f"isi mundur: {str(e)[:150]}")

    if discovery_ok:
        state["blocked_streak"] = 0
        state["blocked_since"] = None
        state["blocked_alerted"] = False
    else:
        state["blocked_streak"] += 1
        state["blocked_since"] = state["blocked_since"] or iso(now_wib())

    stats = download_pending(fx, st, state, hist, wl, blocked_now=not discovery_ok)
    used = sorted(fx.used)
    run = {"waktu": iso(now_wib()), "mode": C.get("mode", "tes"),
           "tahap": ", ".join(TIER_NAME[t] for t in used),
           "cloudflare": "lolos" if discovery_ok and 1 in used and not fx.failed else
                         ("diblokir" if not discovery_ok else "sebagian"),
           "ditemukan": len(new), "diunduh": stats["diunduh"], "tertunda": stats["tertunda"],
           "gagal": stats["gagal"], "durasi_detik": round(time.monotonic() - t0),
           "kuota_tahap3": f"{state['api_used']['n']}/{C.get('tahap3_daily_limit', 40)}",
           "isi_mundur_file": stats["isi_mundur"], "isi_mundur_cek": bf_calls,
           "catatan": "; ".join(notes + fx.notes)}
    hist["runs"] = (hist["runs"] + [run])[-3000:]
    hist["files"] = hist["files"][-5000:]
    cut = now_wib() - timedelta(days=30)                      # buang catatan lama
    state["items"] = {u: i for u, i in state["items"].items()
                      if i["status"] == "antre" or (parse_dt(i["first_seen"]) or cut) >= cut}

    msgs = alerts(state)
    try:
        state["sheet_url"] = build_sheet(st, state, hist) or state.get("sheet_url", "")
    except Exception as e:
        log.warning("Spreadsheet progres gagal diperbarui: %s", e)
    st.write_json(F["system"], STATE, state)
    st.write_json(F["system"], HISTORY, hist)

    em = emiten_status(state)
    if C.get("mode", "tes") == "tes":
        post(progress_text(run, state, em), "info" if discovery_ok else "warn")
    elif stats["diunduh"]:
        got = {}
        for it in state["items"].values():
            if it.get("done_at") and not it.get("backfill") and parse_dt(it["done_at"]) >= now_wib() - timedelta(seconds=run["durasi_detik"] + 60):
                got.setdefault(it["ticker"], []).append(LABEL[it["kind"]])
        post("📥 Dokumen baru dari IDX masuk Inbox: " + "; ".join(
            f"**{k}** ({', '.join(sorted(set(v)))}) – {em.get(k, {}).get('status', '')}" for k, v in sorted(got.items())),
            "ok")
    for m in msgs:
        post(m, "warn")
    log.info("Putaran selesai: %s", run)
    return run | {"blocked_streak": state["blocked_streak"]}


class _Cached:
    """Fetcher palsu yang mengembalikan satu respons (hasil pencarian lewat Tahap 3) agar tidak dobel kuota."""

    def __init__(self, data):
        self.data, self.done = data, False

    def get(self, url, binary=False, allow_api=False):
        if self.done:
            return b'{"Replies": []}', 3
        self.done = True
        return self.data, 3


# ------------------------------------------------------------------ jadwal di dalam job
def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def in_window(d: datetime) -> bool:
    m = d.hour * 60 + d.minute
    return _hm(C.get("window_start", "07:00")) <= m <= _hm(C.get("window_end", "17:30"))


def next_slot(d: datetime) -> datetime:
    step, off = int(C.get("interval_minutes", 10)), int(C.get("minute_offset", 3)) % int(C.get("interval_minutes", 10))
    base = d.replace(second=0, microsecond=0)
    for k in range(1, step + 2):
        t = base + timedelta(minutes=k)
        if t.minute % step == off:
            return t
    return base + timedelta(minutes=step)


def minutes_to_window(d: datetime) -> float:
    if in_window(d):
        return 0
    start = d.replace(hour=_hm(C["window_start"]) // 60, minute=_hm(C["window_start"]) % 60, second=0, microsecond=0)
    if start <= d:
        start += timedelta(days=1)
    return (start - d).total_seconds() / 60


def loop(max_minutes: int = 330) -> int:
    from core.storage import get_storage
    from core.sysfiles import watchlist
    from bot1_collector.idx_fetch import Fetcher
    st, t0 = get_storage(), time.monotonic()
    fx = Fetcher(lambda: False)
    try:
        while True:
            d = now_wib()
            if in_window(d):
                try:
                    run = cycle(st, fx, watchlist())
                    if run["blocked_streak"] >= C.get("restart_after_blocked", 3) and time.monotonic() - t0 > 900:
                        log.warning("Diblokir %s putaran berturut-turut: mulai ulang di server baru.", run["blocked_streak"])
                        return EXIT_NEW_IP
                except Exception:
                    log.exception("Putaran gagal (dicoba lagi di putaran berikutnya)")
            nxt = next_slot(now_wib())
            if not in_window(nxt) and minutes_to_window(nxt) > 60:
                log.info("Di luar jam kerja; job berhenti (dihidupkan lagi oleh jadwal per jam).")
                return EXIT_OFF_HOURS
            if (time.monotonic() - t0) / 60 + (nxt - now_wib()).total_seconds() / 60 >= max_minutes:
                return EXIT_CHAIN
            time.sleep(max(1.0, (nxt - now_wib()).total_seconds()))
    finally:
        fx.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not C.get("enabled", False):
        log.info("idx_scraper.enabled = false; tidak ada yang dijalankan.")
        return EXIT_OFF_HOURS
    if len(sys.argv) > 1 and sys.argv[1] == "once":
        from core.storage import get_storage
        from core.sysfiles import watchlist
        from bot1_collector.idx_fetch import Fetcher
        fx = Fetcher(lambda: False)
        try:
            cycle(get_storage(), fx, watchlist())
        finally:
            fx.close()
        return 0
    return loop()


if __name__ == "__main__":
    sys.exit(main())
