"""Data Stock Information dari folder `_Sistem/Data Stock Information` (diisi repo market-data-collector).

Hanya dibaca. Diringkas ke cache bot `_Sistem/data_saham.json` supaya tiap file cukup diunduh sekali
(file yang isinya berubah, mis. harga dari cadangan Bot A lalu diganti data lengkap, dibaca ulang lewat md5):

  px[KODE][YYYY-MM-DD]  = [close, saham_tercatat atau null, value]
  idx[KODE_INDEKS][tgl] = close            (COMPOSITE = IHSG)
  jisdor[tgl]           = kurs USD/IDR
  own[KODE]             = {tanggal, holders: [[nama, persen], ...]}
  ff[KODE]              = {tanggal, free_float, pemegang, treasuri}
  profil[KODE]          = {nama, sektor, sub_sektor, bidang_usaha, bidang_usaha_en}
  aksi[KODE]            = [{jenis, tanggal, lama, baru}]
  logo[KODE]            = file_id KODE.png

Semua angka di laporan berasal dari sini atau dari laporan keuangan; yang tidak tersedia dikosongkan (tidak dikarang).
"""
import csv
import io
import logging
import re
from datetime import date, timedelta

from core import config as cfg

log = logging.getLogger(__name__)
CACHE = "data_saham.json"
ROOT = "Data Stock Information"
SUB = {"harga": "Harga Harian", "kurs": "Kurs", "pemilik": "Pemegang Saham", "profil": "Profil Emiten",
       "aksi": "Aksi Korporasi", "logo": "Logo Emiten"}
MAX_FILES = int((cfg.SETTINGS.get("stockdata") or {}).get("max_files_per_run", 40))
DAY_RE = re.compile(r"^(saham|indeks)_(\d{4}-\d{2}-\d{2})\.csv$")
MON_RE = re.compile(r"^(kepemilikan|free_float)_(\d{4}-\d{2})\.csv$")


def _empty():
    return {"files": {}, "px": {}, "idx": {}, "jisdor": {}, "own": {}, "ff": {}, "profil": {}, "aksi": {}, "logo": {}}


def load(st) -> dict:
    c = st.read_json(cfg.FOLDERS["system"], CACHE, default=None) or {}
    base = _empty()
    base.update(c)
    return base


def _f(v):
    try:
        return float(str(v).replace(",", "")) if str(v).strip() not in ("", "-", "None", "null") else None
    except ValueError:
        return None


def _rows(st, f) -> list[dict]:
    local = cfg.WORK_DIR / f"sd_{re.sub(r'[^A-Za-z0-9._-]', '_', f['name'])}"
    st.download(f["id"], local)
    text = local.read_text(encoding="utf-8-sig", errors="replace")
    try:
        local.unlink()
    except OSError:
        pass
    return list(csv.DictReader(io.StringIO(text)))


def _changed(cache, f) -> bool:
    key = f.get("md5") or f.get("size") or f["id"]
    return cache["files"].get(f["name"]) != key


def _mark(cache, f):
    cache["files"][f["name"]] = f.get("md5") or f.get("size") or f["id"]


def sync(st, tickers) -> dict:
    """Baca file baru/berubah dari folder collector (read-only) dan perbarui cache bot."""
    cache = load(st)
    want = {t.upper() for t in tickers}
    base = f"{cfg.FOLDERS['system']}/{ROOT}"
    try:
        root = st.folder(base, create=False)
    except Exception as e:
        log.info("Folder %s tidak terbaca: %s", base, e)
        return cache
    if not root:
        return cache
    budget = MAX_FILES
    dirty = False

    def listdir(name):
        fid = st.folder(f"{base}/{SUB[name]}", create=False)
        return [f for f in st.list(fid) if not f.get("is_folder")] if fid else []

    # harga & indeks harian: terbaru dulu supaya harga hari ini cepat tersedia, sisanya diisi mundur
    try:
        files = sorted([f for f in listdir("harga") if DAY_RE.match(f["name"]) and _changed(cache, f)],
                       key=lambda f: DAY_RE.match(f["name"]).group(2), reverse=True)
        for f in files[:budget]:
            kind, day = DAY_RE.match(f["name"]).groups()
            try:
                rows = _rows(st, f)
            except Exception as e:
                log.warning("%s gagal dibaca: %s", f["name"], e)
                continue
            for r in rows:
                if kind == "saham":
                    code = (r.get("kode") or "").upper()
                    close = _f(r.get("close"))
                    if code in want and close:
                        cache["px"].setdefault(code, {})[day] = [close, _f(r.get("saham_tercatat")), _f(r.get("value"))]
                else:
                    code = (r.get("kode_indeks") or "").upper()
                    close = _f(r.get("close"))
                    if code and close:
                        cache["idx"].setdefault(code, {})[day] = close
            _mark(cache, f)
            dirty = True
        budget -= min(budget, len(files))
    except Exception as e:
        log.warning("Harga harian dilewati: %s", e)

    # kurs JISDOR (satu file riwayat)
    try:
        for f in listdir("kurs"):
            if f["name"] == "jisdor.csv" and _changed(cache, f):
                cache["jisdor"] = {r["tanggal"]: _f(r["kurs"]) for r in _rows(st, f)
                                   if (r.get("mata_uang") or "USD").upper() == "USD" and _f(r.get("kurs"))}
                _mark(cache, f)
                dirty = True
    except Exception as e:
        log.warning("JISDOR dilewati: %s", e)

    # kepemilikan & free float: hanya file bulan terbaru
    try:
        files = [f for f in listdir("pemilik") if MON_RE.match(f["name"])]
        for kind in ("kepemilikan", "free_float"):
            mine = sorted([f for f in files if f["name"].startswith(kind + "_")], key=lambda f: f["name"])
            if not mine or not _changed(cache, mine[-1]):
                continue
            f = mine[-1]
            rows = _rows(st, f)
            if kind == "kepemilikan":
                own = {}
                for r in rows:
                    code = (r.get("kode") or "").upper()
                    pct = _f(r.get("persen"))
                    if code in want and pct is not None:
                        o = own.setdefault(code, {"tanggal": r.get("tanggal_data"), "holders": []})
                        o["holders"].append([r.get("pemegang", "").strip(), pct, _f(r.get("jumlah_saham"))])
                for o in own.values():
                    o["holders"].sort(key=lambda h: -h[1])
                cache["own"] = own
            else:
                cache["ff"] = {(r.get("kode") or "").upper(): {
                    "tanggal": r.get("tanggal_data"), "free_float": _f(r.get("free_float_persen")),
                    "pemegang": _f(r.get("jumlah_pemegang_saham")), "treasuri": _f(r.get("saham_treasuri"))}
                    for r in rows if (r.get("kode") or "").upper() in want}
            _mark(cache, f)
            dirty = True
    except Exception as e:
        log.warning("Data kepemilikan dilewati: %s", e)

    # profil & aksi korporasi
    for sub, fname in (("profil", "profil_emiten.csv"), ("aksi", "aksi_korporasi.csv")):
        try:
            for f in listdir(sub):
                if f["name"] != fname or not _changed(cache, f):
                    continue
                rows = _rows(st, f)
                if sub == "profil":
                    cache["profil"] = {(r.get("kode") or "").upper(): {k: (r.get(k) or "").strip() for k in
                                       ("nama", "sektor", "sub_sektor", "bidang_usaha", "bidang_usaha_en")}
                                       for r in rows if (r.get("kode") or "").upper() in want}
                else:
                    ak = {}
                    for r in rows:
                        code = (r.get("kode") or "").upper()
                        if code in want and r.get("tanggal_efektif"):
                            ak.setdefault(code, []).append({"jenis": (r.get("jenis") or "").strip(),
                                                            "tanggal": r["tanggal_efektif"][:10],
                                                            "lama": _f(r.get("rasio_lama")),
                                                            "baru": _f(r.get("rasio_baru"))})
                    cache["aksi"] = ak
                _mark(cache, f)
                dirty = True
        except Exception as e:
            log.warning("%s dilewati: %s", fname, e)

    # logo: cukup daftar file KODE.png (diunduh saat laporan dibuat)
    try:
        logos = {f["name"][:-4].upper(): f["id"] for f in listdir("logo")
                 if re.fullmatch(r"[A-Za-z]{4}\.png", f["name"])}
        if logos != cache.get("logo"):
            cache["logo"] = logos
            dirty = True
    except Exception as e:
        log.warning("Logo dilewati: %s", e)

    if dirty:
        st.write_json(cfg.FOLDERS["system"], CACHE, cache)
        log.info("Data Stock Information diperbarui (%d emiten berharga, %d hari IHSG).",
                 len(cache["px"]), len((cache["idx"] or {}).get("COMPOSITE", {})))
    return cache


# ------------------------------------------------------------------ perhitungan
def adjusted(code: str, cache: dict) -> dict:
    """Riwayat harga penutupan yang sudah disesuaikan stock split / reverse split (harga lama dibagi rasio)."""
    px = {d: v[0] for d, v in (cache["px"].get(code) or {}).items() if v and v[0]}
    for a in cache["aksi"].get(code, []):
        if a["jenis"] in ("stock_split", "reverse_split") and a["lama"] and a["baru"]:
            factor = a["baru"] / a["lama"]          # 1 -> 5: harga lama dibagi 5
            for d in px:
                if d < a["tanggal"]:
                    px[d] = px[d] / factor
    return px


def _coverage_ok(days: list, start: str, end: str, min_ratio=0.9) -> bool:
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    bdays = sum(1 for i in range((d1 - d0).days + 1) if (d0 + timedelta(i)).weekday() < 5)
    return bool(bdays) and len([d for d in days if start <= d <= end]) >= 0.85 * bdays   # ±libur bursa


def shares(code: str, cache: dict, market_cache: dict | None = None):
    """Saham beredar = saham tercatat (data harian terbaru) − saham treasuri (bila ada). (lembar, sumber)."""
    px = cache["px"].get(code) or {}
    listed = next((v[1] for d, v in sorted(px.items(), reverse=True) if v[1]), None)
    src = "Ringkasan Saham IDX"
    if not listed and market_cache:
        old = (market_cache.get("px") or {}).get(code) or {}
        listed = next((v[1] for d, v in sorted(old.items(), reverse=True) if v[1]), None)
    if not listed:
        return None, None
    tr = (cache["ff"].get(code) or {}).get("treasuri")
    return (listed - tr if tr else listed), src


def ttm_profit(store: dict):
    """Laba bersih atribusi induk 12 bulan terakhir dari laporan terbaru. None bila data kurang."""
    from core.periods import Period
    keys = sorted(store.get("periods", {}))
    if not keys:
        return None, None
    P = Period.parse_key(keys[-1])
    cur = (store["periods"][P.key]["cur"] or {}).get("net_profit")
    if cur is None:
        return None, None
    if P.idx == 3:
        return cur, P
    fy = store["periods"].get(Period(P.year - 1, 3).key)
    fy_np = (fy or {}).get("cur", {}).get("net_profit") if fy else None
    py = (store["periods"][P.key].get("prior") or {}).get("net_profit")
    if fy_np is None or py is None:
        return None, P
    return cur + fy_np - py, P


def info(store: dict, cache: dict, market_cache: dict | None = None) -> dict:
    """Isi kotak Stock Information. Nilai yang tidak tersedia = None (laporan menyembunyikan barisnya)."""
    from core import market
    code = store["ticker"].upper()
    out = {"kode": code}
    px = dict(cache["px"].get(code) or {})
    for d, v in (((market_cache or {}).get("px") or {}).get(code) or {}).items():
        if d not in px and v and v[0]:                 # hari yang belum ada di collector (mis. harga terbaru)
            px[d] = [v[0], v[1], None]
    if not px:
        return out
    cache = {**cache, "px": {**cache["px"], code: px}}
    day = max(px)
    close = px[day][0]
    out.update(price=close, price_date=day)
    sh, src = shares(code, cache, market_cache)
    if sh:
        out.update(shares=sh, shares_src=src, mcap=close * sh)
        jd = dict(market_cache.get("jisdor") or {}) if market_cache else {}
        jd.update(cache.get("jisdor") or {})
        pb = market.pbv_on(store, day, close, sh, jd)
        out.update(pbv=pb.get("pbv"), bvps=pb.get("bvps"), fx=pb.get("fx"), fx_src=pb.get("fx_source"),
                   pbv_period=pb.get("period"))
        np_ttm, P = ttm_profit(store)
        if np_ttm and np_ttm > 0:
            fx = 1.0
            if (store.get("currency") or "IDR") != "IDR":
                fx = pb.get("fx")
            if fx:
                eps = np_ttm * fx / sh
                out.update(per=close / eps, eps=eps, ttm_period=P.label if P else None)
    adj = adjusted(code, cache)
    start = (date.fromisoformat(day) - timedelta(days=365)).isoformat()
    yr = {d: v for d, v in adj.items() if d >= start}
    if yr and _coverage_ok(list(yr), start, day):
        out.update(low52=min(yr.values()), high52=max(yr.values()))
        ihsg = (cache["idx"] or {}).get("COMPOSITE") or {}
        if _coverage_ok([d for d in ihsg if d >= start], start, day):
            out["chart"] = {"saham": yr, "ihsg": {d: v for d, v in ihsg.items() if d >= start}}
    ff = cache["ff"].get(code)
    if ff and ff.get("free_float") is not None:
        out.update(free_float=ff["free_float"], ff_date=ff.get("tanggal"))
    own = cache["own"].get(code)
    if own and own.get("holders"):
        hs = [[n, p] for n, p, *_ in own["holders"] if p >= 1]
        tot = sum(p for _, p in hs)
        if hs and tot <= 100.5:                   # pengaman: kepemilikan tidak boleh melebihi 100%
            out.update(holders=hs, public=max(0.0, 100 - tot), own_date=own.get("tanggal"))
    prof = cache["profil"].get(code)
    if prof:
        out["profil"] = prof
    if cache["logo"].get(code):
        out["logo_id"] = cache["logo"][code]
    return out
