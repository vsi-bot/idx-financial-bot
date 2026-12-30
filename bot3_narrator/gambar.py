"""Gambar grafik laporan memakai mesin chart-bot (repo vsi-bot/vsi-bot-chart-bot, salinan di assets/grafik/mesin.js).

Aturan (disetujui 30 Des 2026): kuartalan sejak 1Q22, bulanan dan harian sejak Januari 2024, tahunan tidak dipakai di
sini; label angka hanya tertinggi, terendah, dan terbaru. Tanpa garis kisi, warna dari figur.WARNA. Gaya "cerita": tahun
berjalan ditebalkan, semua batang diberi angka bila muat, pembanding YoY/QoQ di pojok, dan titik akhir tahun.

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
LEBAR, TINGGI, BESAR = 500, 166, 1.304         # kanvas x pembesaran = 652 x 216 px CSS (172,5 x 57,3 mm): huruf ikut besar
TUA2 = "#8B0F1A"                                # panel kedua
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
    fig["gambar"] = {"judul": judul, "bahasa": "id", "freq": freq, "jenis": jenis, "kisi": False, "gaya": "cerita", "x": x,
                     "seri": [{"satuan": satuan, "desimal": fig["desimal"], "jenis": jenis, **s,
                               "nilai": [None if v is None else round(v, 6) for v in s["nilai"]]} for s in seri]}
    rentang = f"{nama_x(x[0], freq)}–{nama_x(x[-1], freq)}"
    fig["judul"] = f"{judul}, {rentang} ({satuan})"
    for s in fig["gambar"]["seri"]:
        ada = [(v, k) for k, v in zip(x, s["nilai"]) if v is not None]
        for ket, (v, k) in (("Tertinggi", max(ada)), ("Terendah", min(ada, key=lambda t: (t[0], [-ord(c) for c in t[1]]))),
                            ("Terbaru", ada[-1])):
            fig["hitung"].append([f"{ket} di grafik: {s['nama']} ({nama_x(k, freq)})", round(v, 4), fig["jenis_nilai"]])
    for s in seri_g(fig):                                    # batang bernilai ratusan: tanpa desimal supaya semua angka muat
        if freq == "K" and s["jenis"] in ("batang", "tumpuk") and max(abs(y) for t in seri_g(fig) for y in t["nilai"] if y is not None) >= 100:
            s["desimal"] = 0
    _angka_tambahan(fig)
    if any(s["jenis"] in ("garis", "tangga") for s in seri_g(fig)) and min(
            v for s in seri_g(fig) for v in s["nilai"] if v is not None) > 0:
        if "Sumbu tidak dimulai dari 0" not in fig["sumber"]:
            fig["sumber"] += " Sumbu tidak dimulai dari 0."


def _setahun_lalu(k, f) -> str:
    return f"{int(k[:4]) - 1}{k[4:]}" if f != "H" or k[5:] != "02-29" else f"{int(k[:4]) - 1}-02-28"


def _cari(x, v, k, f):
    """Nilai di periode k; harian: hari bursa terakhir sampai 10 hari sebelumnya."""
    if f != "H":
        return v[x.index(k)] if k in x else None
    ada = [(a, b) for a, b in zip(x, v) if b is not None and a <= k]
    return ada[-1][1] if ada and (date.fromisoformat(k) - date.fromisoformat(ada[-1][0])).days <= 10 else None


def _ubah(a, b, pct):
    """(teks, nilai, jenis) perubahan b -> a; None bila persennya tidak bermakna."""
    if a is None or b is None or (not pct and (b <= 0 or a <= 0 or a / b > 11)):
        return None
    n = round((a - b) * 100) if pct else round((a / b - 1) * 100, 1)
    t = f"{abs(n):,.{0 if pct else 1}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{'+' if n > 0 else '-' if n < 0 else ''}{t}{' bps' if pct else '%'}", abs(n), "pct"


def _angka_tambahan(fig) -> None:
    """Perubahan periode terakhir (di pojok grafik) dan titik pembanding: akhir tahun (harian/bulanan) atau kuartal yang
    sama di tahun-tahun sebelumnya. Semuanya masuk `hitung` supaya boleh dikutip narasi."""
    g = fig["gambar"]
    x, f, pct = g["x"], g["freq"], fig["jenis_nilai"] == "pct"
    semua_batang = all(s["jenis"] == "batang" for s in g["seri"])
    for j, s in enumerate(g["seri"]):
        v = s["nilai"]
        i = max(n for n, y in enumerate(v) if y is not None)
        k = x[i]
        if f == "K":
            s["tambahan"] = [n for n, y in enumerate(x) if y[4:] == k[4:] and n != i] if j < 2 else []
        else:
            s["tambahan"] = [max(n for n, y in enumerate(x) if y[:4] == th and v[n] is not None) for th in
                             sorted({y[:4] for n, y in enumerate(x) if v[n] is not None} - {k[:4]})]
        for n in s["tambahan"]:
            if v[n] is not None:
                fig["hitung"].append([f"{s['nama']} {nama_x(x[n], f)}", round(v[n], 4), fig["jenis_nilai"]])
        if g["jenis"] == "tumpuk":
            continue
        ubah = [("YoY", _ubah(v[i], _cari(x, v, _setahun_lalu(k, f), f), pct))]
        if f == "K" and i:
            ubah.append(("QoQ", _ubah(v[i], v[i - 1], pct)))
        ubah = [(a, b) for a, b in ubah if b]
        fig["hitung"] += [[f"{s['nama']} {nama_x(k, f)} {a}", b[1], b[2]] for a, b in ubah]
        if ubah and (semua_batang or j == 0):
            awal = "" if semua_batang or len(g["seri"]) == 1 else s["nama"] + " "
            s["info"] = f"{awal}{nama_x(k, f)}: " + "  |  ".join(f"{b[0]} {a}" for a, b in ubah)


# ------------------------------------------------------------------ judul dan alur dari angka (bila belum ada teks Duet)
def nilai_teks(v, satuan, d) -> str:
    for a, b in (("Rp miliar", "Rp triliun"), ("US$ juta", "US$ miliar")):
        if satuan == a and abs(v) >= 1000:
            v, satuan, d = v / 1000, b, 2
    n = f"{abs(v):,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    m = "-" if round(v, d) < 0 else ""
    if m and satuan[:2] in ("Rp", "US"):
        m = "negatif "
    s = satuan.replace(" YoY", "")
    for cur in ("US$", "Rp", "MYR"):
        if s.startswith(cur):
            ekor = s[len(cur):].strip()
            return f"{m}{cur}{n}{' per ' + ekor[1:] if ekor.startswith('/') else ' ' + ekor if ekor else ''}"
    return m + n + ("%" if s == "%" else "" if s == "indeks" else " " + s.replace("/", " per "))


def _pokok(fig):
    g = fig["gambar"]
    s = g["seri"][0]
    v = [sum(t["nilai"][i] or 0 for t in g["seri"]) if s["nilai"][i] is not None else None for i in range(len(g["x"]))] \
        if g["jenis"] == "tumpuk" else s["nilai"]
    ada = [(k, y) for k, y in zip(g["x"], v) if y is not None]
    hi, lo = max(ada, key=lambda t: (t[1], t[0])), min(ada, key=lambda t: (t[1], [-ord(c) for c in t[0]]))
    return g["freq"], ("Pendapatan" if g["jenis"] == "tumpuk" else fig.get("sebut") or s["nama"]), s, ada, hi, lo


def kepala(fig) -> str:
    """Judul yang menyebut temuan, bukan nama grafik."""
    if not fig["gambar"]["freq"]:
        return ""
    f, nama, s, ada, hi, lo = _pokok(fig)
    (k, v), pct = ada[-1], fig["jenis_nilai"] == "pct"
    if v == hi[1] or v == lo[1]:
        return f"{nama} {nama_x(k, f)} {'Tertinggi' if v == hi[1] else 'Terendah'} Sejak {nama_x(ada[0][0], f)}"
    u = _ubah(v, hi[1], pct)
    if not pct and u and u[1] < 5:
        return f"{nama} Bertahan di Dekat Titik Tertinggi"
    lalu = _cari([a for a, _ in ada], [b for _, b in ada], _setahun_lalu(k, f), f)
    if not pct and lo[1] < 0:                                 # pos yang bisa negatif (kas, laba): bandingkan setahun lalu
        if lalu is not None and (v > 0) != (lalu > 0):
            return f"{nama} {'Kembali Positif' if v > 0 else 'Menjadi Negatif'} Dibandingkan {nama_x(_setahun_lalu(k, f), f)}"
        u = _ubah(v, lalu, pct)
        return f"{nama} {'Naik' if v > lalu else 'Turun'} {u[0].lstrip('+-')} YoY" if u else f"{nama} {nama_x(k, f)}"
    dari, arah = (hi, "Turun") if hi[0] > lo[0] else (lo, "Naik")
    u = _ubah(v, dari[1], pct)
    titik = "Puncak" if arah == "Turun" else "Titik Terendah"
    if not u:
        return f"{nama} {'Berbalik Positif' if v > 0 > dari[1] else arah} dari {titik} {nama_x(dari[0], f)}"
    fig["hitung"].append([f"{nama}: {nama_x(k, f)} terhadap {titik.lower()} {nama_x(dari[0], f)}", u[1], "pct"])
    return f"{nama} {arah} {u[0].lstrip('+-')} dari {titik} {nama_x(dari[0], f)}"


def alur(fig) -> str:
    """Perjalanan angka sepanjang grafik: awal, titik balik, posisi sekarang."""
    if not fig["gambar"]["freq"]:
        return ""
    f, nama, s, ada, hi, lo = _pokok(fig)
    n = lambda y: nilai_teks(y, s["satuan"], s["desimal"])
    (k0, v0), (k, v) = ada[0], ada[-1]
    balik = sorted([(a, t) for a, t in ((hi, "titik tertinggi"), (lo, "titik terendah")) if a[0] not in (k0, k)])
    t = f"Pada {nama_x(k0, f)}, {nama[:1].lower() + nama[1:] if not nama[:2].isupper() else nama} berada di {n(v0)}"
    t += "".join(f"{', lalu' if not i else ', kemudian'} {'menyentuh' if 'rendah' in b else 'mencapai'} {b} {n(a[1])} pada {nama_x(a[0], f)}"
                 for i, (a, b) in enumerate(balik)) + "."
    if v == hi[1]:
        t += f" Posisi {nama_x(k, f)} sebesar {n(v)} adalah yang tertinggi sepanjang periode ini."
    elif v == lo[1]:
        t += f" Posisi {nama_x(k, f)} sebesar {n(v)} adalah yang terendah sepanjang periode ini."
    fig["hitung"] += [[f"{nama} {nama_x(k0, f)}", round(v0, 4), fig["jenis_nilai"]]]
    return t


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
    from bot3_narrator.figur import MUDA
    seri = [{a: s[a] for a in ("nama", "nilai", "warna")} | {"jenis": s.get("tipe", "batang")} for s in fig["seri"]]
    if len(seri) == 2 and not fig.get("tumpuk") and all(s["jenis"] == "batang" for s in seri) and panjang:
        seri = [{**s, "warna": TUA2 if s["warna"] == MUDA else s["warna"]} for s in seri]      # panel kedua: merah tua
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
        f".gbr{{width:{LEBAR * BESAR:.0f}px;height:{TINGGI * BESAR:.0f}px;margin:0 auto}}.gbr svg{{display:block;width:100%;height:100%}}"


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
