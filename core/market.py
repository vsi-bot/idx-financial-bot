"""Data pasar (harga penutupan & jumlah saham tercatat) dari folder Drive milik pengguna: HANYA DIBACA.

Sumber: file harian IDX `GetStockSummary-YYYYMMDD.json` di folder yang ID-nya ada di GitHub Secret
MARKET_FOLDER_ID. Modul ini hanya memakai `list` dan `download` pada folder itu: tidak pernah mengunggah,
memindah, mengganti nama, atau menghapus apa pun di sana.

Hasil diringkas ke cache `_Sistem/harga_saham.json` (milik bot) agar tiap file harian cukup diunduh sekali:
{"files": [nama file yang sudah dibaca], "px": {"AADI": {"2026-12-07": [close, listed_shares]}}}

PBV = Harga penutupan / BVPS ; BVPS = Ekuitas yang diatribusikan ke pemilik entitas induk / Jumlah saham tercatat.
Ekuitas diambil dari laporan TERBARU yang sudah dipublikasikan pada tanggal harga itu (tanggal surat pernyataan
direksi / tanggal laporan review), sehingga tidak melihat ke depan. Laporan dalam USD dikonversi dengan kurs yang
dicantumkan di laporan keuangan itu sendiri; bila tidak ada, kurs JISDOR Bank Indonesia pada tanggal harga
(dengan catatan kaki). Bila keduanya tidak ada, PBV = n.a. (tidak dikarang).
"""
import json
import logging
import os
import re

from core import config as cfg

log = logging.getLogger(__name__)
CACHE = "harga_saham.json"
NAME_RE = re.compile(r"GetStockSummary-(\d{8})\.json$", re.I)


class _ReadOnly:
    """Pembungkus penyimpanan yang hanya mengizinkan list & download (pengaman folder sumber pengguna)."""

    def __init__(self, st):
        self._st = st

    def list(self, folder_id):
        return self._st.list(folder_id)

    def download(self, file_id, local):
        return self._st.download(file_id, local)


def sync(st, tickers: list[str]) -> dict:
    """Baca file harian baru dari folder sumber (read-only) dan perbarui cache bot. Mengembalikan cache."""
    folder_id = os.environ.get("MARKET_FOLDER_ID", "").strip()
    m = re.search(r"folders/([A-Za-z0-9_-]{20,})", folder_id) or re.search(r"([A-Za-z0-9_-]{25,})", folder_id)
    folder_id = m.group(1) if m else folder_id          # boleh diisi ID atau link folder lengkap
    cache = st.read_json(cfg.FOLDERS["system"], CACHE, default={"files": [], "px": {}}) or {"files": [], "px": {}}
    if not folder_id:
        log.info("MARKET_FOLDER_ID belum diisi: PBV dilewati.")
        return cache
    src = _ReadOnly(st)
    try:
        files = [f for f in src.list(folder_id) if not f.get("is_folder") and NAME_RE.search(f["name"])]
    except Exception as e:
        log.warning("Folder data pasar tidak bisa dibaca (%s): PBV memakai cache lama.", e)
        return cache
    done = set(cache.get("files", []))
    want = {t.upper() for t in tickers}
    new = sorted([f for f in files if f["name"] not in done], key=lambda f: f["name"])
    for f in new[-int(cfg.SETTINGS.get("market", {}).get("max_new_files_per_run", 60)):]:
        local = cfg.WORK_DIR / f"mkt_{f['name']}"
        try:
            src.download(f["id"], local)
            rows = json.loads(local.read_text(encoding="utf-8")).get("data", [])
        except Exception as e:
            log.warning("File data pasar %s gagal dibaca: %s", f["name"], e)
            continue
        day = NAME_RE.search(f["name"]).group(1)
        day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        for r in rows:
            code = str(r.get("StockCode", "")).upper()
            if code in want and r.get("Close") and r.get("ListedShares"):
                cache["px"].setdefault(code, {})[day] = [float(r["Close"]), float(r["ListedShares"])]
        cache["files"].append(f["name"])
        try:
            local.unlink()
        except OSError:
            pass
    before = len(cache.get("jisdor", {}))
    from datetime import date
    today = date.today().isoformat()
    if cache.get("jisdor_checked") != today and new:   # paling banyak sekali sehari, saat ada harga baru
        fetch_jisdor(cache)
        cache["jisdor_checked"] = today
    if new or len(cache.get("jisdor", {})) != before:
        st.write_json(cfg.FOLDERS["system"], CACHE, cache)
        log.info("Data pasar: %d file harian baru dibaca (read-only).", len(new))
    return cache


def load_cache(st) -> dict:
    """Cache harga lama (folder MARKET_FOLDER_ID) digabung dengan Data Stock Information (collector):
    harga & saham tercatat terbaru dan kurs JISDOR dari collector melengkapi/menimpa yang lama."""
    cache = st.read_json(cfg.FOLDERS["system"], CACHE, default={"files": [], "px": {}}) or {"files": [], "px": {}}
    try:
        from core import stockdata
        sd = stockdata.load(st)
        for code, days in (sd.get("px") or {}).items():
            tgt = cache["px"].setdefault(code, {})
            for d, v in days.items():
                shares = v[1] or (tgt.get(d) or [None, None])[1]
                if shares is None:                      # saham tercatat belum ada: pakai nilai terakhir yang diketahui
                    prev = [x[1] for k, x in sorted(tgt.items()) if k < d and x[1]]
                    shares = prev[-1] if prev else None
                if shares:
                    tgt[d] = [v[0], shares]
        if sd.get("jisdor"):
            cache.setdefault("jisdor", {}).update(sd["jisdor"])
    except Exception as e:  # pragma: no cover
        log.info("Data Stock Information tidak digabung: %s", e)
    return cache


def normalize_fx(v):
    """Kurs Rp per USD dari Excel IDX kadang ditulis dalam ribuan (17,998 = Rp17.998) atau terbalik
    (0,016993 = USD per Rp1.000). Disesuaikan ke kisaran wajar 8.000-30.000; di luar itu None (pakai JISDOR)."""
    if not v or v <= 0:
        return None
    for f in (1, 1000, 1e6, 1e3 / v if v < 1 else None):
        if f is None:
            continue
        x = v * f if f >= 1 else f
        if 8000 <= x <= 30000:
            return x
    inv = 1 / v
    for f in (1, 1000, 1e6):
        if 8000 <= inv * f <= 30000:
            return inv * f
    return None


def _available_period(store, day: str):
    """Laporan terbaru yang sudah dipublikasikan pada `day` (tanggal rilis <= day)."""
    best = None
    for pk, e in store.get("periods", {}).items():
        rel = e.get("release_date")
        if not rel:                               # tanggal rilis tidak tercatat: anggap terbit pada batas waktu OJK
            try:                                  # (kuartalan 1 bulan, tahunan teraudit 3 bulan setelah akhir periode)
                from datetime import timedelta
                from core.periods import Period
                pp = Period.parse_key(pk)
                rel = (pp.end_date + timedelta(days=90 if pp.idx == 3 else 30)).isoformat()
            except Exception:
                rel = None
        eq = (e.get("cur") or {}).get("bs_equity_parent") or (e.get("cur") or {}).get("bs_equity")
        if not rel or rel > day or not eq:
            continue
        if best is None or pk > best[0]:
            best = (pk, e, eq)
    return best


def pbv_on(store, day: str, close: float, shares: float, jisdor: dict | None = None) -> dict:
    """PBV pada satu tanggal harga. Mengembalikan komponen rumus agar bisa ditelusuri di spreadsheet."""
    out = {"date": day, "close": close, "shares": shares, "period": None, "equity": None, "fx": None,
           "bvps": None, "pbv": None, "reason": None}
    av = _available_period(store, day)
    if not av:
        out["reason"] = "belum ada laporan yang terbit pada tanggal ini"
        return out
    pk, e, eq = av
    out["period"], out["equity"] = pk, eq
    fx, src = 1.0, None
    if (store.get("currency") or "IDR") != "IDR":
        fx, src = normalize_fx(e.get("fx")), "laporan keuangan"
        if not fx:                                   # laporan tidak mencantumkan kurs -> JISDOR BI di tanggal harga
            jd = jisdor_on(day, jisdor)
            if jd:
                fx, src = jd[1], f"JISDOR {jd[0]}"
        if not fx:
            out["reason"] = "kurs tidak tersedia (laporan & JISDOR)"
            return out
    out["fx"], out["fx_source"] = fx, src
    bvps = eq * fx / shares if shares else None
    out["bvps"] = bvps
    out["pbv"] = close / bvps if bvps and bvps > 0 else None
    if out["pbv"] is None:
        out["reason"] = "ekuitas negatif / nol"
    return out


def attach(store, cache: dict) -> None:
    """Simpan riwayat harga & PBV terkini ke gudang data emiten (dipakai tabel & sheet Historis PBV)."""
    px = (cache.get("px") or {}).get(store["ticker"].upper()) or {}
    if not px:
        store.pop("market", None)
        return
    jd = cache.get("jisdor") or {}
    hist = [pbv_on(store, d, v[0], v[1], jd) for d, v in sorted(px.items())]
    store["market"] = {"latest": hist[-1], "hist": hist}


FX_PATTERNS = [
    re.compile(r"(?:AS\$|US\$|USD)\s?1\s*(?:=|adalah|setara dengan|equivalent to)?\s*Rp\s?([\d.,]{5,9})", re.I),
    re.compile(r"Rp\s?([\d.,]{5,9})\s*(?:per|untuk|/|for)\s*(?:AS\$|US\$|USD|Dolar AS|US Dollar)\s?1?\b", re.I),
    re.compile(r"Rp\s?([\d.,]{5,9})\s*(?:\(nilai penuh\)|\(full amount\))?\s*(?:per|untuk|/)\s*(?:AS\$|US\$)\s?1", re.I),
]


def fx_from_pdf(pdf_path, max_pages: int = 200):
    """Kurs Rupiah per 1 USD yang DICANTUMKAN di laporan keuangan (catatan kebijakan akuntansi / mata uang asing).
    Hanya dipakai bila nilainya wajar (10.000 - 25.000). Tidak ditemukan = None (PBV n.a.)."""
    try:
        import pdfplumber
        with pdfplumber.open(str(pdf_path)) as pdf:
            for page in pdf.pages[:max_pages]:
                t = page.extract_text() or ""
                if "Rp" not in t:
                    continue
                for rx in FX_PATTERNS:
                    for m in rx.finditer(t):
                        raw = m.group(1).strip(".,")
                        v = float(raw.replace(".", "").replace(",", "")) if re.fullmatch(r"\d{1,2}[.,]\d{3}", raw) \
                            else None
                        if v and 10000 <= v <= 25000:
                            return v
    except Exception as e:  # pragma: no cover
        log.info("Kurs dari PDF tidak terbaca: %s", e)
    return None


# ------------------------------------------------------------------ JISDOR (kurs referensi Bank Indonesia)
JISDOR_URL = "https://www.bi.go.id/en/statistik/informasi-kurs/jisdor/default.aspx"
_MON = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                    "september", "october", "november", "december"], 1)}
_ROW = re.compile(r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|"
                  r"December)\s+(\d{4}).{0,200}?Rp\s?([\d,]+(?:\.\d+)?)", re.S | re.I)


def parse_jisdor(html: str) -> dict:
    """Tabel JISDOR di situs BI -> {"2026-12-07": 18404.0, ...}."""
    out = {}
    text = re.sub(r"<[^>]+>", " ", html)
    for d, mon, y, v in _ROW.findall(text):
        val = float(v.replace(",", ""))
        if 5000 <= val <= 50000:
            out[f"{y}-{_MON[mon.lower()]:02d}-{int(d):02d}"] = val
    return out


def fetch_jisdor(cache: dict) -> dict:
    """Ambil kurs JISDOR terbaru dari situs BI dan simpan ke cache bot (tidak menebak bila gagal)."""
    try:
        import requests
        r = requests.get(JISDOR_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        got = parse_jisdor(r.text) if r.ok else {}
        if got:
            cache.setdefault("jisdor", {}).update(got)
    except Exception as e:
        log.info("JISDOR tidak bisa diambil: %s", e)
    return cache


def jisdor_on(day: str, jisdor: dict | None):
    """Kurs JISDOR pada `day`, atau hari bursa terakhir sebelumnya. (tanggal, kurs) atau None."""
    if not jisdor:
        return None
    ds = [d for d in jisdor if d <= day]
    if not ds:
        return None
    d = max(ds)
    return d, jisdor[d]
