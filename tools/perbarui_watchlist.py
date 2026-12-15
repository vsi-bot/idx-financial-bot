"""Ganti _Sistem/watchlist.csv di Drive dengan config/watchlist.csv (dipicu manual dari workflow 'Perbarui watchlist di Drive').

- Membuat cadangan isi lama: _Sistem/watchlist_cadangan_YYYYMMDD-HHMM.csv
- Menulis ringkasan perbedaan (emiten ditambah / dihapus) ke log
- File diperbarui di tempat (ID & riwayat versi Drive tetap), file lain tidak disentuh
"""
import csv
import io
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import config as cfg              # noqa: E402
from core.storage import get_storage        # noqa: E402

F = cfg.FOLDERS
src = Path(__file__).resolve().parent.parent / "config" / "watchlist.csv"
new_rows = list(csv.DictReader(src.open(encoding="utf-8")))
new = {r["ticker"].strip().upper() for r in new_rows if r.get("ticker")}
if len(new) < 10:
    sys.exit(f"config/watchlist.csv hanya berisi {len(new)} emiten; dibatalkan demi keamanan.")

st = get_storage()
folder = st.folder(F["system"])
old_text = ""
cur = st.find(folder, "watchlist.csv")
if cur:
    tmp = cfg.WORK_DIR / "watchlist_lama.csv"
    st.download(cur["id"], tmp)
    old_text = tmp.read_text(encoding="utf-8-sig")
    stamp = datetime.now(timezone(timedelta(hours=7))).strftime("%Y%m%d-%H%M")
    st.upload(tmp, folder, f"watchlist_cadangan_{stamp}.csv", mime="text/csv")
    print(f"Cadangan dibuat: _Sistem/watchlist_cadangan_{stamp}.csv")
old = {r["ticker"].strip().upper() for r in csv.DictReader(io.StringIO(old_text)) if r.get("ticker")}
added, removed = sorted(new - old), sorted(old - new)
print(f"Watchlist lama: {len(old)} emiten -> baru: {len(new)} emiten")
print(f"Ditambah ({len(added)}): {', '.join(added) or '-'}")
print(f"Dihapus ({len(removed)}): {', '.join(removed) or '-'}")
st.upload(src, folder, "watchlist.csv", mime="text/csv")
print("Selesai: _Sistem/watchlist.csv di Drive sudah diperbarui.")
