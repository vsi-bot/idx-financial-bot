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
for n in ("ARSIP BBCA Press Release 20230501 - sp23.pdf", "BBCA Public Expose 20261214 - pubex.pdf"):
    (inbox / n).write_bytes(PDF)
wl = {"BBCA": {}}
docs.route_support(st, wl)
root = TMP / "drive" / "Emiten" / "BBCA" / docs.SUPPORT_DIR
assert (root / "Arsip" / "ARSIP BBCA Press Release 20230501 - sp23.pdf").exists()
assert (root / "BBCA Public Expose 20261214 - pubex.pdf").exists()
q = docs.load_queue(st)
names = [d["name"] for d in q["docs"].values()]
assert names == ["BBCA Public Expose 20261214 - pubex.pdf"], names        # arsip tidak masuk antrean Gemini
(inbox / "BBCA Public Expose 20261214 - pubex.pdf").write_bytes(PDF)        # diunggah dua kali
docs.route_support(st, wl)
assert (inbox / "_Duplikat" / "BBCA Public Expose 20261214 - pubex.pdf").exists()
assert len(docs.load_queue(st)["docs"]) == 1
print("OK route arsip + duplikat")
