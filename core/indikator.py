"""Data makro dan industri untuk grafik laporan: Database Industri, database ekonomi, dan kurs JISDOR (hanya dibaca).

- Sheet dibaca lewat jembatan Drive (aksi `read_sheet`); lokasinya diatur di settings.yaml bagian `indikator`.
- Diringkas per bulan ke cache bot `_Sistem/data_indikator.json` dan dibaca ulang paling sering tiap `segarkan_jam`.
  Bila Sheet tidak terbaca, cache terakhir dipakai. Tidak ada data = indikator tidak tampil (tidak dikarang).

Bentuk seri: {"bulan": {"2026-09": [rata-rata, jumlah data]}, "akhir": "2026-09-30", "hari": {"2026-09-30": nilai}};
"hari" hanya untuk data harian, sejak SEJAK_HARI.
"""
import functools
import logging
import re
from datetime import date, datetime, timedelta, timezone

import yaml

from core import config as cfg

log = logging.getLogger(__name__)
CACHE = "data_indikator.json"
SEJAK = "2021-01"
SEJAK_HARI = "2024-01-01"
VERSI = 2                        # naikkan bila bentuk cache berubah (memicu baca ulang Sheet)
_BLN = {k: i for i, names in enumerate((
    ("jan",), ("feb",), ("mar",), ("apr",), ("mei", "may"), ("jun",), ("jul",), ("agu", "aug", "agt"), ("sep",),
    ("okt", "oct"), ("nov",), ("des", "dec")), 1) for k in names}
SELALU = {"ekonomi": ["ID - Inflation Rate YoY", "ID - Interest Rate Decision", "ID - GDP Growth Rate YoY"],
          "industri": ["Konsumsi RT (PDB)"]}
_mem: dict = {}


@functools.lru_cache(None)
def konfig() -> dict:
    return yaml.safe_load((cfg.CONFIG_DIR / "indikator.yaml").read_text(encoding="utf-8"))


def angka(s) -> float | None:
    """'4877.5', '4877,5', '1.234,5', '1,234.5' -> float. Satu pemisah = desimal (sel Sheet berformat umum)."""
    if isinstance(s, (int, float)):
        return float(s)
    s = re.sub(r"[\s%]", "", str(s or ""))
    if not re.fullmatch(r"-?\d[\d.,]*(?:E[+-]?\d+)?", s):
        return None
    if "." in s and "," in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif s.count(",") > 1 or s.count(".") > 1:
        s = s.replace(",", "").replace(".", "")
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def tanggal(s) -> str | None:
    """'2026-12-29' apa adanya; '2026-10', '2026-Q3' (bulan akhir kuartal) dan 'Nov-2026' -> '2026-11'."""
    s = str(s or "").strip()
    if m := re.match(r"(\d{4}-\d{2}(?:-\d{2})?)", s):
        return m.group(1)
    if m := re.match(r"(\d{4})-?Q([1-4])$", s):
        return f"{m.group(1)}-{int(m.group(2)) * 3:02d}"
    if m := re.match(r"([A-Za-z]{3})\w*\.?[\s-]+(\d{4})$", s):
        b = _BLN.get(m.group(1).lower())
        return f"{m.group(2)}-{b:02d}" if b else None
    return None


def ringkas(pasangan) -> dict:
    """[(tanggal, nilai)] -> seri. Bulan yang muncul dua kali (rilis ulang data bulanan) memakai nilai terakhir."""
    g, akhir, hari = {}, "", {}
    for t, v in pasangan:
        if not t or v is None or t[:7] < SEJAK:
            continue
        akhir = max(akhir, t)
        if len(t) == 7:
            g[t] = [v]
        else:
            g.setdefault(t[:7], []).append(v)
            if t >= SEJAK_HARI:
                hari[t] = v
    return {"bulan": {k: [sum(v) / len(v), len(v)] for k, v in sorted(g.items())}, "akhir": akhir,
            **({"hari": hari} if hari else {})}


def _dari_tab(rows) -> dict:
    head = [str(c).strip() for c in rows[0]]
    if "Bulan" in head:                                     # database ekonomi
        b, a = head.index("Bulan"), head.index("Actual")
        return ringkas((tanggal(r[b]), angka(r[a])) for r in rows[1:] if len(r) > a)
    return ringkas((tanggal(r[0]), angka(r[1])) for r in rows[1:] if len(r) > 1)


def _baca(st, jalur: str) -> dict:
    """Tab Sheet pada jalur dari folder utama Drive, mis. 'Robot/Result Bot/Economic Outlook Data'."""
    *dirs, nama = jalur.split("/")
    fid = "root"
    for d in dirs:
        f = st.find(fid, d, folders_only=True)
        if not f:
            raise RuntimeError(f"folder '{d}' tidak ditemukan")
        fid = f["id"]
    tabs = st.read_sheet(fid, nama)
    if not tabs:
        raise RuntimeError(f"Sheet '{nama}' tidak ditemukan")
    return tabs


def muat(st) -> dict:
    """{'industri|Emas': seri, 'ekonomi|ID - ...': seri, 'jisdor': seri}"""
    if "seri" in _mem:
        return _mem["seri"]
    s = cfg.SETTINGS.get("indikator") or {}
    c = st.read_json(cfg.FOLDERS["system"], CACHE, default=None) or {"at": "", "seri": {}}
    now = datetime.now(timezone.utc)
    if not c["at"] or c.get("v") != VERSI or now - datetime.fromisoformat(c["at"]) > timedelta(hours=float(s.get("segarkan_jam", 12))):
        ok = 0
        for db in ("industri", "ekonomi"):
            want = {k["tab"] for k in konfig()["katalog"].values() if k.get("db") == db} | set(SELALU[db])
            try:
                tabs = _baca(st, s[f"sheet_{db}"])
                for t in want & set(tabs):
                    if tabs[t]:
                        c["seri"][f"{db}|{t}"] = _dari_tab(tabs[t])
                if want - set(tabs):
                    log.warning("Database %s: tab tidak ada: %s", db, sorted(want - set(tabs)))
                ok += 1
            except Exception as e:
                log.warning("Database %s tidak terbaca (%s); memakai data terakhir.", db, e)
        if ok == 2:
            c["at"], c["v"] = now.isoformat(), VERSI
        if ok:
            try:
                st.write_json(cfg.FOLDERS["system"], CACHE, c)
            except Exception as e:
                log.info("Cache indikator tidak tersimpan: %s", e)
    seri = dict(c["seri"])
    try:
        from core import market
        seri["jisdor"] = ringkas(sorted((t, float(v)) for t, v in (market.load_cache(st).get("jisdor") or {}).items()
                                        if v))
    except Exception as e:
        log.info("JISDOR tidak terbaca: %s", e)
    _mem["seri"] = seri
    return seri


# ------------------------------------------------------------------ olahan
def bulanan(seri: dict, n: int) -> dict:
    """n bulan terakhir yang ada datanya: {'2026-09': nilai}."""
    return {k: v[0] for k, v in list((seri or {}).get("bulan", {}).items())[-n:]}


def kuartalan(seri: dict, jumlah: bool = False) -> dict:
    """Rata-rata tertimbang (atau jumlah) per kuartal: {'3Q26': nilai}."""
    g = {}
    for k, (v, n) in (seri or {}).get("bulan", {}).items():
        g.setdefault(f"{(int(k[5:]) - 1) // 3 + 1}Q{k[2:4]}", []).append((v, n))
    return {q: sum(v for v, _ in L) if jumlah else sum(v * n for v, n in L) / sum(n for _, n in L)
            for q, L in g.items()}


def kumulatif(seri: dict, P, jumlah: bool = False) -> float | None:
    """Rata-rata (atau jumlah) sejak awal tahun sampai akhir periode P; None bila ada bulan yang belum lengkap."""
    L = [(v, n) for k, (v, n) in (seri or {}).get("bulan", {}).items()
         if f"{P.year}-01" <= k <= f"{P.year}-{P.quarters * 3:02d}"]
    if len(L) < P.quarters * 3:
        return None
    return sum(v for v, _ in L) if jumlah else sum(v * n for v, n in L) / sum(n for _, n in L)


def janggal(bulan: dict, sejak: str) -> list[str]:
    """Bulan yang menyimpang > 5 poin dari dua tetangganya, padahal kedua tetangga berdekatan (<= 2,5 poin): salah isi di
    sumber, mis. pertumbuhan kredit 0,0% di antara 10,4% dan 9,2%. Hanya untuk katalog bertanda `cek_janggal`."""
    ks = [k for k in sorted(bulan) if k >= sejak]
    return [b for a, b, c in zip(ks, ks[1:], ks[2:]) if abs(bulan[a][0] - bulan[c][0]) <= 2.5 and
            min(abs(bulan[b][0] - bulan[a][0]), abs(bulan[b][0] - bulan[c][0])) > 5]


def masih_baru(seri: dict, hari: int, today: date | None = None) -> bool:
    a = (seri or {}).get("akhir") or ""
    if not a:
        return False
    y, m = int(a[:4]), int(a[5:7])
    akhir = date.fromisoformat(a) if len(a) == 10 else date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)
    return ((today or date.today()) - akhir).days <= hari
