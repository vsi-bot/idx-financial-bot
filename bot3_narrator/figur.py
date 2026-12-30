"""Grafik laporan: Tinjauan Makro Ekonomi, Tinjauan Industri, dan Analisis Keuangan.

- Datanya dari core/indikator.py (makro & industri) dan gudang data emiten (keuangan 8 kuartal); tidak ada angka lain.
- Gambarnya dibuat mesin chart-bot (gambar.py): kuartalan sejak 1Q22, bulanan/harian sejak Jan 2024, label hanya
  tertinggi, terendah, dan terbaru; nuansa merah, tanpa garis kisi, tanpa warna latar, tanpa garis tepi.
- `label`/`seri` di bawah adalah rentang pendek (8 kuartal / 13 bulan) untuk teks, paket Duet, dan pemeriksa angka.
- Teks tiap grafik ditulis Claude Duet (`grafik` di hasil Duet, diperiksa duet.check). Bila belum ada, dipakai teks
  dari angka grafiknya sendiri (`teks`), tanpa alasan yang tidak ada di data.

Satu grafik = dict: id, bagian (makro|industri|keuangan), judul, sumber, label (sumbu x), seri [{nama, nilai, warna,
tipe}], satuan, desimal, jenis_nilai (pct|num|amt|mult), hitung [[keterangan, nilai, jenis]], teks [paragraf], gambar (spec mesin.js).
"""
import logging
import math
import re
from datetime import date, timedelta

from core import config as cfg
from bot3_narrator import gambar
from bot3_narrator.gambar import AWAL_BULAN
from core import indikator as I
from core.fmt import unit_info

log = logging.getLogger(__name__)
MERAH, MUDA, TUA, PUDAR = "#C00000", "#EE8484", "#5A0A10", "#F7C4C4"
WARNA = [MERAH, MUDA, TUA, PUDAR]
ABU, SUMBU = "#404040", "#A6A6A6"
BAGIAN = {"makro": "Tinjauan Makro Ekonomi", "industri": "Tinjauan Industri", "keuangan": "Analisis Keuangan"}
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agt", "Sep", "Okt", "Nov", "Des"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober",
         "November", "Desember"]


# ------------------------------------------------------------------ format angka Indonesia
def f(v, d=1) -> str:
    s = f"{abs(v):,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if round(v, d) < 0 else "") + s


def uang(v, cur) -> str:
    """Nilai penuh -> 'Rp16,15 triliun', 'Rp948,7 miliar', 'US$167,6 juta' (tanpa tanda minus)."""
    a = abs(v)
    sym = "Rp" if cur == "IDR" else "US$" if cur == "USD" else cur
    for lim, d, w in ((1e12, 2, "triliun"), (1e9, 2 if cur != "IDR" else 1, "miliar"), (0, 1, "juta")):
        if round(a / (lim or 1e6), d) >= 1 or not lim:
            return f"{sym}{f(a / (lim or 1e6), d)} {w}"


def _beda(v, b, ket) -> str:
    """'naik sebesar 12,3% YoY' (basis positif, tanda sama)."""
    g = (v / b - 1) * 100
    if abs(round(g, 1)) < 0.1:
        return f"relatif stabil {ket}"
    return f"{'naik' if g > 0 else 'turun'} sebesar {f(abs(g))}% {ket}"


def _lazim(v, b) -> bool:
    return None not in (v, b) and v > 0 and b > 0 and v / b <= 4


# ------------------------------------------------------------------ sumbu (sheet Grafik di Excel)
def _sumbu(vals, zero, n=5):
    v = [x for x in vals if x is not None]
    lo, hi = min(v), max(v)
    if zero:
        lo, hi = min(lo, 0), max(hi, 0)
    raw = ((hi - lo) or abs(hi) or 1) / n
    m = 10 ** math.floor(math.log10(raw))
    st = next(s * m for s in (1, 2, 2.5, 5, 10) if s * m >= raw * (1 - 1e-9))
    bawah = 0 if zero and lo >= 0 else math.floor(lo / st - .3) * st
    if not zero and lo >= 0:
        bawah = max(bawah, 0)
    atas = max(math.ceil(hi / st + .18) * st, 0) if hi > 0 or not zero else 0
    return bawah, atas, st


# ------------------------------------------------------------------ makro & industri
def _bl(k, i):                                                # '2026-01' -> 'Jan-26'; tahun hanya di awal dan Januari
    m = BLN[int(k[5:]) - 1]
    return f"{m}-{k[2:4]}" if i == 0 or k[5:] == "01" else m


def _nm(k):
    return f"{BULAN[int(k[5:]) - 1]} {k[:4]}"


def _belum_penuh(akhir):
    """Data harian yang berhenti sebelum dua hari terakhir bulan itu."""
    if len(akhir) < 10:
        return False
    a = date.fromisoformat(akhir)
    return (a + timedelta(days=2)).month == a.month


def _rentang(ks):
    return f"{_nm(ks[0])}–{_nm(ks[-1])}"


def _tahun_lalu(k):
    return f"{int(k[:4]) - 1}{k[4:]}"


def _turunan(label, vals, jarak, ket, pct_langsung=False):
    """Perubahan tiap titik terhadap `jarak` titik sebelumnya: bahan pemeriksa angka narasi."""
    out = []
    for i in range(jarak, len(vals)):
        a, b = vals[i - jarak], vals[i]
        if a and b is not None and (a > 0) == (b > 0) and not pct_langsung:
            out.append([f"{label[i]} {ket}", round((abs(b) / abs(a) - 1) * 100, 2), "pct"])
    return out


def _f_harga(k, seri, P, **_):
    q = I.kuartalan(seri)
    lab = list(q)[-9:]
    v = [q[x] for x in lab]
    d, u = k["desimal"], lambda x: f"{k.get('awal', '')}{f(x, k['desimal'])}{k.get('akhir', '')}"
    if len(v) < 5:
        return None
    akhir = seri["akhir"]
    belum = len([m for m in seri["bulan"] if f"{(int(m[5:]) - 1) // 3 + 1}Q{m[2:4]}" == lab[-1]]) < 3 or \
        _belum_penuh(akhir)
    a, b = I.kumulatif(seri, P), I.kumulatif(seri, P.same_last_year())
    hit = _turunan(lab, v, 1, "QoQ") + _turunan(lab, v, 4, "YoY")
    z = list(seri["bulan"])[-1]
    hit.append([f"Rata-rata {_nm(z)}", round(seri["bulan"][z][0], 2), "num"])
    t = f"{k['nama']} rata-rata sebesar <b>{u(v[-1])} pada {lab[-1]}</b>, {_beda(v[-1], v[-2], 'QoQ')} dan " \
        f"{_beda(v[-1], v[-5], 'YoY')}."
    if a and b:
        hit += [[f"Rata-rata {P.cum_label}", round(a, 2), "num"], [f"Rata-rata {P.same_last_year().cum_label}",
                round(b, 2), "num"], [f"{P.cum_label} YoY", round((a / b - 1) * 100, 2), "pct"]]
        t += f" Rata-rata {P.cum_label} sebesar {u(a)}, {_beda(a, b, 'YoY')}."
    src = f"Sumber: {k['sumber']}, VSI Research."
    if belum:
        lab[-1] += "*"
        d0 = f"{int(akhir[8:])} {_nm(akhir[:7])}" if len(akhir) == 10 else _nm(akhir)
        src += f" *{lab[-1][:-1]} sampai dengan {d0}."
    return dict(judul=f"{k['judul']}, Rata-rata Kuartalan {lab[0]}–{lab[-1].strip('*')} ({k['satuan']})", sumber=src,
                label=lab, seri=[dict(nama=k["judul"], nilai=v, warna=MERAH)], desimal=d, jenis_nilai="num",
                hitung=hit, teks=[t])


def _f_bulan(k, seri, P, **_):
    """garis_bulan, batang_bulan, persen_bulan, kurs: 13 bulan terakhir."""
    m = I.bulanan(seri, 13)
    ks, sk = list(m), k.get("skala", 1)
    if len(ks) < 6:
        return None
    semua = {a: b[0] * sk for a, b in seri["bulan"].items()}
    v = [m[x] * sk for x in ks]
    d, persen = k["desimal"], k["tampil"] == "persen_bulan"
    u = lambda x: f"{k.get('awal', '')}{f(x, d)}{k.get('akhir', '')}"
    z, lalu = ks[-1], semua.get(_tahun_lalu(ks[-1]))
    src = f"Sumber: {k['sumber']}, VSI Research."
    if _belum_penuh(seri["akhir"]):
        src += f" {_nm(z)} sampai dengan tanggal {int(seri['akhir'][8:])}."
    hit = [] if persen else _turunan(ks, v, 1, "MoM") + _turunan(ks, v, 12, "YoY")
    if persen:
        g = lambda x: f"{'naik' if x >= 0 else 'turun'} sebesar {f(abs(x), d)}% YoY"
        t = f"{k['nama']} <b>{g(v[-1])} pada {_nm(z)}</b>, " \
            f"dibandingkan {'kenaikan' if v[-2] >= 0 else 'penurunan'} sebesar {f(abs(v[-2]), d)}% pada {_nm(ks[-2])}."
        w = {a: b for a, b in semua.items() if a >= AWAL_BULAN}                 # rentang yang tampil di gambar
        hi = max(w, key=lambda a: (w[a], a))
        if hi != z:
            t += f" Dalam periode grafik, pertumbuhan tertinggi terjadi pada {_nm(hi)} sebesar {f(w[hi], d)}%."
    elif k["tampil"] == "kurs":
        arah = "melemah" if v[-1] > v[-2] else "menguat"
        t = f"Rupiah {arah} pada {_nm(z)}. {k['nama']} rata-rata berada di <b>{u(v[-1])}</b>, " \
            f"{_beda(v[-1], v[-2], 'dibandingkan bulan sebelumnya')}"
        t += f" dan {_beda(v[-1], lalu, f'dibandingkan {_nm(_tahun_lalu(z))}')}." if lalu else "."
    else:
        t = f"{k['nama']} {'sebesar' if k['tampil'] == 'batang_bulan' or k.get('akhir') else 'berada di level'} " \
            f"<b>{u(v[-1])} pada {_nm(z)}</b>, dibandingkan {u(v[-2])} pada {_nm(ks[-2])}"
        t += f" dan {u(lalu)} pada {_nm(_tahun_lalu(z))}." if lalu else "."
    if not persen:
        jml = bool(k.get("jumlah"))
        a, b = I.kumulatif(seri, P, jml), I.kumulatif(seri, P.same_last_year(), jml)
        if a and b:
            w = "Total" if jml else "Rata-rata"
            hit += [[f"{w} {P.cum_label}", round(a * sk, 2), "num"], [f"{w} {P.same_last_year().cum_label}",
                    round(b * sk, 2), "num"], [f"{P.cum_label} YoY", round((a / b - 1) * 100, 2), "pct"]]
            t += f" {w} {P.cum_label} sebesar {u(a * sk)}, {_beda(a, b, 'YoY')}."
    garis = k["tampil"] in ("garis_bulan", "kurs")
    if garis:
        src += " Sumbu tidak dimulai dari 0."
    ju = k["judul"] + (", Rata-rata Bulanan" if k["tampil"] == "kurs" else "")
    return dict(judul=f"{ju}, {_rentang(ks)} ({k['satuan']})", sumber=src, label=[_bl(x, i) for i, x in enumerate(ks)],
                seri=[dict(nama=k["judul"], nilai=v, warna=MERAH, tipe="garis" if garis else "batang")], desimal=d,
                sumbu_bebas=garis, jenis_nilai="pct" if persen or k["satuan"] == "%" else "num", hitung=hit, teks=[t])


def _f_inflasi(k, seri, P, semua=None, **_):
    inf, bi = semua.get("ekonomi|ID - Inflation Rate YoY"), semua.get("ekonomi|ID - Interest Rate Decision")
    if not inf or not bi:
        return None
    m = I.bulanan(inf, 13)
    ks = list(m)
    r = {a: b[0] for a, b in bi["bulan"].items()}
    terakhir, rate = None, []
    for x in sorted(set(r) | set(ks)):                        # bulan tanpa rapat memakai suku bunga terakhir
        terakhir = r.get(x, terakhir)
        if x in ks:
            rate.append(terakhir)
    v = [m[x] for x in ks]
    zb = max(r)
    akhir_lalu = [r[x] for x in sorted(r) if x < f"{zb[:4]}-01"]
    t = f"Inflasi {_nm(ks[-1])} tercatat sebesar <b>{f(v[-1], 2)}% YoY</b>, dibandingkan {f(v[-2], 2)}% pada " \
        f"{_nm(ks[-2])}. BI-Rate berada di <b>{f(r[zb], 2)}% pada {_nm(zb)}</b>"
    hit = [[f"BI-Rate {_nm(zb)}", r[zb], "pct"]]
    if akhir_lalu:
        b = round((r[zb] - akhir_lalu[-1]) * 100)
        hit.append([f"Perubahan BI-Rate sejak akhir {int(zb[:4]) - 1} (bps)", abs(b), "pct"])
        t += f", {'naik' if b > 0 else 'turun'} sebesar {abs(b)} bps sejak akhir {int(zb[:4]) - 1}." if b else \
            f", tidak berubah sejak akhir {int(zb[:4]) - 1}."
    else:
        t += "."
    return dict(judul=f"Inflasi dan BI-Rate, {_rentang(ks)} (%)", label=[_bl(x, i) for i, x in enumerate(ks)],
                sumber="Sumber: BPS, Bank Indonesia, VSI Research. Sasaran inflasi 2,5% ± 1%.", desimal=2,
                seri=[dict(nama="Inflasi (YoY)", nilai=v, warna=MERAH, tipe="garis"),
                      dict(nama="BI-Rate (akhir bulan)", nilai=rate, warna=MUDA, tipe="tangga")],
                jenis_nilai="pct", hitung=hit, teks=[t])


def _f_pdb(k, seri, P, semua=None, **_):
    p, c = I.kuartalan(semua.get("ekonomi|ID - GDP Growth Rate YoY")), I.kuartalan(semua.get("industri|Konsumsi RT (PDB)"))
    lab = [x for x in p if x in c][-7:]
    if len(lab) < 5:
        return None
    a, b = [p[x] for x in lab], [c[x] for x in lab]
    banding = "lebih tinggi dibandingkan" if a[-1] > a[-2] else "lebih rendah dibandingkan"
    t = f"Ekonomi Indonesia tumbuh sebesar <b>{f(a[-1], 2)}% YoY pada {lab[-1]}</b>, {banding} {f(a[-2], 2)}% pada " \
        f"{lab[-2]}. Konsumsi rumah tangga tumbuh sebesar {f(b[-1], 2)}% YoY, dibandingkan {f(b[-2], 2)}% pada {lab[-2]}."
    return dict(judul=f"Pertumbuhan PDB dan Konsumsi Rumah Tangga Indonesia, {lab[0]}–{lab[-1]} (% YoY)", label=lab,
                sumber="Sumber: BPS, VSI Research.", desimal=2, jenis_nilai="pct", hitung=[], teks=[t],
                seri=[dict(nama="PDB", nilai=a, warna=MERAH), dict(nama="Konsumsi rumah tangga", nilai=b, warna=MUDA)])


BUAT = {"harga": _f_harga, "kurs": _f_bulan, "garis_bulan": _f_bulan, "batang_bulan": _f_bulan,
        "persen_bulan": _f_bulan, "inflasi": _f_inflasi, "pdb": _f_pdb}
RANK = {"Tinggi": 0, "Sedang": 1, "Rendah": 2}


def _kaitan(kode, ind, k, arah, akar):
    """Kalimat kaitan indikator dengan emiten dari pohon logika (arah pengaruh + akar)."""
    akar = re.sub(r"\s*&\s*", " dan ", akar)
    if not re.match(r"[A-Z]{2}", akar):
        akar = akar[:1].lower() + akar[1:]
    subj = {"Kurs USD/IDR (JISDOR)": "pelemahan rupiah", "BI-Rate": "kenaikan BI-Rate",
            "Inflasi IHK (YoY)": "kenaikan inflasi", "Pertumbuhan PDB riil": "pertumbuhan ekonomi yang lebih tinggi",
            "Konsumsi rumah tangga (PDB)": "konsumsi rumah tangga yang lebih tinggi"}.get(ind)
    if not subj:
        n = k["nama"]
        subj = f"kenaikan {n if re.match(r'[A-Z]{2}|Indeks', n) else n[:1].lower() + n[1:]}"
    if arah == "campuran":
        return f"Bagi {kode}, dampak {subj} terhadap kinerja tidak searah dan berkaitan dengan {akar}."
    kata = set(re.findall(r"\w{4,}", akar.lower()))
    ulang = kata <= set(re.findall(r"\w{4,}", (ind + " " + (k.get("nama") or "") + " kurs").lower()))
    return f"Bagi {kode}, {subj} {'umumnya mendukung' if arah == 'naik' else 'cenderung menekan'} kinerja" + \
        ("." if ulang else f" melalui {akar}.")


def _gabung(kal):
    return " ".join([kal[0]] + [re.sub(r"^Bagi \w+, (.)", lambda m: "Selain itu, " + m.group(1), x) for x in kal[1:]])


def makro_industri(st, kode, P) -> list[dict]:
    s = cfg.SETTINGS.get("indikator") or {}
    kf = I.konfig()
    semua = I.muat(st)
    calon = {}
    for ind, bobot, arah, akar in kf["emiten"].get(kode) or []:
        k = kf["katalog"].get(ind)
        if not k:
            continue
        kal = _kaitan(kode, ind, k, arah, akar)
        if k["id"] in calon:                                  # dua indikator dalam satu grafik (mis. inflasi & BI-Rate)
            calon[k["id"]]["rank"] = min(calon[k["id"]]["rank"], RANK.get(bobot, 1))
            calon[k["id"]]["kaitan"].append(kal)
            continue
        seri = semua.get("jisdor") if k.get("db") == "jisdor" else semua.get(f"{k.get('db')}|{k.get('tab')}")
        if k.get("db") and not I.masih_baru(seri, int(s.get("maks_umur_hari", 150))):
            continue
        aneh = I.janggal(seri["bulan"], AWAL_BULAN) if k.get("cek_janggal") else []
        if aneh:
            log.warning("%s: data janggal tidak dipakai: %s", ind, aneh)
            seri = {**seri, "bulan": {a: b for a, b in seri["bulan"].items() if a not in aneh}}
        try:
            fig = BUAT[k["tampil"]](k, seri, P, semua=semua)
            if fig:
                fig["sebut"] = k.get("nama")
                gambar.indikator(fig, k, seri, semua)
                if aneh:
                    fig["sumber"] += f" Tidak ditampilkan karena datanya janggal di sumber: {', '.join(map(_nm, aneh))}."
        except Exception as e:
            log.warning("%s: grafik '%s' gagal: %s", kode, ind, e)
            fig = None
        if fig:
            calon[k["id"]] = {**fig, "id": k["id"], "bagian": k["bagian"], "rank": RANK.get(bobot, 1), "kaitan": [kal]}
    n = int(s.get("maks_per_bagian", 4))
    pilih = []
    for b in ("makro", "industri"):
        pilih += sorted([c for c in calon.values() if c["bagian"] == b and c["rank"] < 2], key=lambda c: c["rank"])[:n]
    if len(pilih) % 2:                                        # bobot Rendah hanya untuk melengkapi pasangan halaman
        pilih += [c for c in calon.values() if c["rank"] == 2][:1]
        pilih.sort(key=lambda c: c["bagian"] != "makro")
    for c in pilih:
        c["teks"] = c["teks"] + [_gabung(c.pop("kaitan"))]
    return pilih


# ------------------------------------------------------------------ keuangan (8 kuartal)
def kuartal8(P):
    out = [P]
    while len(out) < 8:
        out.insert(0, out[0].prev())
    return out


def deret(data, P, key, stok=False, ps=None) -> list:
    """Nilai per kuartal (atau posisi akhir kuartal), sama dengan kolom tabel laporan: kuartal tahun lalu memakai angka
    pembanding laporan tahun berikutnya bila ada. ps = daftar kuartal lain (bawaan 8 kuartal)."""
    from bot2_extractor.metrics import Calc
    out = []
    for p in ps or kuartal8(P):
        v = None
        nx = type(p)(p.year + 1, p.idx)
        for q, i in ((nx, 2), (p, 4)):
            if q > P or q.key not in data["periods"]:
                continue
            c = Calc(data, q)
            v = (c.stock(key) if stok else c.flow(key))[i]
            if v is not None:
                break
        out.append(v)
    return out


def _potong(lab, *seri):
    """Buang kuartal awal yang datanya belum ada; None bila tersisa kurang dari 5 kuartal atau ada yang bolong."""
    i = 0
    while i < len(lab) and any(s[i] is None for s in seri):
        i += 1
    if len(lab) - i < 5 or any(x is None for s in seri for x in s[i:]):
        return None
    return lab[i:], [s[i:] for s in seri]


def _gerak(nama, v, qoq, yoy, cur, lab, laba=False):
    """Kalimat pergerakan satu pos untuk kuartal terakhir."""
    q, q1, q4 = lab[-1], lab[-2], lab[-5]
    if v < 0:
        s = f"Rugi bersih {q} sebesar <b>{uang(v, cur)}</b>" if laba else \
            f"{nama} {q} tercatat <b>negatif {uang(v, cur)}</b>"
        return s + (f", dibandingkan {_posisi(yoy, cur, laba)} pada {q4}." if yoy is not None else ".")
    if _lazim(v, yoy):
        s = f"{nama} {q} <b>{_beda(v, yoy, 'YoY')} menjadi {uang(v, cur)}</b>"
        return s + (f", dan {_beda(v, qoq, 'QoQ')}." if _lazim(v, qoq) else f", dari {_posisi(qoq, cur, laba)} pada {q1}.")
    s = f"{nama} {q} mencapai <b>{uang(v, cur)}</b>"
    return s + (f", dibandingkan {_posisi(yoy, cur, laba)} pada {q4}." if yoy is not None else ".")


def _posisi(v, cur, laba):
    return (("laba sebesar " if v >= 0 else "rugi sebesar ") if laba else ("" if v >= 0 else "negatif ")) + uang(v, cur)


def _kum(data, P, key):
    from bot2_extractor.metrics import Calc
    v = Calc(data, P).flow(key)
    return v[1], v[0]


def _hit_kum(nama, data, P, key, div):
    """Nilai kumulatif dan pertumbuhannya, untuk pemeriksa angka."""
    a, b = _kum(data, P, key)
    out = [[f"{nama} {p.cum_label}", round(v / div, 4), "amt"] for p, v in ((P, a), (P.same_last_year(), b)) if v]
    return out + ([[f"{nama} {P.cum_label} YoY", round((abs(a) / abs(b) - 1) * 100, 2), "pct"]] if a and b and
                  (a > 0) == (b > 0) else [])


def _kalimat_kum(nama, data, P, key, cur, laba=False):
    a, b = _kum(data, P, key)
    if a is None or P.idx == 0:
        return ""
    if _lazim(a, b):
        return f" Secara kumulatif, {nama} {P.cum_label} {_beda(a, b, 'YoY')} menjadi {uang(a, cur)}."
    s = f" Secara kumulatif, {nama} {P.cum_label} {'mencapai' if a >= 0 else 'negatif'} {uang(a, cur)}"
    return s + (f", dibandingkan {_posisi(b, cur, laba)} pada {P.same_last_year().cum_label}." if b is not None else ".")


def _fig(id_, judul, lab, seri, cur, div, teks, sumber, jenis="amt", desimal=None, **k):
    vals = [x for s in seri for x in s["nilai"] if x is not None]
    if desimal is None:
        desimal = 1 if cur != "IDR" or max(map(abs, vals)) < 100 else 0
    hit = []
    if jenis == "amt" and not k.get("tanpa_tumbuh"):
        for s in seri:
            hit += [[f"{s['nama']} {a}", b, c] for a, b, c in
                    _turunan(lab, s["nilai"], 1, "QoQ") + _turunan(lab, s["nilai"], 4, "YoY")]
    hit += k.pop("hitung", [])
    k.pop("tanpa_tumbuh", None)
    return dict(id=id_, bagian="keuangan", judul=judul, label=lab, seri=seri, desimal=desimal, jenis_nilai=jenis,
                hitung=hit, teks=[t.strip() for t in teks if t.strip()], sumber=sumber, **k)


def _bagi(v, div):
    return [None if x is None else x / div for x in v]


def _laba(data, P, kode, cur, div, sat, src, rev="revenue", nama="Pendapatan"):
    lab = [p.q_label for p in kuartal8(P)]
    d = _potong(lab, deret(data, P, rev), deret(data, P, "net_profit"))
    if not d:
        return None
    lab, (a, b) = d
    t1 = _gerak(nama, a[-1], a[-2], a[-5], cur, lab) + _kalimat_kum(nama.lower(), data, P, rev, cur)
    t2 = _gerak("Laba bersih", b[-1], b[-2], b[-5], cur, lab, True) + _kalimat_kum("laba bersih", data, P, "net_profit",
                                                                                  cur, True)
    op, x = deret(data, P, "operating_profit"), [p.q_label for p in kuartal8(P)]
    hit = [[f"Laba usaha {x[i]}", round(op[i] / div, 4), "amt"] for i in range(3, 8) if op[i]]
    hit += [[f"Laba usaha {x[7]} {n}", round((op[7] / op[i] - 1) * 100, 2), "pct"] for n, i in (("YoY", 3), ("QoQ", 6))
            if op[7] and op[i] and op[i] > 0]
    return _fig("pendapatan_laba", f"{nama.title()} dan Laba Bersih {kode} per Kuartal, {lab[0]}–{lab[-1]} ({sat})", lab,
                [dict(nama=nama, nilai=[x / div for x in a], warna=MERAH),
                 dict(nama="Laba bersih", nilai=[x / div for x in b], warna=MUDA)], cur, div, [t1, t2],
                src + " Kuartalan dihitung dari selisih laporan kumulatif.", berdampingan=True,
                hitung=hit + _hit_kum(nama, data, P, rev, div) + _hit_kum("Laba bersih", data, P, "net_profit", div),
                panjang=lambda ps: [_bagi(deret(data, P, k, ps=ps), div) for k in (rev, "net_profit")])


def _persen_teks(nama, v, lab):
    return f"{nama} berada di {f(v[-1])}% pada {lab[-1]}, dibandingkan {f(v[-2])}% pada {lab[-2]} dan {f(v[-5])}% pada {lab[-5]}."


def _garis_persen(id_, judul, pasangan, lab, cur, div, src, panjang):
    ada = [(n, v) for n, v in pasangan if v and _potong(lab, v)]
    if not ada:
        return None
    d = _potong(lab, *[v for _, v in ada])
    if not d:
        return None
    lab, vs = d
    if max(abs(x) for v in vs for x in v) > 300:              # margin tidak bermakna (basis pendapatan sangat kecil)
        return None
    seri = [dict(nama=n, nilai=v, warna=c, tipe="garis") for (n, _), v, c in zip(ada, vs, WARNA)]
    t = [_persen_teks(s["nama"], s["nilai"], lab) for s in seri]
    semua = [x for v in vs for x in v]
    bebas = min(semua) > 0 and max(semua) - min(semua) < .35 * max(semua)
    hit = [[f"{s['nama']} {lab[i]} vs {lab[i - j]} (bps)", abs(round((s["nilai"][i] - s["nilai"][i - j]) * 100)), "pct"]
           for s in seri for j in (1, 4) for i in range(j, len(lab))]
    return _fig(id_, judul.format(a=lab[0], b=lab[-1]), lab, seri, cur, div, [t[0], " ".join(t[1:])],
                src + (" Sumbu tidak dimulai dari 0." if bebas else ""), "pct", 1, hitung=hit, sumbu_bebas=bebas,
                panjang=lambda ps: [panjang(ps)[s["nama"]] for s in seri])


def _margin(data, P, kode, cur, div, src):
    nama = {"Margin laba kotor": "gross_profit", "Margin laba usaha": "operating_profit", "Margin laba bersih": "net_profit"}

    def m(ps):
        rev = deret(data, P, "revenue", ps=ps)
        return {n: [None if x is None or not r or r <= 0 else x / r * 100 for x, r in
                    zip(deret(data, P, k, ps=ps), rev)] for n, k in nama.items()}
    ps = kuartal8(P)
    return _garis_persen("margin", f"Margin Laba {kode} per Kuartal, {{a}}–{{b}} (%)", list(m(ps).items()),
                         [p.q_label for p in ps], cur, div, src, m)


def _nama_segmen(names):
    """Buang awalan yang sama, mis. 'Penjualan perhiasan - Grosir' dan '... - Toko' -> 'Grosir', 'Toko'."""
    awal = {}
    for n in names:
        if " - " in n:
            awal.setdefault(n.rsplit(" - ", 1)[0], []).append(n)
    out = {}
    for n in names:
        p = n.rsplit(" - ", 1)
        x = p[1] if len(p) == 2 and len(awal[p[0]]) > 1 else n
        x = re.sub(r"\s+", " ", re.sub(r"\b([Bb])atubara\b", r"\1atu bara", x)).strip()
        if len(x) > 30:                                       # dipotong di batas kata
            x = re.sub(r"(\s+(dan|atau|atas|dari|untuk))?[ ,&-]*$", "", x[:30].rsplit(" ", 1)[0]) + "…"
        out[n] = x[:1].upper() + x[1:]
    return out


def _segmen(data, P, kode, cur, div, sat, src):
    return _segmen_dari("rev_seg", data, P, kode, cur, div, sat, src) or \
        _segmen_dari("seg_rev", data, P, kode, cur, div, sat, src)


def _segmen_dari(pre, data, P, kode, cur, div, sat, src):
    from bot2_extractor.metrics import Calc
    c = Calc(data, P)
    kum = {k: c.flow(k) for k in c.keys_with(pre)}
    kum = {k: v for k, v in kum.items() if v[1]}
    tot, tot0 = _kum(data, P, "revenue")
    if len(kum) < 2 or not tot or abs(sum(v[1] for v in kum.values()) / tot - 1) > .02:
        return None
    nm = data.get("names") or {}
    asli = {k: nm.get(k.split("::", 1)[1], k.split("::", 1)[1]) for k in kum}
    pendek = _nama_segmen(asli.values())
    urut = sorted(kum, key=lambda k: -kum[k][1])
    besar = [k for k in urut if not asli[k].lower().startswith("lain")]
    top, sisa = besar[:3], [k for k in urut if k not in besar[:3]]
    if len(sisa) == 1 and not asli[sisa[0]].lower().startswith("lain"):
        nama_sisa = pendek[asli[sisa[0]]]
    else:
        nama_sisa = "Lainnya"
    k0, (a, b) = top[0], (kum[top[0]][1], kum[top[0]][0])
    t1 = f"{pendek[asli[k0]]} menyumbang <b>{f(a / tot * 100)}% dari pendapatan {P.cum_label}</b> sebesar {uang(a, cur)}"
    t1 += f", {_beda(a, b, 'YoY')}." if _lazim(a, b) else f", dari {uang(b, cur)} pada {P.same_last_year().cum_label}." \
        if b else "."
    hit = [[f"Porsi {pendek[asli[k]]} {P.cum_label}", round(kum[k][1] / tot * 100, 2), "pct"] for k in urut]
    hit += [[f"Porsi {pendek[asli[k]]} {P.same_last_year().cum_label}", round(kum[k][0] / tot0 * 100, 2), "pct"]
            for k in urut if kum[k][0] and tot0]
    hit += [[f"{pendek[asli[k]]} {P.cum_label} YoY", round((kum[k][1] / kum[k][0] - 1) * 100, 2), "pct"] for k in urut
            if kum[k][0]]
    hit += [[f"{pendek[asli[k]]} {x}", round(kum[k][i] / div, 4), "amt"] for k in urut
            for x, i in ((P.cum_label, 1), (P.same_last_year().cum_label, 0)) if kum[k][i]]
    lain = [k for k in besar if k != k0 and kum[k][0]]
    t2 = ""
    if lain:
        k1 = max(lain, key=lambda k: abs(kum[k][1] - kum[k][0]))
        a, b = kum[k1][1], kum[k1][0]
        t2 = (f"Perubahan terbesar di luar penyumbang utama berasal dari {pendek[asli[k1]]}, yang "
              + (f"{_beda(a, b, 'YoY')} menjadi {uang(a, cur)}" if _lazim(a, b) else
                 f"menjadi {uang(a, cur)} dari {uang(b, cur)} pada {P.same_last_year().cum_label}")
              + f", dengan porsi {f(a / tot * 100)}% dari pendapatan.")
    lab, rev = [p.q_label for p in kuartal8(P)], deret(data, P, "revenue")
    q = {k: deret(data, P, k) for k in kum}
    semua = {k for p in data["periods"].values() for s in ("cur", "prior") for k in p.get(s) or {}
             if k.startswith(pre + "::")}
    q.update({k: deret(data, P, k) for k in semua - set(q)})
    ok = [i for i in range(8) if rev[i] and abs(sum(v[i] or 0 for v in q.values()) / rev[i] - 1) < .01
          and all((v[i] or 0) >= -.005 * rev[i] for v in q.values())
          and all((q[k][i] or 0) >= 0 for k in top)]
    for k in urut[:6]:                                        # kuartal terakhir tiap segmen: nilai, porsi, YoY, QoQ
        v = q[k]
        if v[7] and rev[7]:
            n = pendek[asli[k]]
            hit += [[f"{n} {lab[7]}", round(v[7] / div, 4), "amt"],
                    [f"Porsi {n} {lab[7]}", round(v[7] / rev[7] * 100, 2), "pct"]]
            hit += [[f"{n} {lab[7]} {x}", round((v[7] / v[i] - 1) * 100, 2), "pct"] for x, i in (("YoY", 3), ("QoQ", 6))
                    if i in ok and v[i] and v[i] > 0]
    if ok and ok[-1] == 7 and len(ok) >= 5 and ok == list(range(ok[0], 8)):
        seri = [dict(nama=pendek[asli[k]], nilai=[(q[k][i] or 0) / div for i in ok], warna=w) for k, w in zip(top, WARNA)]
        rest = [(rev[i] - sum(q[k][i] or 0 for k in top)) / div for i in ok]
        if len(kum) > len(top) and any(round(x, 1) for x in rest):
            seri.append(dict(nama=nama_sisa, nilai=[max(x, 0) for x in rest], warna=PUDAR))
        lab = [lab[i] for i in ok]
        return _fig("segmen", f"Pendapatan {kode} menurut Segmen, {lab[0]}–{lab[-1]} ({sat})", lab, seri, cur, div,
                    [t1, t2], src + " Kuartalan dihitung dari selisih laporan kumulatif.", tumpuk=True, hitung=hit,
                    panjang=lambda ps: _segmen_panjang(data, P, pre, top, len(seri) > len(top), div, ps))
    pakai = [k for k in urut if kum[k][1] > 0 and (kum[k][0] or 0) >= 0][:5]
    if len(pakai) < 2:
        return None
    pl, pn = P.same_last_year().cum_label, P.cum_label
    return _fig("segmen", f"Pendapatan {kode} menurut Segmen, {pl} dan {pn} ({sat})", [pendek[asli[k]] for k in pakai],
                [dict(nama=pl, nilai=[None if kum[k][0] is None else kum[k][0] / div for k in pakai], warna=MUDA),
                 dict(nama=pn, nilai=[kum[k][1] / div for k in pakai], warna=MERAH)], cur, div, [t1, t2], src,
                hitung=hit, tanpa_tumbuh=True)


def _segmen_panjang(data, P, pre, top, ada_sisa, div, ps):
    """Deret segmen untuk gambar. Kuartal yang jumlah segmennya tidak sama dengan pendapatan (mis. nama segmen berubah)
    dikosongkan utuh, bukan digambar sebagian."""
    kunci = {k for p in data["periods"].values() for s in ("cur", "prior") for k in p.get(s) or {}
             if k.startswith(pre + "::")}
    rev, q = deret(data, P, "revenue", ps=ps), {k: deret(data, P, k, ps=ps) for k in kunci}
    out = [[] for _ in range(len(top) + ada_sisa)]
    for i, r in enumerate(rev):
        v = {k: x[i] or 0 for k, x in q.items()}
        ok = r and abs(sum(v.values()) / r - 1) < .01 and all(x >= -.005 * r for x in v.values()) and \
            all(v[k] >= 0 for k in top) and v[top[0]] > 0
        utama = sum(v[k] for k in top)
        isi = [v[k] / div for k in top] + ([max(r - utama, 0) / div] if ada_sisa else []) if ok else [None] * len(out)
        if ok and not ada_sisa and abs(utama / r - 1) >= .01:
            isi = [None] * len(out)
        for o, x in zip(out, isi):
            o.append(x)
    return out


def _kas(data, P, kode, cur, div, sat, src):
    lab = [p.q_label for p in kuartal8(P)]

    def capex(ps=None):
        c = deret(data, P, "cf_capex", ps=ps)
        return [None if x is None else abs(x) if x < 0 and all((y or 0) <= 0 for y in c) else x for x in c]
    cfo, cap = deret(data, P, "cf_cfo"), capex()
    d = _potong(lab, cfo, cap) if all(x is None or x >= 0 for x in cap) else None
    dua = d is not None
    d = d or _potong(lab, cfo)
    if not d:
        return None
    lab, vs = d
    seri = [dict(nama="Arus kas operasi", nilai=[x / div for x in vs[0]], warna=MERAH)]
    a = vs[0]
    t1 = _gerak("Arus kas operasi", a[-1], a[-2], a[-5], cur, lab) + _kalimat_kum("arus kas operasi", data, P, "cf_cfo", cur)
    t2 = ""
    if dua:
        seri.append(dict(nama="Belanja modal", nilai=[x / div for x in vs[1]], warna=MUDA))
        k, k0 = (abs(x) if x is not None else None for x in _kum(data, P, "cf_capex"))
        o = _kum(data, P, "cf_cfo")[0]
        if k:
            t2 = f"Belanja modal {P.cum_label} " + (f"{_beda(k, k0, 'YoY')} menjadi {uang(k, cur)}" if _lazim(k, k0) else
                                                     f"sebesar {uang(k, cur)}")
            t2 += ", masih tertutup oleh arus kas operasi pada periode yang sama." if o and o >= k else \
                ", lebih besar daripada arus kas operasi pada periode yang sama." if o is not None else "."
    return _fig("arus_kas", f"Arus Kas Operasi{' dan Belanja Modal' if dua else ''} {kode} per Kuartal, "
                f"{lab[0]}–{lab[-1]} ({sat})", lab, seri, cur, div, [t1, t2],
                src + " Kuartalan dihitung dari selisih laporan kumulatif.",
                hitung=_hit_kum("Arus kas operasi", data, P, "cf_cfo", div) +
                (_hit_kum("Belanja modal", data, P, "cf_capex", div) if dua else []),
                panjang=lambda ps: [_bagi(deret(data, P, "cf_cfo", ps=ps), div)] + ([_bagi(capex(ps), div)] if dua else []))


def _bank(data, P, kode, cur, div, sat, src):
    from bot2_extractor import metrics
    lab = [p.q_label for p in kuartal8(P)]
    syariah = (data.get("template") or "") == "bank_sharia"
    kr, dpk = "Pembiayaan" if syariah else "Kredit", "Dana pihak ketiga"
    out = []
    lo, dp = deret(data, P, "bs_loans", True), deret(data, P, "bs_deposits", True)
    d = _potong(lab, lo, dp)
    if d:
        L, (a, b) = d
        big = cur == "IDR" and max(a) >= 1e13
        dv, un, ds = (1e12, "Rp triliun", 1) if big else (div, sat, None)
        t = [f"{n} per akhir {L[-1]} <b>{_beda(v[-1], v[-5], 'YoY')} menjadi {uang(v[-1], cur)}</b>, dan "
             f"{_beda(v[-1], v[-2], 'QoQ')}." for n, v in ((kr, a), (dpk, b))]
        out.append(_fig("kredit_dpk", f"{kr} dan Dana Pihak Ketiga {kode}, {L[0]}–{L[-1]} ({un})", L,
                        [dict(nama=kr, nilai=[x / dv for x in a], warna=MERAH),
                         dict(nama=dpk, nilai=[x / dv for x in b], warna=MUDA)], cur, dv, t, src, desimal=ds, pembagi=dv,
                        panjang=lambda ps: [_bagi(deret(data, P, k, True, ps), dv) for k in ("bs_loans", "bs_deposits")]))
    simpan = {}

    def rasio(ps):
        for p in ps:
            if p.key in simpan:
                continue
            m = {}
            if p.key in data["periods"]:
                try:
                    m = metrics.build(data, p)["m"]
                except Exception as e:
                    log.info("%s %s: rasio bank tidak terhitung: %s", kode, p.label, e)
            simpan[p.key] = {}
            for k in ("r_nim", "r_coc", "r_casa", "r_ldr"):
                e = m.get("r_nim_est" if k == "r_nim" and "r_nim_est" in m else k) or {}
                v = (e.get("vals") or [None] * 5)[4]
                simpan[p.key][k] = None if v is None else v * 100
        return {k: [simpan[p.key][k] for p in ps] for k in ("r_nim", "r_coc", "r_casa", "r_ldr")}
    r = rasio(kuartal8(P))
    pj = lambda nama: lambda ps: {n: rasio(ps)[k] for n, k in nama.items()}
    nim = {"NIM (estimasi)": "r_nim", "Cost of credit (disetahunkan)": "r_coc"}
    casa = {"Rasio CASA": "r_casa", "FDR" if syariah else "LDR": "r_ldr"}
    est = " NIM adalah estimasi: pendapatan bunga bersih kuartalan disetahunkan dibagi rata-rata aset produktif."
    out.append(_garis_persen("nim_coc", f"NIM dan Cost of Credit {kode} per Kuartal, {{a}}–{{b}} (%)",
                             [(n, r[k]) for n, k in nim.items()], lab, cur, div, src + est, pj(nim)))
    out.append(_garis_persen("casa_ldr", f"CASA dan {'FDR' if syariah else 'LDR'} {kode} per Akhir Kuartal, {{a}}–{{b}} (%)",
                             [(n, r[k]) for n, k in casa.items()], lab, cur, div, src, pj(casa)))
    out.append(_laba(data, P, kode, cur, div, sat, src, "nii",
                     "Pendapatan bagi hasil bersih" if syariah else "Pendapatan bunga bersih"))
    return out


def keuangan(data, P) -> list[dict]:
    kode, cur = data["ticker"], data.get("currency", "IDR")
    div = unit_info(cur)[0]
    sat = {"IDR": "Rp miliar", "USD": "US$ juta"}.get(cur, f"{cur} juta")
    src = f"Sumber: Laporan Keuangan Perusahaan ({kode}), VSI Research."
    if (data.get("template") or "").startswith("bank"):
        out = _bank(data, P, kode, cur, div, sat, src)
    else:
        out = [_laba(data, P, kode, cur, div, sat, src), _margin(data, P, kode, cur, div, src),
               _segmen(data, P, kode, cur, div, sat, src), _kas(data, P, kode, cur, div, sat, src)]
    out = [x for x in out if x]
    for x in out:
        gambar.keuangan(x, P, x.pop("panjang", None))
    return out


def lengkapi_riwayat(data) -> dict:
    """Salinan data dengan periode lama dari `data_riwayat` (untuk kuartal pertama grafik); tidak mengubah gudang data."""
    try:
        from bot2_extractor import history
        h = history.load(data["ticker"])
        if h.get("periods") and (h.get("currency") or data.get("currency")) == data.get("currency"):
            return {**data, "names": {**h.get("names", {}), **(data.get("names") or {})},
                    "periods": {**h["periods"], **data["periods"]}}
    except Exception as e:
        log.info("%s: data riwayat tidak dipakai: %s", data.get("ticker"), e)
    return data


def susun(st, data, P) -> list[dict]:
    """Semua grafik laporan, sudah bernomor. Bagian yang gagal dilewati (dicatat di log), laporan tetap jalan."""
    out = []
    for nama, fn in (("makro/industri", lambda: makro_industri(st, data["ticker"], P)),
                     ("keuangan", lambda: keuangan(lengkapi_riwayat(data), P))):
        try:
            out += fn()
        except Exception as e:
            log.warning("%s %s: grafik %s gagal: %s", data["ticker"], P.label, nama, e, exc_info=True)
    for i, x in enumerate(out, 1):
        x["no"] = i
        x["kepala"], a = gambar.kepala(x), gambar.alur(x)
        x["teks"] = ([a] if a else []) + x["teks"]
    return out


def paket(figs) -> list[dict]:
    """Versi ringkas untuk paket Claude Duet (bahan teks dan pemeriksa angka). `seri` = 8 kuartal / 13 bulan terakhir;
    tertinggi dan terendah sepanjang gambar ada di `hitung`."""
    return [{"id": x["id"], "bagian": BAGIAN[x["bagian"]], "judul": x["judul"], "label": x["label"],
             "jenis_nilai": x["jenis_nilai"], **({"pembagi": x["pembagi"]} if x.get("pembagi") else {}),
             "seri": {s["nama"]: [None if v is None else round(v, 2 if abs(v) >= 100 else 4) for v in s["nilai"]] for s in x["seri"]},
             "hitung": x["hitung"], "judul_bot": x.get("kepala", ""), "teks_bot": x["teks"]} for x in figs]
