"""Aturan tahun dokumen pendukung (disepakati 15 Des 2026, bergeser otomatis tiap tahun).

- Laporan keuangan: tidak diatur di sini (tetap 5 tahun).
- Annual report & pubex: hanya TAHUN BUKU >= tahun ini - 2   (2026: FY2024 & FY2025).
- Presentasi & siaran pers: hanya TAHUN TERBIT >= tahun ini - 1 (2026: 2025 & 2026).
Tahun buku pubex: dari judul/nama bila tertulis ("tahun buku 2024"), selain itu tahun terbit - 1.
Sama dengan aturan di bookmarklet (tools/bookmarklet/ambil_idx.js).
"""
import re
from datetime import date

FY_YEARS = 2          # annual report & pubex: 2 tahun buku terakhir
OTHER_YEARS = 2       # presentasi & siaran pers: 2 tahun terbit terakhir (tahun ini & tahun lalu)


def min_fy(today: date | None = None) -> int:
    return (today or date.today()).year - FY_YEARS


def min_published(today: date | None = None) -> int:
    return (today or date.today()).year - (OTHER_YEARS - 1)


def _published_year(name: str) -> int | None:
    m = re.search(r"(?<!\d)(20\d\d)(0[1-9]|1[0-2])([0-2]\d|3[01])(?!\d)", name)   # YYYYMMDD dari nama bookmarklet
    return int(m.group(1)) if m else None


def doc_year(name: str, kind: str) -> int | None:
    """Tahun yang dipakai aturan: tahun buku (annual report, pubex) atau tahun terbit (lainnya). None = tak diketahui."""
    m = re.search(r"\bTB\s?(20\d\d)", name)                      # penanda tahun buku dari bookmarklet: "TB2024"
    if m and kind in ("annual_report", "pubex"):
        return int(m.group(1))
    if kind == "annual_report":
        m = re.search(r"FY\s?(20\d\d)", name, re.I) or re.search(r"tahun\s*buku\s*(20\d\d)", name, re.I)
        if m:
            return int(m.group(1))
        ys = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", re.sub(r"(?<!\d)20\d{6}(?!\d)", "", name))]
        return max(ys) if ys else None
    if kind == "pubex":
        m = re.search(r"tahun\s*buku\s*(20\d\d)", name, re.I)
        if m:
            return int(m.group(1))
        y = _published_year(name)
        return y - 1 if y else None
    return _published_year(name)


def keep(name: str, kind: str | None, today: date | None = None) -> bool | None:
    """True = boleh disimpan/diambil, False = di luar aturan, None = tahun tak bisa ditentukan (dibiarkan)."""
    if kind not in ("annual_report", "pubex", "presentasi", "siaran_pers"):
        return None
    y = doc_year(name, kind)
    if y is None:
        return None
    return y >= (min_fy(today) if kind in ("annual_report", "pubex") else min_published(today))
