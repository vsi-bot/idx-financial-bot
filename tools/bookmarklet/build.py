"""Bangun bookmarklet dari ambil_idx.js + watchlist.

    python tools/bookmarklet/build.py [watchlist.csv]

Hasil: tools/bookmarklet/bookmarklet.txt (isi untuk kolom URL bookmark). Jalankan ulang bila watchlist berubah.
"""
import csv
import sys
from pathlib import Path
from urllib.parse import quote

here = Path(__file__).resolve().parent
wl_path = Path(sys.argv[1]) if len(sys.argv) > 1 else here.parent.parent / "config" / "watchlist.csv"
rows = [r for r in csv.DictReader(wl_path.open(encoding="utf-8")) if r.get("ticker", "").strip()]
tickers = [r["ticker"].strip().upper() for r in rows]
baru = [r["ticker"].strip().upper() for r in rows if (r.get("narasi_mulai") or "").strip()]
src = (here / "ambil_idx.js").read_text(encoding="utf-8")
src = src[src.index("(async () =>"):]                          # buang komentar pembuka
code = "\n".join(line.strip() for line in src.splitlines() if line.strip())
code = code.replace("__WATCHLIST__", " ".join(tickers)).replace("__BARU__", " ".join(baru))
out = "javascript:" + quote(code, safe="")
(here / "bookmarklet.txt").write_text(out, encoding="utf-8")
print(f"{len(tickers)} emiten ({len(baru)} baru), {len(out):,} karakter -> {here / 'bookmarklet.txt'}")
