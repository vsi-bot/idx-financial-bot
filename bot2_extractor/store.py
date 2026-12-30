"""Gudang data per emiten (_Sistem/data/KODE.json) berisi angka hasil ekstraksi semua periode."""
import re

from core import config as cfg
from core.periods import Period
from core.storage import get_storage

DATA_DIR = f"{cfg.FOLDERS['system']}/data"


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def load(ticker: str) -> dict:
    d = get_storage().read_json(DATA_DIR, f"{ticker}.json", None)
    return d or {"ticker": ticker, "periods": {}, "files": {}, "names": {}, "narrated": []}


def save(d: dict) -> None:
    get_storage().write_json(DATA_DIR, f"{d['ticker']}.json", d)


def beda_mata_uang(entry: dict, ref: dict | None, cur: str) -> float | None:
    """Mata uang berbeda dari laporan akhir tahun sebelumnya, padahal total aset pembandingnya sama (mungkin beda satuan):
    mata uang salah tulis. Mengembalikan pengali satuannya, atau None bila memang berganti mata uang / tidak bisa dicek."""
    a, b = (entry.get("prior") or {}).get("bs_total_assets"), ((ref or {}).get("cur") or {}).get("bs_total_assets")
    if not a or not b or not ref.get("currency") or cur == ref["currency"]:
        return None
    return next((f for f in (1.0, 1e3, 1e6, 1e-3, 1e-6) if abs(a / b / f - 1) < 0.03), None)


def align(parsed: dict, ref: dict | None) -> None:
    """Betulkan mata uang (dan satuan) hasil parse yang salah tulis di Excel, memakai laporan akhir tahun sebelumnya."""
    f = beda_mata_uang(parsed, ref, parsed["currency"])
    if f is None:
        return
    parsed["currency"] = ref["currency"]
    if f != 1.0:
        for side in ("cur", "prior"):
            parsed[side] = {k: v / f if isinstance(v, (int, float)) and not k.startswith("_") else v
                            for k, v in parsed[side].items()}
        for rows in (parsed.get("cf_lines") or {}).values():
            for r in rows:
                r.update({s: r[s] / f for s in ("cur", "prior") if r.get(s) is not None})


def akhir_tahun_lalu(periods: dict, key: str) -> dict | None:
    return periods.get(Period(Period.parse_key(key).year - 1, 3).key)


def ingest(d: dict, parsed: dict, segments: dict | None, file_md5: dict) -> None:
    """Simpan hasil ekstraksi satu periode. Komponen disimpan dengan kunci ternormalisasi."""
    if parsed["period"] == max([*d["periods"], parsed["period"]], key=Period.parse_key):     # identitas dari laporan terbaru
        d.update({k: parsed[k] for k in ("name", "currency", "template", "industry", "subsector")})
    entry = {"cur": {}, "prior": {}, "audit": parsed.get("audit", ""), "has_segments": bool(segments)}
    for side in ("cur", "prior"):
        for k, v in parsed[side].items():
            if "::" in k:
                group, name = k.split("::", 1)
                nk = norm(name)
                d["names"].setdefault(nk, name)
                if side == "cur":
                    d["names"][nk] = name
                entry[side][f"{group}::{nk}"] = v
            else:
                entry[side][k] = v
        for seg_name, vals in (segments or {}).get(side, {}).items():
            nk = norm(seg_name)
            if side == "cur" or nk not in d["names"]:
                d["names"][nk] = seg_name
            if side == "cur" and vals.get("name_en"):
                d.setdefault("names_en", {})[nk] = vals["name_en"]
            entry[side][f"seg_rev::{nk}"] = vals["revenue"]
            if vals.get("profit") is not None:
                entry[side][f"seg_profit::{nk}"] = vals["profit"]
    for id_label, en in (parsed.get("names_en") or {}).items():   # label Inggris resmi dari Excel IDX
        if en:
            d.setdefault("names_en", {})[norm(id_label)] = en
    entry["currency"] = parsed["currency"]
    entry["fiscal_ok"] = parsed.get("fiscal_ok", True)
    if parsed.get("diag"):
        entry["diag"] = parsed["diag"]
    for side in ("cur", "prior"):                     # aset produktif bank (untuk estimasi NIM)
        e = entry[side]
        if "bs_loans" in e:
            e["bs_earning_assets"] = e["bs_loans"] + (e.get("bs_ea_other") or 0)
    old = d["periods"].get(parsed["period"], {})
    if old.get("presentation"):
        entry["presentation"] = old["presentation"]
    d["periods"][parsed["period"]] = entry
    d["files"][parsed["period"]] = file_md5
