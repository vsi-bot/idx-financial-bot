"""Uji grafik laporan: pembaca database, gaya grafik, pemeriksa angka teks grafik, dan sheet Grafik di Excel.
Jalankan: python tests/test_grafik.py (data buatan, tanpa jaringan)."""
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")

from bot3_narrator import duet, figur  # noqa: E402
from core import indikator as I  # noqa: E402
from core.periods import Period  # noqa: E402

P = Period.parse_label("3Q26")


def data_uji():
    """Emiten buatan: pendapatan naik 10 per kuartal, 3Q26 rugi, dua segmen."""
    per, dasar = {}, {2024: 100, 2025: 140, 2026: 180}

    def isi(y, i):
        q = [dasar[y] + 10 * j for j in range(4)][:i + 1]
        rev = sum(q) * 1e9
        rugi = -30e9 if (y, i) == (2026, 2) else 0
        return {"revenue": rev, "gross_profit": rev * .4, "operating_profit": rev * .2, "net_profit": rev * .1 + rugi,
                "cf_cfo": rev * .15, "cf_capex": rev * .05, "rev_seg::a": rev * .7, "rev_seg::b": rev * .3,
                "bs_equity": 1e12, "bs_equity_parent": 1e12}
    for y in (2025, 2026):
        for i in range(4):
            p = Period(y, i)
            if p <= P:
                per[p.key] = {"cur": isi(y, i), "prior": isi(y - 1, i), "currency": "IDR"}
    return {"ticker": "UJIA", "name": "Uji", "currency": "IDR", "template": "general", "periods": per,
            "names": {"a": "Penjualan - Toko", "b": "Penjualan - Grosir"}}


def seri_uji(n=30, awal=(2024, 7)):
    out, (y, m) = [], awal
    for i in range(n):
        out += [(f"{y}-{m:02d}-{d:02d}", 100 + i) for d in (5, 20)]
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return I.ringkas(out)


def test_angka_tanggal():
    assert [I.angka(x) for x in ("4877.5", "4877,5", "1.234,5", "1,234.5", "-3,7", "61840545", "", "n.a.")] == \
        [4877.5, 4877.5, 1234.5, 1234.5, -3.7, 61840545.0, None, None]
    assert [I.tanggal(x) for x in ("2026-12-29", "2026-10", "2026-Q3", "Okt-2026", "Aug 2026", "Mei-2025", "x")] == \
        ["2026-12-29", "2026-10", "2026-09", "2026-10", "2026-08", "2025-05", None]


def test_kuartalan():
    s = I.ringkas([("2026-07-01", 1.0), ("2026-07-02", 2.0), ("2026-08-01", 6.0)])
    assert I.kuartalan(s)["3Q26"] == 3.0                      # rata-rata seluruh hari, bukan rata-rata bulan
    assert I.kumulatif(s, P) is None                          # belum lengkap Januari-September
    assert I.masih_baru({"akhir": "2026-10"}, 150, date(2026, 12, 30))
    assert not I.masih_baru({"akhir": "2025-08"}, 150, date(2026, 12, 30))


def test_konfigurasi():
    k = I.konfig()
    assert len(k["emiten"]) >= 130 and all(x[0] in k["katalog"] for v in k["emiten"].values() for x in v)
    assert all(v["tampil"] in figur.BUAT and v["bagian"] in figur.BAGIAN for v in k["katalog"].values())


def _periksa_gaya(svg, panel=1):
    assert len(re.findall("<line ", svg)) == panel            # garis dasar saja, tanpa garis kisi
    assert "stroke" not in " ".join(re.findall(r"<(?:rect|circle)[^>]*>", svg))
    warna = set(re.findall(r'(?:fill|stroke)="(#[0-9A-Fa-f]+)"', svg))
    assert warna <= {*figur.WARNA, figur.ABU, figur.SUMBU, "#000", "#fff"}, warna


def test_keuangan():
    f = {x["id"]: x for x in figur.keuangan(data_uji(), P)}
    assert list(f) == ["pendapatan_laba", "margin", "segmen", "arus_kas"]
    assert f["pendapatan_laba"]["seri"][0]["nilai"] == [130, 140, 150, 160, 170, 180, 190, 200]
    assert "Rugi bersih 3Q26" in f["pendapatan_laba"]["teks"][1] and "laba sebesar" in f["pendapatan_laba"]["teks"][1]
    assert f["segmen"]["tumpuk"] and [s["nama"] for s in f["segmen"]["seri"]] == ["Toko", "Grosir"]
    for x in f.values():
        _periksa_gaya(figur.svg(x), 2 if x.get("berdampingan") else 1)


def test_harga_belum_penuh():
    k = I.konfig()["katalog"]["Harga emas"]
    s = seri_uji()
    x = figur._f_harga(k, s, P)
    assert x["label"][-1] == "4Q26*" and "sampai dengan 20 Desember 2026" in x["sumber"]
    _periksa_gaya(figur.svg({**x, "id": "emas"}))


def test_pemeriksa_teks():
    figs = [{**x, "no": i} for i, x in enumerate(figur.keuangan(data_uji(), P), 1)]
    pkg = {"pembagi": 1e9, "grafik": figur.paket(figs), "tabel": [], "tiga_laporan": []}
    res = {"judul_en": "Sales Growth Holds Despite Quarterly Loss", "id": {"poin": [{"judul": "A", "isi": "B"}]}}
    baik = {g["id"]: [re.sub("<.*?>", "", t) for t in g["teks_bot"]] for g in pkg["grafik"]}
    assert duet.check({**res, "grafik": baik}, pkg) == []     # teks bot sendiri selalu lolos
    err = duet.check({**res, "grafik": {"margin": ["Margin laba kotor berada di 47,3% pada 3Q26."]}}, pkg)
    assert len(err) == 1 and "47.3" in err[0]
    err = duet.check({**res, "grafik": {"arus_kas": ["Arus kas operasi 3Q26 mencapai Rp31,0 miliar."]}}, pkg)
    assert len(err) == 1                                      # nilai sebenarnya Rp30,0 miliar


def test_fakta_dan_indeks():
    """Periode 1H26 ikut terbaca; indeks yang belum sempat dibuat dilanjutkan; profil memakai tahun buku lalu."""
    from core import docs
    from core.storage import get_storage
    st = get_storage()
    d = f"Emiten/UJIB/{docs.SUPPORT_DIR}"
    st.folder(d)
    st.write_json(d, "a.facts.json", {"file": "a.pdf", "tanggal": "2026-09-10", "fakta": [
        {"topik": t, "kalimat": k, "periode": p, "sumber": "Paparan", "terverifikasi": True} for t, k, p in (
            ("operasional", "cadangan 312 ribu ton", "1H26"), ("operasional", "pangsa pasar 69,89%", "FY25"),
            ("pendapatan", "pendapatan 2025", "FY25"), ("target", "target 2027", "2027"))]})
    q = {"docs": {"x": {"ticker": "UJIB", "status": "selesai", "facts": 4, "done": "1"}}}
    assert docs.load_facts(st, "UJIB", P) == [] and len(docs.load_facts(st, "UJIB", P, segar=True)) == 2
    assert docs.lengkapi_indeks(st, q) == ["UJIB"] and docs.lengkapi_indeks(st, q) == []
    assert [x["period"] for x in docs.load_facts(st, "UJIB", P)] == ["1H26", "2027"]
    assert [x["period"] for x in docs.load_facts(st, "UJIB", P, profil=True)] == ["1H26", "2027", "FY25"]
    q["docs"]["x"]["done"] = "2"                              # dokumen diekstrak ulang: indeks dibuat lagi
    assert docs.lengkapi_indeks(st, q) == ["UJIB"]


def test_harga_terbaru():
    from core import stockdata
    c = {**stockdata._empty(), "px": {"UJIA": {"2026-12-16": [238.0, 100.0, 1.0]}}}
    i = stockdata.info(data_uji(), c, {"px": {"UJIA": {"2026-12-16": [230.0, 100.0], "2026-12-29": [214.0, 100.0]}}})
    assert (i["price"], i["price_date"]) == (214.0, "2026-12-29")


def test_logo_hitam():
    from PIL import Image

    from bot3_narrator.report_v2 import _logo_hitam
    for i, (warna, hasil) in enumerate((((0, 0, 0, 255), True), ((255, 255, 255, 255), False), ((0, 0, 0, 0), False))):
        Image.new("RGBA", (40, 20), warna).save(TMP / f"l{i}.png")
        assert _logo_hitam(TMP / f"l{i}.png") is hasil


def test_excel():
    from openpyxl import Workbook, load_workbook

    from bot2_extractor.excel_out import write_chart_sheet
    figs = [{**x, "no": i} for i, x in enumerate(figur.keuangan(data_uji(), P), 1)]
    wb = Workbook()
    write_chart_sheet(wb, figs)
    f = TMP / "g.xlsx"
    wb.save(f)
    ws = load_workbook(f)["Grafik"]
    assert len(ws._charts) == 5 and all(c.y_axis.majorGridlines is None for c in ws._charts)
    import zipfile
    x = zipfile.ZipFile(f)
    for n in x.namelist():
        if n.startswith("xl/charts/chart"):
            t = x.read(n).decode()
            assert "majorGridlines" not in t and t.count("noFill") >= 4, n


if __name__ == "__main__":
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith("test_"):
            v()
            n += 1
            print("OK  ", k)
    print(json.dumps({"lulus": n}))
