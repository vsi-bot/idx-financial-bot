"""Regression test: memastikan perbaikan kode tidak merusak hasil yang sudah benar.

Cara pakai (opsional, di komputer dengan Python):
  1. Taruh file contoh di tests/fixtures/ (Excel + PDF asli dari IDX).
  2. Jalankan:  python tests/run_regression.py
Kasus yang filenya tidak ada akan dilewati.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true")

# (kode, periode, pos, nilai harapan dalam satuan tampilan, toleransi relatif)
CASES = [
    ("AADI", "3Q26", "revenue", 1, 3959.2, 0.001),
    ("AADI", "3Q26", "net_profit", 1, 683.3, 0.001),
    ("BRIS", "2Q26", "net_profit", 1, 4155.7, 0.001),
    ("BRIS", "2Q26", "nii", 1, 9708.5, 0.001),
    # UNVR 9M26 (dari evaluasi): 3Q25 restated, laba inti continuing, operasi dihentikan
    ("UNVR", "3Q26", "revenue", 2, 8242, 0.01),
    ("UNVR", "3Q26", "net_profit", 1, 3314, 0.01),
    ("UNVR", "3Q26", "np_disc", 1, 887, 0.02),
    # INCO 3Q26 (dari evaluasi): opex kuartalan via fallback identitas, growth beban dalam kurung
    ("INCO", "3Q26", "opex", 2, 9.0, 0.02),
    ("INCO", "3Q26", "opex", 3, 7.8, 0.02),
    ("INCO", "3Q26", "opex", 4, 8.2, 0.02),
    ("INCO", "3Q26", "growth:nonop_comp::grp_Beban keuangan", 0, 52.46, 0.005),
    ("INCO", "3Q26", "growth:nonop_comp::grp_Beban keuangan", 1, -37.21, 0.005),
    ("INCO", "3Q26", "growth:nonop_comp::grp_Beban keuangan", 2, 35.00, 0.005),
]


def main():
    fx = ROOT / "tests" / "fixtures"
    files = [f for f in fx.iterdir() if f.suffix.lower() in (".xlsx", ".pdf")] if fx.exists() else []
    if not files:
        print("Tidak ada file di tests/fixtures/. Taruh file Excel & PDF contoh dulu.")
        return
    inbox = TMP / "drive" / "Inbox"
    inbox.mkdir(parents=True)
    for f in files:
        shutil.copy(f, inbox / f.name)
    from bot1_collector import collector
    from bot2_extractor import extractor, metrics, store
    from core.fmt import unit_info
    from core.periods import Period
    tickers = collector.run(scrape_allowed=False)
    ok = bad = 0
    for tk in tickers:
        extractor.run(tk)
    for tk, label, key, col, exp, tol in CASES:
        if tk not in tickers:
            continue
        data = store.load(tk)
        P = Period.parse_label(label)
        if P.key not in data["periods"]:
            print(f"SKIP {tk} {label}: periode belum ada")
            continue
        t = metrics.build(data, P)
        if key.startswith("growth:"):
            g = (t["m"].get(key[7:]) or {}).get("growth", [None] * 3)[col]
            got = None if g is None else g * 100
        else:
            v = (t["m"].get(key) or {}).get("vals", [None] * 5)[col]
            got = None if v is None else v / unit_info(data["currency"])[0]
        passed = got is not None and abs(got - exp) <= abs(exp) * tol
        ok += passed
        bad += not passed
        if "-v" in sys.argv:                         # tampilkan semua cek validasi
            for ch in t.get("checks", []):
                print(f"    [{ch['status']}] {ch['name']}: {ch.get('detail', '')}")
        print(f"{'PASS' if passed else 'FAIL'} {tk} {label} {key}[{col}] = {got} (harapan {exp}) | validasi: {t['status']}")
    # laporan lengkap: tiga laporan seimbang, paket Duet & pemeriksa angka, HTML laporan terbentuk
    from bot2_extractor import statements
    from bot3_narrator import duet, report_full
    for tk in tickers:
        data = store.load(tk)
        if not data.get("periods"):
            continue
        P = Period.parse_key(sorted(data["periods"])[-1])
        t = metrics.build(data, P)
        st3 = statements.build(data, P)
        okb = all(c["ok"] for c in st3["checks"]) and bool(st3["sections"])
        pkg = duet.build_package(data, P, t, {}, [], [])
        np_ = next((r for r in pkg["tabel"] if r.get("k") == "net_profit"), None)
        fake = {"id": {"judul": "Kinerja Emiten Bergerak Sesuai Laporan Terbaru",
                       "poin": [{"judul": "Laba", "isi": "Laba naik 987,6% menjadi Rp123.456 triliun."}],
                       "catatan_kaki": []},
                "en": {"judul": "Earnings Move in Line With Report", "poin": [{"judul": "x", "isi": "AI says BUY"}],
                       "catatan_kaki": []}}
        okc = len(duet.check(fake, pkg)) >= 3 and np_ is not None
        html_ = report_full.build_html(data, P, t, {}, ("Judul Uji Coba Laporan Lengkap Emiten", [], [], "bot"), "en")
        okh = "Performance Summary" in html_ and "Financial Summary" in html_
        for name, passed in (("3-statement seimbang", okb), ("pemeriksa narasi Duet", okc), ("HTML laporan", okh)):
            ok += passed
            bad += not passed
            print(f"{'PASS' if passed else 'FAIL'} {tk} {P.label} {name}")
    print(f"\nHasil: {ok} lolos, {bad} gagal")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
