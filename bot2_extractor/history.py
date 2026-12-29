"""Data riwayat (sebelum data.start_year) untuk grafik tren dan korelasi indikator.

Hanya Excel IDX yang dibaca (tanpa PDF). Hasil disimpan terpisah di `_Sistem/data_riwayat/KODE.json`, sehingga data
laporan, narasi, dan rilis Discord tidak berubah. Aman diulang: file yang sudah diekstrak dilewati.
"""
import logging
import re

from bot2_extractor import store
from bot2_extractor.idx_excel import parse
from core import config as cfg
from core.periods import Period
from core.storage import get_storage

log = logging.getLogger(__name__)
F = cfg.FOLDERS
HIST_DIR = f"{F['system']}/data_riwayat"
REV = "2026-12b"                 # naikkan bila pemetaan Excel berubah (memicu ekstrak ulang riwayat)


def load(ticker: str) -> dict:
    d = get_storage().read_json(HIST_DIR, f"{ticker}.json", None)
    return d or {"ticker": ticker, "periods": {}, "files": {}, "names": {}}


def folders(st, ticker: str) -> list[tuple[Period, str]]:
    lo, hi = int(cfg.DATA.get("history_from") or cfg.DATA["start_year"]), cfg.DATA["start_year"]
    base = st.folder(f"{F['emiten']}/{ticker}", create=False)
    out = []
    for f in (st.list(base) if base else []):
        m = re.search(r"(1Q|2Q|3Q|FY)(\d{2})$", f["name"])
        if f["is_folder"] and m:
            p = Period.parse_label(m.group(1) + m.group(2))
            if lo <= p.year < hi:
                out.append((p, f["id"]))
    return sorted(out)


def problems(cur: dict) -> list[str]:
    """Pemeriksaan kewajaran; periode bermasalah tetap disimpan tetapi ditandai agar tidak dipakai untuk korelasi."""
    out = []
    rev = cur.get("revenue")
    seg = sum(v for k, v in cur.items() if k.startswith("rev_seg::") and v)
    if cur.get("_revenue_proxy") == 1.0:           # 2 = premi asuransi (TUGU), memang acuannya
        out.append("baris pendapatan tidak ditemukan")
    if rev and seg and abs(seg / rev - 1) > 0.02:
        out.append(f"pendapatan per jenis berbeda {seg / rev - 1:+.1%} dari total")
    ta, tl, eq = (cur.get(k) for k in ("bs_total_assets", "bs_total_liab", "bs_equity"))
    if ta and tl is not None and eq is not None and abs((tl + eq + (cur.get("bs_syirkah") or 0)) / ta - 1) > 0.005:
        out.append("neraca tidak seimbang")
    return out


def run(ticker: str) -> dict:
    """Ekstrak periode riwayat yang belum ada. Mengembalikan {'baru': [...], 'gagal': {...}, 'periode': n}."""
    st = get_storage()
    data = load(ticker)
    new, bad = [], {}
    for p, fid in folders(st, ticker):
        x = next((f for f in st.list(fid) if not f["is_folder"] and f["name"].lower().endswith(".xlsx")
                  and not f["name"].startswith("_lama_")), None)
        if not x:
            continue
        sig = {"xlsx": x.get("md5"), "v": REV}
        if data["files"].get(p.key) == sig:
            continue
        local = cfg.WORK_DIR / f"hist_{ticker}_{p.label}.xlsx"
        try:
            st.download(x["id"], local)
            parsed = parse(local)
            if parsed["period"] != p.key:
                raise ValueError(f"isi file periode {parsed['period']}")
            if parsed["template"] == "unsupported":
                raise ValueError(f"templat {parsed['industry']} belum dipetakan")
        except Exception as e:                   # satu file bermasalah tidak menghentikan emiten lain
            bad[p.label] = str(e)[:150]
            continue
        finally:
            local.unlink(missing_ok=True)
        store.ingest(data, parsed, None, sig)
        warn = problems(parsed["cur"])
        if warn:
            data["periods"][p.key]["perlu_cek"] = warn
        new.append(p.label)
    if new:
        st.folder(HIST_DIR)
        st.write_json(HIST_DIR, f"{ticker}.json", data)
    return {"baru": new, "gagal": bad, "periode": len(data["periods"]),
            "perlu_cek": {k: v["perlu_cek"] for k, v in data["periods"].items() if v.get("perlu_cek")}}


def combined(ticker: str) -> dict:
    """Data laporan + riwayat dalam satu kamus periode (periode data laporan didahulukan). Hanya untuk dibaca."""
    main, hist = store.load(ticker), load(ticker)
    return {**main, "names": {**hist.get("names", {}), **main.get("names", {})},
            "periods": {**hist.get("periods", {}), **main.get("periods", {})}}
