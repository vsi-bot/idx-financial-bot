"""Pindahkan dokumen pendukung di luar aturan tahun ke _Dibuang/KODE/ (tidak dihapus).

    python tools/bersihkan_dokumen.py cek        # hanya daftar (tidak memindahkan apa pun)
    python tools/bersihkan_dokumen.py pindahkan  # memindahkan

Aturan: core/aturan_dokumen.py (annual report & pubex tahun buku >= tahun ini - 2; presentasi & siaran pers terbit
>= tahun ini - 1). Laporan keuangan tidak disentuh. File yang tahunnya tak bisa ditentukan dibiarkan.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import config as cfg                                  # noqa: E402
from core.aturan_dokumen import doc_year, keep, min_fy, min_published   # noqa: E402
from core.docs import SUPPORT_DIR, classify, load_queue, save_queue   # noqa: E402
from core.storage import get_storage                            # noqa: E402

F = cfg.FOLDERS
mode = sys.argv[1] if len(sys.argv) > 1 else "cek"
st = get_storage()
print(f"Aturan: annual report & pubex tahun buku >= {min_fy()}; presentasi & siaran pers terbit >= {min_published()}.")
root = st.folder(F["emiten"], create=False)
moved, unknown, kept = [], 0, 0
for em in (st.list(root) if root else []):
    if not em["is_folder"]:
        continue
    tk = em["name"]
    base = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", create=False)
    if not base:
        continue
    dirs = [base]
    arc = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}/Arsip", create=False)
    if arc:
        dirs.append(arc)
    for d in dirs:
        for f in st.list(d):
            if f["is_folder"] or not f["name"].lower().endswith(".pdf"):
                continue
            kind = classify(f["name"])
            k = keep(f["name"], kind)
            if k is None:
                unknown += 1
                continue
            if k:
                kept += 1
                continue
            moved.append((tk, f, d, kind))
print(f"Di luar aturan: {len(moved)} file. Sesuai aturan: {kept}. Tahun tak terbaca (dibiarkan): {unknown}.")
for tk, f, _, kind in moved[:300]:
    print(f"  {tk:5} {kind:13} {doc_year(f['name'], kind)}  {f['name']}")
if mode != "pindahkan":
    print("Mode 'cek': tidak ada yang dipindahkan.")
    sys.exit(0)
q = load_queue(st)
for tk, f, d, _ in moved:
    st.move(f["id"], st.folder(f"_Dibuang/{tk}"), d)
    if f["id"] in q.get("docs", {}):
        q["docs"][f["id"]].update(status="dibuang", alasan="di luar aturan tahun; dipindah ke _Dibuang")
save_queue(st, q)
state = st.read_json(F["system"], "state.json", None)
if state is not None:                                           # Riwayat Dokumen dibuat ulang di run Bot 1 berikutnya
    state.pop("riwayat_at", None)
    st.write_json(F["system"], "state.json", state)
print(f"Selesai: {len(moved)} file dipindah ke _Dibuang/KODE/.")
