"""Uji offline: antrean ekstraksi tidak tertimpa saat dua workflow jalan bersamaan. python tests/test_antrean.py"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if len(sys.argv) > 1:                                          # anak proses untuk uji beban
    from core import antrean, docs
    from core.storage import get_storage
    antrean.JEDA_S, antrean.CEK_S = 0.02, 0.4
    st_, ke = get_storage(), int(sys.argv[1])

    def upload_utuh(local, folder, name=None, mime=None):     # seperti Drive: file berganti sekaligus, tidak setengah
        tmp = Path(folder) / f".{ke}.tmp"
        tmp.write_bytes(Path(local).read_bytes())
        os.replace(tmp, Path(folder) / name)
    st_.upload = upload_utuh
    for i in range(12):
        q_ = docs.load_queue(st_)
        q_["docs"][f"p{ke}_{i}"]["status"] = "selesai"
        docs.save_queue(st_, q_)
    sys.exit(0)

TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")
(TMP / "work").mkdir(parents=True)
from core import antrean, docs, duet_ekstrak as de          # noqa: E402
from core.storage import get_storage                         # noqa: E402

antrean.JEDA_S = antrean.CEK_S = 0
st = get_storage()
QF = Path(st.folder(docs.F["system"])) / docs.QUEUE
now = datetime.now(timezone.utc)
iso = lambda jam=0: (now - timedelta(hours=jam)).isoformat()
fol = st.folder("Emiten/BBCA/Dokumen Pendukung")


def dok(i, **k):
    return {"ticker": "BBCA", "name": f"BBCA Public Expose 2026091{i % 10} - d{i}.pdf", "kind": "pubex", "folder": fol,
            "status": "antre", "attempts": 0, "added": iso(), **k}


def isi(d, **k):
    QF.write_text(json.dumps({"docs": d, "retry_after": None, **k}))


def baca():
    return json.loads(QF.read_text())


# 1. dua proses membaca versi yang sama, menyimpan bergantian: perubahan keduanya tetap ada
isi({f"d{i}": dok(i) for i in range(6)}, checked=["a"])
A, B = docs.load_queue(st), docs.load_queue(st)
pegangan = B["docs"]["d1"]
A["docs"]["d1"].update(status="selesai", facts=7)
A["docs"]["baru"] = dok(9)
A["retry_after"] = "X"
A["checked"].append("b")
docs.save_queue(st, A)
B["docs"]["d2"]["klaim_claude"] = iso()
B["docs"]["d1"]["klaim_claude"] = iso()                      # d1 sudah dituntaskan A
B["checked"].append("c")
docs.save_queue(st, B)
h = baca()
assert h["docs"]["d1"]["status"] == "selesai" and h["docs"]["d1"]["facts"] == 7 and "klaim_claude" not in h["docs"]["d1"]
assert h["docs"]["d2"]["klaim_claude"] and "baru" in h["docs"] and h["retry_after"] == "X"
assert h["checked"] == ["a", "b", "c"] and h["pending"] == 6, (h["checked"], h["pending"])
assert B["docs"]["d1"] is pegangan and pegangan["status"] == "selesai"      # objek yang dipegang kode lain ikut baru
print("OK gabung dua proses")

# 2. status akhir tidak mundur, tetapi permintaan ulang yang disengaja tetap berlaku
A, B = docs.load_queue(st), docs.load_queue(st)
A["docs"]["d3"].update(status="selesai", facts=1)
docs.save_queue(st, A)
B["docs"]["d3"].update(status="coba_lagi", error="503")
docs.save_queue(st, B)
assert baca()["docs"]["d3"]["status"] == "selesai" and "error" not in baca()["docs"]["d3"]
isi({"d1": dok(1, status="dilewati", alasan="lama")})
assert docs.requeue(st, ["BBCA"]) == 1 and baca()["docs"]["d1"]["status"] == "antre" and "alasan" not in baca()["docs"]["d1"]
print("OK status akhir")

# 3. tertimpa tepat sesudah menulis (proses lain memakai kode lama): ditulis ulang
isi({f"d{i}": dok(i) for i in range(3)})
A = docs.load_queue(st)
A["docs"]["d0"]["status"] = "selesai"
asli, kali = st.write_json, []


def tulis(f, n, data):
    asli(f, n, data)
    if not kali:
        kali.append(1)
        isi({f"d{i}": dok(i, **({"klaim_claude": "2026-01-01T00:00:00+00:00"} if i == 1 else {})) for i in range(3)})


st.write_json = tulis
docs.save_queue(st, A)
st.write_json = asli
assert baca()["docs"]["d0"]["status"] == "selesai" and baca()["docs"]["d1"].get("klaim_claude")
print("OK tertimpa lalu pulih")

# 4. file rusak/kosong saat menyimpan tidak menghapus antrean
A = docs.load_queue(st)
A["docs"]["d2"]["status"] = "selesai"
QF.write_text("{rusak")
docs.save_queue(st, A)
assert len(baca()["docs"]) == 3 and baca()["docs"]["d2"]["status"] == "selesai"
print("OK file rusak")

# 5. pengisian paket Duet: proses lain merapikan (tidy) dengan salinan lama tepat setelah tiap paket diunggah
de._pdf_size = lambda *a: 0
from bot2_extractor import store                             # noqa: E402
store.load = lambda tk: {}
isi({f"d{i:02}": dok(i) for i in range(25)})
P = docs.load_queue(st)                                      # pipeline: membaca sebelum pengisian dimulai
E = docs.load_queue(st)
unggah = st.upload


def upload(local, folder, name=None, mime=None):
    out = unggah(local, folder, name, mime)
    if Path(folder).name == "antrean":
        assert de.tidy(st, P) == 0, "paket yang baru diunggah ikut ditarik"
    return out


st.upload = upload
order = [(f, d) for f, d in E["docs"].items()]
assert de.export(st, E, order, force=True, jumlah=20) == 20
st.upload = unggah
AN = Path(st.folder(f"{de.DIR}/antrean"))
assert len(list(AN.glob("*.json"))) == 20 and sum(bool(d.get("klaim_claude")) for d in baca()["docs"].values()) == 20
P["retry_after"] = "Y"
docs.save_queue(st, P)
assert sum(bool(d.get("klaim_claude")) for d in baca()["docs"].values()) == 20
print("OK paket tidak ketarik, klaim tidak hilang")

# 6. hasil Duet masuk saat proses ekstrak memegang salinan lama: status selesai tidak hilang
G = docs.load_queue(st)                                      # proses Gemini, akan menyimpan belakangan
HS = Path(st.folder(f"{de.DIR}/hasil"))
docs.page_texts = lambda p: ["Target kapasitas 100 ton pada 2027"]
unduh = st.download
st.download = lambda i, l: Path(l).write_bytes(b"%PDF") and Path(l) if not str(i).endswith(".json") else unduh(i, l)
for i in range(7):
    (HS / f"BBCA__d{i:02}.json").write_text(json.dumps({"file_id": f"d{i:02}", "jenis": "pubex", "judul": "x", "fakta": []}))
P = docs.load_queue(st)
assert de.ingest(st, P) == {"BBCA"}
G["docs"]["d24"].update(status="coba_lagi", error="503")
docs.save_queue(st, G)
h = baca()["docs"]
assert all(h[f"d{i:02}"]["status"] == "selesai" and "klaim_claude" not in h[f"d{i:02}"] for i in range(7))
assert h["d24"]["status"] == "coba_lagi" and not list(HS.glob("*.json")) and len(list(AN.glob("*.json"))) == 13
print("OK hasil Duet tercatat")

# 7. pulihkan catatan yang terlanjur tertimpa (kejadian 28 Des 2026)
isi({"a": dok(1, klaim_claude=iso(5)), "b": dok(8, klaim_claude=iso(5)), "c": dok(3, klaim_claude=iso(1)),
     "e": dok(4, klaim_claude=iso(5))})
(Path(fol) / (dok(1)["name"][:-4] + ".facts.json")).write_text(json.dumps(
    {"jenis": "pubex", "diekstrak": iso(4), "fakta": [{"terverifikasi": True}, {"terverifikasi": False}]}))
(AN / "BBCA__e.json").write_text("{}")
q = docs.load_queue(st)
assert de.pulihkan(st, q) == (1, 1)
h = baca()["docs"]
assert h["a"]["status"] == "selesai" and h["a"]["facts"] == 2 and h["a"]["verified"] == 1 and "klaim_claude" not in h["a"]
assert "klaim_claude" not in h["b"] and h["b"]["status"] == "antre" and h["c"]["klaim_claude"] and h["e"]["klaim_claude"]
print("OK pulihkan catatan")

# 8. uji beban: 4 proses sungguhan menyimpan bersamaan
isi({f"p{k}_{i}": dok(i) for k in range(4) for i in range(12)})
ps = []
for k in range(4):
    (TMP / f"w{k}").mkdir()
    ps.append(subprocess.Popen([sys.executable, __file__, str(k)], env={**os.environ, "WORK_DIR": str(TMP / f"w{k}")}))
assert all(p.wait() == 0 for p in ps)
hilang = [k for k, d in baca()["docs"].items() if d["status"] != "selesai"]
assert not hilang, hilang
print("OK uji beban: 48 dari 48 tercatat")
