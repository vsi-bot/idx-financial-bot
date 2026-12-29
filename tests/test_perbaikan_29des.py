"""Uji offline perbaikan 29 Des 2026. python tests/test_perbaikan_29des.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")
(TMP / "work").mkdir(parents=True)
from bot2_extractor import extractor, idx_excel as X          # noqa: E402
from core import antrean, docs, duet_ekstrak as de, ocr                # noqa: E402
from core.storage import BridgeStorage, get_storage                # noqa: E402

antrean.JEDA_S = antrean.CEK_S = 0
st = get_storage()

# 1. jembatan Drive: jawaban ganjil dicoba lagi, bukan langsung gagal
import core.storage as S                                                # noqa: E402
S.time.sleep = lambda s: None
b = BridgeStorage.__new__(BridgeStorage)
b.key, b.url, b._cache = "k", "u", {}
jawab = ["teks aneh", {"name": "x"}, {"id": "ID1", "name": "x"}]


class R:
    status_code = 200

    def __init__(self, v):
        self.v = v

    def json(self):
        return {"ok": True, "result": self.v}


b.http = type("H", (), {"post": lambda self, *a, **k: R(jawab.pop(0))})()
assert b.find("F", "x")["id"] == "ID1" and not jawab
jawab[:] = [None]
assert b.find("F", "x") is None
print("OK jembatan")

# 2. skala angka
row = lambda en, v, p=None: {"en": en, "id": en, "cur": v, "prior": p}
penuh = [row(f"r{i}", i * 7e9, i * 5e9) for i in range(1, 15)]
bulat = [row(f"r{i}", i * 7123.0, i * 5111.0) for i in range(1, 15)]
assert X._real_factor(1e6, "IDR", penuh) == 1.0 and X._real_factor(1e6, "IDR", bulat) == 1e6
assert X._real_factor(1.0, "IDR", [row("Total assets", 12488575.0)]) == 1e6                # TINS 1Q25
assert X._real_factor(1.0, "IDR", [row("Total assets", 2.6e12)]) == 1.0
bs = [row("Total assets", 36.368666, 33637271.0), row("Total liabilities and equity", 36368666.0, 33637271.0)]
X._fix_total_assets(bs)
assert bs[0]["cur"] == 36368666.0 and bs[0]["prior"] == 33637271.0
e = {"cur": {"bs_total_assets": 1.2e7, "bs_total_liab": 5e6, "bs_equity": 7e6}}
assert extractor.needs_fix(e, "IDR", {}) and not extractor.needs_fix(e, "IDR", {"fix": extractor.FIX_REV})
e = {"cur": {"bs_total_assets": 1e13, "bs_total_liab": 6e12, "bs_equity": 4e12}}
assert not extractor.needs_fix(e, "IDR", {})
print("OK skala")

# 3. angka OCR yang meragukan
assert ocr.tanpa_satuan("sebesar 71,84 di POSCO") == {"71,84"} and ocr.tanpa_satuan("menjadi 20,56 dari 19,9%") == {"20,56"}
assert not ocr.tanpa_satuan("naik 15% menjadi Rp20,80 triliun pada 2026, 25 toko baru")
print("OK angka OCR")

# 4. antrean: PDF rusak ditandai; hasil scan diulang dengan OCR; hasil lama tidak dianggap selesai
fol = st.folder("Emiten/IATA/Dokumen Pendukung")
AN, HS = Path(st.folder(f"{de.DIR}/antrean")), Path(st.folder(f"{de.DIR}/hasil"))


def berkas(n, isi=b"%PDF"):
    p = Path(fol) / n
    p.write_bytes(isi)
    return str(p)


rusak, scan, surat = berkas("IATA rusak.pdf"), berkas("IATA scan.pdf"), berkas("IATA surat.pdf")
dok = lambda p, **k: {"ticker": "IATA", "name": Path(p).name, "kind": "siaran_pers", "folder": fol, "status": "antre",
                      "attempts": 0, "klaim_claude": "2099-01-01T00:00:00+00:00", **k}
Q = Path(st.folder(docs.F["system"])) / docs.QUEUE
Q.write_text(json.dumps({"docs": {p: dok(p) for p in (rusak, scan, surat)}, "retry_after": None}))


def teks(p):
    if "duetp" in str(p) and Path(p).read_bytes() == b"%PDF" and "rusak" in str(p):
        raise ValueError("Unexpected EOF")
    return ["", "", ""]


docs.page_texts = teks
de.teks_name = lambda fid, d: Path(fid).stem + ".teks.json"
de.fid_of = lambda n: {"r": rusak, "s": scan, "t": surat}[n[0]]
for n, j in (("r", "tidak terbaca: PDF rusak"), ("s", "tidak terbaca: hasil scan tanpa teks (siaran pers kinerja)"),
             ("t", "surat pengantar laporan tahunan (hasil scan)")):
    (HS / f"{n}.json").write_text(json.dumps({"jenis": "siaran_pers", "judul": j, "fakta": []}))
q = docs.load_queue(st)
de.ingest(st, q)
h = json.loads(Q.read_text())["docs"]
assert h[rusak]["status"] == "rusak" and "klaim_claude" not in h[rusak], h[rusak]
assert h[scan]["status"] == "antre" and h[scan]["ocr"] and h[scan]["ulang"]
assert h[surat]["status"] == "selesai" and not list(HS.glob("*.json"))
print("OK PDF rusak & scan")

# 5. dokumen scan: teks OCR dipakai mencocokkan kutipan, angka ragu ditolak
ocr.halaman = lambda p, t: (["Laba usaha naik 15% menjadi Rp20,80 triliun pada sembilan bulan",
                             "marjin laba usaha meningkat menjadi 20,56 dari 19,9% di tahun sebelumnya", ""], [[], ["20,56"], []])
fk = lambda h, k, s: {"topik": "kinerja", "kalimat": s, "periode": "9M26", "halaman": h, "kutipan": k}
(HS / "s.json").write_text(json.dumps({"jenis": "siaran_pers", "judul": "Siaran pers", "fakta": [
    fk(1, "Laba usaha naik 15% menjadi Rp20,80 triliun", "Laba usaha naik 15% menjadi Rp20,80 triliun"),
    fk(2, "marjin laba usaha meningkat menjadi 20,56 dari 19,9%", "Marjin laba usaha naik menjadi 20,56%")]}))
q = docs.load_queue(st)
de.ingest(st, q)
h = json.loads(Q.read_text())["docs"][scan]
assert h["status"] == "selesai" and h["facts"] == 2 and h["verified"] == 1 and "ulang" not in h, h
print("OK OCR diverifikasi")

# 6. pemilahan dokumen selesai tanpa fakta
docs.page_texts = lambda p: ["isi " * 400] * 4 if "panjang" in Path(p).read_text() else ["", "", ""]
D = {}
for n, isi_, old in (("a", "scan", {"judul": "tidak terbaca: hasil scan tanpa teks", "model": "claude-duet", "halaman_tanpa_teks": 3}),
                     ("b", "panjang", {"judul": "Siaran pers akuisisi", "model": "gemini-x", "halaman_tanpa_teks": 0}),
                     ("c", "scan", {"judul": "daftar hadir public expose", "model": "gemini-x", "halaman_tanpa_teks": 3}),
                     ("d", "scan", {"judul": "formulir ESG", "model": "claude-duet", "halaman_tanpa_teks": 0})):
    p = berkas(f"IATA {n}.pdf", isi_.encode())
    (Path(fol) / f"IATA {n}.facts.json").write_text(json.dumps({**old, "fakta": []}))
    D[n] = p
Q.write_text(json.dumps({"docs": {p: {k: v for k, v in dok(p, status="selesai", facts=0).items() if k != "klaim_claude"}
                                  for p in D.values()}, "retry_after": None}))
q = docs.load_queue(st)
r = de.cek_kosong(st, q)
h = json.loads(Q.read_text())["docs"]
assert (len(r["ocr"]), len(r["ulang"]), r["wajar"], r["gagal"]) == (1, 1, 2, 0), r
assert h[D["a"]].get("ocr") and h[D["b"]]["status"] == "antre" and h[D["c"]]["kosong_ok"] and h[D["d"]]["status"] == "selesai"
assert de.cek_kosong(st, docs.load_queue(st))["wajar"] == 0             # tidak diperiksa dua kali
print("OK pemilahan")

# 7. Excel tanpa laporan keuangan (BREN 1Q24): angka dari PDF lewat config/riwayat_manual.yaml
from bot2_extractor import history                                    # noqa: E402
from core.periods import Period                                       # noqa: E402
m = history.manual("BREN", Period.parse_label("1Q24"))
for c in (m["cur"], m["prior"]):
    assert c["bs_total_liab"] + c["bs_equity"] == c["bs_total_assets"] == c["bs_cur_assets"] + c["bs_noncur_assets"]
    assert c["bs_cur_liab"] + c["bs_noncur_liab"] == c["bs_total_liab"]
    assert c["bs_equity_parent"] + c["bs_equity_nci"] == c["bs_equity"]
    assert c["pbt"] - c["tax"] == c["np_total"] == c["net_profit"] + c["np_nci"]
    assert sum(v for k, v in c.items() if k.startswith("rev_seg::")) == c["revenue"]
    assert c["cf_cfo"] + c["cf_cfi"] + c["cf_cff"] == c["cf_netchg"]
hf = Path(st.folder(f"{history.F['emiten']}/BREN/1Q24"))
(hf / "BREN.xlsx").write_bytes(b"x")
def tolak(p):
    raise ValueError("Excel hanya berisi informasi umum")
asli, history.parse = history.parse, tolak
assert history.run("BREN")["baru"] == ["1Q24"] and history.run("BREN")["baru"] == []       # sekali saja
e = history.load("BREN")["periods"]["2024-tw1"]
assert e["cur"]["revenue"] == 145410000 and "perlu_cek" not in e
lengkap = {**m, "cur": {**m["cur"], "revenue": 1.0}}                  # Excel lengkap diunggah kemudian: didahulukan
history.parse = lambda p: lengkap
(hf / "BREN.xlsx").write_bytes(b"y")
assert history.run("BREN")["baru"] == ["1Q24"] and history.load("BREN")["periods"]["2024-tw1"]["cur"]["revenue"] == 1.0
history.parse = asli
print("OK riwayat manual")

# 8. mata uang salah tulis di Excel (ARCI 3Q26: tertulis Rupiah, angkanya dolar penuh)
from bot2_extractor import store                                       # noqa: E402
bs = [row("Total assets", 1171612392.0)]
meta = {"currency": "IDR", "factor": 1.0, "fx_rate": 17998.0}
assert X._real_currency(meta, bs) == "USD" and X._real_currency({**meta, "fx_rate": None}, bs) == "IDR"
assert X._real_currency(meta, [row("Total assets", 1.2e13)]) == "IDR"
fy = {"currency": "USD", "cur": {"bs_total_assets": 1026763377.0}}
isi = lambda f, c: {"currency": c, "cur": {"revenue": 459209797.0 * f}, "prior": {"bs_total_assets": 1026763377.0 * f},
                    "cf_lines": {"investing": [{"cur": 5.0 * f, "prior": None}]}}
for f in (1.0, 1e3):
    d8 = isi(f, "IDR")
    store.align(d8, fy)
    assert d8["currency"] == "USD" and d8["cur"]["revenue"] == 459209797.0 and d8["cf_lines"]["investing"][0]["cur"] == 5.0
ganti = isi(16782.0, "IDR")                                             # benar-benar berganti ke rupiah: dibiarkan
store.align(ganti, fy)
assert ganti["currency"] == "IDR" and ganti["cur"]["revenue"] == 459209797.0 * 16782.0
D8 = {"ticker": "ARCI", "currency": "USD", "files": {}, "periods": {"2025-audit": {**fy, "prior": {}},
      "2026-tw3": {**isi(1.0, "IDR"), "cur": {"bs_total_assets": 1171612392.0}}}}
assert extractor.perlu_ulang(D8, "2026-tw3") and not extractor.perlu_ulang(D8, "2025-audit")
D8["periods"]["2026-tw3"]["currency"] = "USD"
assert not extractor.perlu_ulang(D8, "2026-tw3")
base = {"name": "A", "template": "general", "industry": "", "subsector": "", "cur": {}, "prior": {}}
d9 = {"ticker": "X", "periods": {}, "files": {}, "names": {}}
store.ingest(d9, {**base, "period": "2026-tw3", "currency": "USD"}, None, {})
store.ingest(d9, {**base, "period": "2025-audit", "currency": "IDR"}, None, {})
assert d9["currency"] == "USD"                                          # identitas mengikuti laporan terbaru
print("OK mata uang")
