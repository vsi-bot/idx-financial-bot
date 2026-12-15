"""Uji aturan tahun dokumen pendukung + pembersihan ke _Dibuang. python tests/test_aturan_dokumen.py"""
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")
(TMP / "work").mkdir(parents=True)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.aturan_dokumen import doc_year, keep   # noqa: E402

T = date(2026, 12, 15)
cases = [
    ("BBCA Annual Report FY2024 - AR.pdf", "annual_report", True),
    ("ARSIP BBCA Annual Report FY2023 - AR.pdf", "annual_report", False),
    ("BBCA Public Expose 20250820 - materi.pdf", "pubex", True),          # terbit 2025 -> tahun buku 2024
    ("BBCA Public Expose 20240820 - materi.pdf", "pubex", False),         # tahun buku 2023
    ("BBCA Public Expose TB2024 20241105 - materi.pdf", "pubex", True),   # tahun buku tertulis
    ("BBCA Presentation 20250301 - x.pdf", "presentasi", True),
    ("ARSIP BBCA Press Release 20240501 - x.pdf", "siaran_pers", False),
    ("BBCA materi lama.pdf", "presentasi", None),                         # tahun tak terbaca: dibiarkan
]
for name, kind, want in cases:
    assert keep(name, kind, T) is want, (name, doc_year(name, kind), want)
assert keep("BBCA Annual Report FY2024 - AR.pdf", "annual_report", date(2027, 6, 1)) is False   # bergeser tahun depan
print("OK aturan tahun")

PDF = b"%PDF-1.7\n" + b"0" * 3000
from core import docs                      # noqa: E402
from core.storage import get_storage       # noqa: E402
st = get_storage()
inbox = TMP / "drive" / "Inbox"
inbox.mkdir(parents=True)
(inbox / "BBCA Public Expose 20240820 - lama.pdf").write_bytes(PDF + b"1")
(inbox / "BBCA Public Expose 20251120 - baru.pdf").write_bytes(PDF + b"2")
docs.route_support(st, {"BBCA": {}})
assert (TMP / "drive" / "_Dibuang" / "BBCA" / "BBCA Public Expose 20240820 - lama.pdf").exists()
assert (TMP / "drive" / "Emiten" / "BBCA" / docs.SUPPORT_DIR / "BBCA Public Expose 20251120 - baru.pdf").exists()
print("OK Inbox: di luar aturan -> _Dibuang")

arc = TMP / "drive" / "Emiten" / "BBCA" / docs.SUPPORT_DIR / "Arsip"
arc.mkdir(parents=True)
(arc / "ARSIP BBCA Annual Report FY2022 - AR.pdf").write_bytes(PDF + b"3")
(arc / "ARSIP BBCA Annual Report FY2024 - AR.pdf").write_bytes(PDF + b"4")
env = dict(os.environ)
out = subprocess.run([sys.executable, str(ROOT / "tools" / "bersihkan_dokumen.py"), "cek"], capture_output=True, text=True, env=env)
assert "Di luar aturan: 1 file" in out.stdout and (arc / "ARSIP BBCA Annual Report FY2022 - AR.pdf").exists(), out.stdout + out.stderr
out = subprocess.run([sys.executable, str(ROOT / "tools" / "bersihkan_dokumen.py"), "pindahkan"], capture_output=True, text=True, env=env)
assert (TMP / "drive" / "_Dibuang" / "BBCA" / "ARSIP BBCA Annual Report FY2022 - AR.pdf").exists(), out.stdout + out.stderr
assert (arc / "ARSIP BBCA Annual Report FY2024 - AR.pdf").exists()
print("OK pembersihan: cek tidak memindahkan, pindahkan ke _Dibuang")
