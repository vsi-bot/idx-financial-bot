"""Gambar grafik laporan memakai mesin chart-bot (repo vsi-bot/vsi-bot-chart-bot, salinan di assets/grafik/mesin.js).

Aturan (disetujui 30 Des 2026): kuartalan sejak 1Q22, bulanan dan harian sejak Januari 2024, tahunan tidak dipakai di
sini; label angka hanya tertinggi, terendah, dan terbaru. Tanpa garis kisi, warna dari figur.WARNA.

figur.py tetap menentukan indikator, teks, dan angka untuk pemeriksa. Modul ini menambah ke tiap grafik:
  gambar : spec untuk mesin.js {freq H|M|K|'' (kategori), jenis, x, seri [{nama, nilai, warna, jenis, satuan, desimal}]}
  judul  : rentangnya mengikuti gambar
  hitung : ditambah tertinggi/terendah/terbaru yang tampil di gambar, supaya boleh dikutip narasi
Data yang bolong dibiarkan kosong. Bila ujung deret panjang tidak sama dengan angka di tabel laporan, deret pendek dipakai.
"""
import html
import json
import logging
from datetime import date, datetime, timedelta, timezone

from core import config as cfg

log = logging.getLogger(__name__)
AWAL_HARI, AWAL_BULAN, AWAL_KUARTAL = "2024-01-01", "2024-01", (2022, 0)
LEBAR, TINGGI = 610, 197                       # px CSS di PDF: 161 x 52 mm
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def kuartal(P) -> list:
    """Semua kuartal sejak 1Q22 sampai P."""
    out = [P]
    while (out[0].year, out[0].idx) > AWAL_KUARTAL:
        out.insert(0, out[0].prev())
    return out


def _kk(p) -> str:
    return f"{p.year}-Q{p.idx + 1}"


def _ql(lab) -> str:                              # '3Q26' -> '2026-Q3'
    return f"20{lab[2:4]}-Q{lab[0]}"


def nama_x(k, f) -> str:
    if f == "H":
        return f"{int(k[8:])} {BLN[int(k[5:7]) - 1]} {k[:4]}"
    if f == "M":
        return f"{BLN[int(k[5:7]) - 1]} {k[:4]}"
    return f"{k[-1]}Q{k[2:4]}" if f == "K" else str(k)


def _hari_ini() -> str:
    return datetime.now(timezone(timedelta(hours=7))).date().isoformat()


def _bulan(a, b) -> list:
    out, (y, m) = [], (int(a[:4]), int(a[5:7]))
    while f"{y}-{m:02d}" <= b:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def pasang(fig, freq, x, seri, judul, satuan, jenis="garis") -> None:
    """Simpan spec ke fig; kuartal/bulan awal yang kosong di semua seri dibuang."""
    while x and all(s["nilai"][0] is None for s in seri):
        x, seri = x[1:], [{**s, "nilai": s["nilai"][1:]} for s in seri]
    if len(x) < 3:
        raise ValueError("data grafik kurang dari 3 titik")
    fig["gambar"] = {"judul": judul, "bahasa": "id", "freq": freq, "jenis": jenis, "kisi": False, "x": x,
                     "seri": [{"satuan": satuan, "desimal": fig["desimal"], "jenis": jenis, **s,
                               "nilai": [None if v is None else round(v, 6) for v in s["nilai"]]} for s in seri]}
    rentang = f"{nama_x(x[0], freq)}–{nama_x(x[-1], freq)}"
    fig["judul"] = f"{judul}, {rentang} ({satuan})"
    for s in fig["gambar"]["seri"]:
        ada = [(v, k) for k, v in zip(x, s["nilai"]) if v is not None]
        for ket, (v, k) in (("Tertinggi", max(ada)), ("Terendah", min(ada, key=lambda t: (t[0], [-ord(c) for c in t[1]]))),
                            ("Terbaru", ada[-1])):
            fig["hitung"].append([f"{ket} di grafik: {s['nama']} ({nama_x(k, freq)})", round(v, 4), fig["jenis_nilai"]])
    if any(s["jenis"] in ("garis", "tangga") for s in seri_g(fig)) and min(
            v for s in seri_g(fig) for v in s["nilai"] if v is not None) > 0:
        if "Sumbu tidak dimulai dari 0" not in fig["sumber"]:
            fig["sumber"] += " Sumbu tidak dimulai dari 0."


def seri_g(fig):
    return fig["gambar"]["seri"]


# ------------------------------------------------------------------ makro & industri
def indikator(fig, k, seri, semua) -> None:
    from bot3_narrator.figur import MERAH, MUDA
    t = k["tampil"]
    if t == "inflasi":
        inf = {a: b[0] for a, b in semua["ekonomi|ID - Inflation Rate YoY"]["bulan"].items()}
        bi = {a: b[0] for a, b in semua["ekonomi|ID - Interest Rate Decision"]["bulan"].items()}
        x = _bulan(AWAL_BULAN, max(max(inf), max(bi)))
        akhir, rate = next((bi[b] for b in sorted(bi, reverse=True) if b < x[0]), None), []
        for b in x:                                          # suku bunga berlaku sampai keputusan berikutnya
            akhir = bi.get(b, akhir)
            rate.append(akhir)
        return pasang(fig, "M", x, [dict(nama="Inflasi (YoY)", nilai=[inf.get(b) for b in x], warna=MERAH),
                                    dict(nama="BI-Rate (akhir bulan)", nilai=rate, warna=MUDA, jenis="tangga")],
                      "Inflasi dan BI-Rate", "%")
    if t == "pdb":
        a, b = ({f"{m[:4]}-Q{(int(m[5:]) + 2) // 3}": v[0] for m, v in semua[n]["bulan"].items()} for n in
                ("ekonomi|ID - GDP Growth Rate YoY", "industri|Konsumsi RT (PDB)"))
        x = [f"{y}-Q{q}" for y in range(2022, int(max(a)[:4]) + 1) for q in (1, 2, 3, 4) if f"{y}-Q{q}" <= max(a)]
        return pasang(fig, "K", x, [dict(nama="PDB", nilai=[a.get(q) for q in x], warna=MERAH),
                                    dict(nama="Konsumsi rumah tangga", nilai=[b.get(q) for q in x], warna=MUDA)],
                      "Pertumbuhan PDB dan Konsumsi Rumah Tangga Indonesia", "% YoY")
    sk = k.get("skala", 1)
    judul = k["judul"].replace(", Rata-rata Bulanan", "")
    hari = {a: v for a, v in (seri.get("hari") or {}).items() if AWAL_HARI <= a < _hari_ini()}
    if len(hari) >= 60 and t in ("harga", "kurs", "garis_bulan"):
        ekor = fig["sumber"].partition(" *")[2].rstrip(".")   # '4Q26 sampai dengan 29 Desember 2026': untuk rata-rata di teks
        fig["sumber"] = fig["sumber"].split(" *")[0].split(" Sumbu")[0] + (f" Rata-rata {ekor}." if ekor else "")
        if "sampai dengan tanggal" in fig["sumber"]:         # harian: tanggal akhirnya sudah terlihat di gambar
            fig["sumber"] = fig["sumber"][:fig["sumber"].index("VSI Research.") + 13]
        x = sorted(hari)
        return pasang(fig, "H", x, [dict(nama=judul, nilai=[hari[a] * sk for a in x], warna=MERAH)], judul, k["satuan"])
    b = {a: v[0] * sk for a, v in seri["bulan"].items() if a >= AWAL_BULAN}
    x = _bulan(AWAL_BULAN, max(b))
    if t == "harga":
        fig["sumber"] = fig["sumber"].split(" *")[0]
    jenis = "batang" if t in ("batang_bulan", "persen_bulan") else "garis"
    pasang(fig, "M", x, [dict(nama=judul, nilai=[b.get(a) for a in x], warna=MERAH)], judul, k["satuan"], jenis)


# ------------------------------------------------------------------ keuangan
def keuangan(fig, P, panjang) -> None:
    """panjang(ps) -> daftar nilai per seri fig (urutan sama) untuk kuartal ps; None = grafik kategori."""
    lab, sat = fig["label"], fig["judul"].rsplit("(", 1)[-1].rstrip(")")
    dasar = fig["judul"].rsplit(", ", 1)[0]
    seri = [{a: s[a] for a in ("nama", "nilai", "warna")} | {"jenis": s.get("tipe", "batang")} for s in fig["seri"]]
    if panjang is None:                                      # dua periode kumulatif per segmen
        judul = fig["judul"]
        fig["gambar"] = {"judul": dasar, "bahasa": "id", "freq": "", "jenis": "batang", "kisi": False, "x": lab,
                         "seri": [{**s, "satuan": sat, "desimal": fig["desimal"]} for s in seri]}
        fig["judul"] = judul
        return
    ps = kuartal(P)
    x = [_kk(p) for p in ps]
    pendek = [_ql(q) for q in lab]
    try:
        v = panjang(ps)
        n = len(lab)
        for s, w in zip(seri, v):                            # ujungnya wajib sama dengan angka di teks dan tabel
            beda = [q for q, a, b in zip(lab, s["nilai"], w[-n:]) if b is None or abs(a - b) > 1e-6 * max(1, abs(a))]
            if beda:
                raise ValueError(f"{s['nama']} berbeda di {beda}")
        if fig["jenis_nilai"] == "pct" and max(abs(y) for w in v for y in w if y is not None) > 300:
            raise ValueError("rasio lama tidak bermakna (>300%)")
        seri = [{**s, "nilai": w} for s, w in zip(seri, v)]
    except Exception as e:
        log.info("grafik %s: memakai %d kuartal terakhir (%s)", fig["id"], len(lab), e)
        x = pendek
    pasang(fig, "K", x, seri, dasar, sat, "tumpuk" if fig.get("tumpuk") else seri[0]["jenis"])
    if any(y is None for s in seri_g(fig) for y in s["nilai"]):
        fig["sumber"] += " Kuartal yang kosong: datanya tidak tersedia."


# ------------------------------------------------------------------ HTML laporan
def kotak(i: int) -> str:
    return f'<div class="gbr" data-i="{i}"></div>'


def css() -> str:
    from bot3_narrator.report_full import A, b64
    f = A / "fonts"
    return "".join(f"@font-face{{font-family:VSI;src:url({b64(f / n, 'font/ttf')});font-weight:{w}}}"
                   for n, w in (("selawk.ttf", "400"), ("selawksb.ttf", "600"))) + \
        f".gbr{{width:{LEBAR}px;height:{TINGGI}px;margin:0 auto}}.gbr svg{{display:block}}"


def skrip(figs) -> str:
    """Mesin gambar + data; window.GRAFIK berisi daftar label yang tidak muat setelah semua gambar selesai."""
    data = json.dumps([x["gambar"] for x in figs], ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    mesin = (cfg.ROOT / "assets" / "grafik" / "mesin.js").read_text(encoding="utf-8")
    return (f'<script type="application/json" id="grafik">{data}</script><script>{mesin}</script><script>'
            "(async()=>{const isu=[];try{await Promise.all(['400 9px VSI','600 9px VSI'].map(f=>document.fonts.load(f)));"
            "const D=JSON.parse(document.getElementById('grafik').textContent);"
            "document.querySelectorAll('.gbr').forEach(e=>{const g=D[+e.dataset.i];try{const h=Mesin.svg(g,"
            f"{LEBAR},{TINGGI});e.innerHTML=h.svg;"
            "if(h.meta.dibuang)isu.push(g.judul+': '+h.meta.dibuang+' label tidak muat');}"
            "catch(x){isu.push(g.judul+': gagal digambar ('+x.message+')');}});}"
            "catch(x){isu.push('grafik gagal: '+x.message);}window.GRAFIK=isu;})();</script>")
