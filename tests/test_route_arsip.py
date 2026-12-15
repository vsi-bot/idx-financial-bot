"""Uji offline: dokumen pendukung ARSIP & duplikat dari bookmarklet. python tests/test_route_arsip.py"""
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")
(TMP / "work").mkdir(parents=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import docs                       # noqa: E402
from core.storage import get_storage        # noqa: E402

PDF = b"%PDF-1.7\n" + b"0" * 3000
st = get_storage()
inbox = TMP / "drive" / "Inbox"
inbox.mkdir(parents=True)
PUBEX = PDF + b"pubex"
(inbox / "ARSIP BBCA Press Release 20230501 - sp23.pdf").write_bytes(PDF + b"sp23")
(inbox / "BBCA Public Expose 20261214 - pubex.pdf").write_bytes(PUBEX)
wl = {"BBCA": {}}
docs.route_support(st, wl)
root = TMP / "drive" / "Emiten" / "BBCA" / docs.SUPPORT_DIR
assert (root / "Arsip" / "ARSIP BBCA Press Release 20230501 - sp23.pdf").exists()
assert (root / "BBCA Public Expose 20261214 - pubex.pdf").exists()
q = docs.load_queue(st)
names = [d["name"] for d in q["docs"].values()]
assert names == ["BBCA Public Expose 20261214 - pubex.pdf"], names        # arsip tidak masuk antrean Gemini
(inbox / "BBCA Public Expose 20261214 - pubex.pdf").write_bytes(PUBEX)      # diunggah dua kali
docs.route_support(st, wl)
assert (inbox / "_Duplikat" / "BBCA Public Expose 20261214 - pubex.pdf").exists()
assert len(docs.load_queue(st)["docs"]) == 1
print("OK route arsip + duplikat")

# isi sama, nama beda -> _Duplikat
(inbox / "BBCA Public Expose salinan manual.pdf").write_bytes(PUBEX)
docs.route_support(st, wl)
assert (inbox / "_Duplikat" / "BBCA Public Expose salinan manual.pdf").exists()
print("OK duplikat berdasarkan isi")

# Riwayat Dokumen
from core import riwayat               # noqa: E402
from openpyxl import load_workbook     # noqa: E402
state = {"have": {"BBCA": {"2026-tw3": True, "2025-audit": True}}}
(root / "BBCA Annual Report FY2024 - AR.pdf").write_bytes(PDF + b"ar")
url = riwayat.build(st, state, wl, force=True)
wb = load_workbook(TMP / "drive" / "_Sistem" / "Riwayat Dokumen.xlsx")
pe = wb["Per Emiten"]
head = [c.value for c in pe[1]]
row = {h: c.value for h, c in zip(head, pe[2])}
assert row["kode"] == "BBCA" and row["3Q26"] == "✓" and row["FY25"] == "✓" and not row["2Q26"], row
assert row["AR2024"] == "✓" and row["dokumen_pendukung"] == 3, row
keys = [r[0].value for r in wb["Kunci"].iter_rows(min_row=2)]
assert "fs|BBCA|2026-tw3" in keys and "ar|BBCA|2024" in keys and "file|BBCA Annual Report FY2024 - AR.pdf" in keys, keys
assert riwayat.build(st, state, wl) is None                  # baru dibuat: tidak dibuat ulang
assert riwayat.build(st, state, {"BBCA": {}, "TLKM": {}}) is not None   # watchlist berubah: langsung dibuat ulang
print("OK riwayat dokumen")
