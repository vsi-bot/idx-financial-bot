"""Jembatan bot <-> Claude Duet lewat folder Drive `_Sistem/_ClaudeDuet`.

  antrean/KODE_PERIODE.json   paket bahan ringkas dari bot (angka, fakta terverifikasi, slot alasan, aturan)
  hasil/KODE_PERIODE.json     narasi Duet (isi Bahasa Indonesia + judul Inggris, versi 2) -> diperiksa bot
  hasil/_ditolak/             narasi yang gagal pemeriksaan; paketnya diperbarui dengan 'evaluasi_sebelumnya'
                              sehingga Duet menulis ulang (C23)
  evaluasi/*.json             masukan Duet untuk bot -> Pelacak Masalah (+ tindakan otomatis yang aman)

Claude Duet HANYA menulis narasi. Semua angka di narasi wajib berasal dari paket (toleransi 5%); alasan dari luar
laporan keuangan wajib bernomor catatan kaki. Narasi yang tidak lolos tidak dipakai (laporan memakai versi bot)
dan dicatat di Pelacak Masalah.
"""
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from core import config as cfg

log = logging.getLogger(__name__)
DIR = f"{cfg.FOLDERS['system']}/_ClaudeDuet"
VERSION = 2
TOL = 0.05                 # toleransi nominal (aturan 5%)
BANNED = re.compile(r"\b(AI|A\.I\.|Claude|ChatGPT|Gemini|kecerdasan buatan|artificial intelligence|otomatis|"
                    r"automatically generated|rekomendasi|recommendation|target harga|target price|BUY|SELL|HOLD)\b",
                    re.I)
SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
MARK_RE = re.compile(f"([{SUP}]+)⁾")


def enabled_for(ticker: str, st=None) -> bool:
    c = cfg.SETTINGS.get("claude_duet", {}) or {}
    t = [str(x).strip().upper() for x in (c.get("tickers") or []) if str(x).strip()]
    if "ALL" in t or ticker.upper() in t:
        return True
    try:                                           # emiten rilis awal (data lengkap) selalu masuk antrean Duet
        from core import rilis_lengkap
        if ticker.upper() in rilis_lengkap.selected(st):
            return True
    except Exception:
        pass
    n = int(c.get("top_mcap") or 0)
    if n <= 0 or st is None:
        return False
    return ticker.upper() in top_by_mcap(st, n)


_TOP = {}


def top_by_mcap(st, n: int) -> set:
    """N emiten watchlist dengan kapitalisasi pasar terbesar (harga terakhir x saham tercatat)."""
    if n in _TOP:
        return _TOP[n]
    try:
        from core import market
        mc = market.load_cache(st)
        caps = {}
        for code, days in (mc.get("px") or {}).items():
            if days:
                last = days[max(days)]
                if isinstance(last, (list, tuple)) and len(last) > 1 and last[0] and last[1]:
                    caps[code] = last[0] * last[1]
        _TOP[n] = set(sorted(caps, key=caps.get, reverse=True)[:n])
    except Exception as e:
        log.info("top_mcap tidak terhitung: %s", e)
        _TOP[n] = set()
    return _TOP[n]


def queue(st, data: dict, P, table: dict, paras: list, title: str) -> bool:
    """Siapkan paket bahan untuk Duet (dipanggil setelah rilis tabel). Gagal = dicatat, rilis tetap jalan."""
    return write_package(st, prepare(st, data, P, table, paras, title))


def prepare(st, data: dict, P, table: dict, paras: list, title: str, segar: bool = False) -> dict:
    """Paket bahan tanpa menulis apa pun. segar = fakta dibaca langsung dari berkasnya, bukan dari indeks."""
    from core import docs, market, stockdata
    facts = docs.load_facts(st, data["ticker"], P, segar=segar, profil=True) or []
    try:
        info = stockdata.info(data, stockdata.load(st), market.load_cache(st))
    except Exception as e:
        log.info("%s: stock info belum lengkap: %s", data["ticker"], e)
        info = {}
    try:                                           # persen dihitung dari angka penuh, sama dengan tabel PDF/Word
        from bot2_extractor import metrics
        from bot3_narrator import narrative
        t2 = metrics.build(data, P, exact=True)
        title2, paras2, _ = narrative.build(t2, data)
        table, title, paras = t2, title2, paras2
    except Exception as e:
        log.warning("%s: paket memakai angka tabel Discord: %s", data["ticker"], e)
    hl = [title] + [p for p in paras if p and not p.startswith("**Perlu")]
    try:                                           # NIM versi emiten (sama dengan yang tampil di laporan)
        from bot3_narrator import report_v2
        report_v2.apply_company_nim(st, data, P, table)
    except Exception as e:
        log.info("%s: NIM emiten tidak dipakai di paket: %s", data["ticker"], e)
    pkg = build_package(data, P, table, info, facts, hl)
    tambah_grafik(st, data, P, pkg)
    return pkg


def refresh_packages(st) -> list[str]:
    """Paket narasi yang sudah ada di antrean dibuat ulang dengan angka terbaru; hasil Duet yang angkanya tidak lagi
    cocok dikembalikan untuk ditulis ulang (riwayat evaluasi dipertahankan)."""
    from bot2_extractor import metrics, store
    from core.periods import Period
    folder, out = st.folder(f"{DIR}/antrean"), []
    for f in st.list(folder):
        m = re.fullmatch(r"([A-Z]{4})_(\w+)\.json", f["name"])
        if not m:
            continue
        kode, P = m.group(1), Period.parse_label(m.group(2))
        try:
            old = json.loads(Path(st.download(f["id"], cfg.WORK_DIR / f"lama_{f['name']}")).read_text(encoding="utf-8"))
            data = store.load(kode)
            queue(st, data, P, metrics.build(data, P), [], "")
            new = st.find(folder, f["name"])
            pkg = json.loads(Path(st.download(new["id"], cfg.WORK_DIR / f"baru_{f['name']}")).read_text(encoding="utf-8"))
            if old.get("evaluasi_sebelumnya"):
                pkg["evaluasi_sebelumnya"] = old["evaluasi_sebelumnya"]
                write_package(st, pkg)
            res, why = read_result(st, kode, P, pkg)
            if res:
                out.append(f"{kode} {P.label}: paket diperbarui, narasi masih cocok")
            elif why in ("belum ada narasi Duet", "folder hasil belum ada"):
                out.append(f"{kode} {P.label}: paket diperbarui, menunggu narasi")
            else:
                send_back(st, kode, P, pkg, why)
                out.append(f"{kode} {P.label}: narasi dikembalikan untuk ditulis ulang ({why[:160]})")
        except Exception as e:
            log.warning("%s: paket gagal diperbarui: %s", f["name"], e)
            out.append(f"{kode} {P.label}: gagal ({e})")
    return out


def key(kode, P):
    return f"{kode}_{P.label}"


# ------------------------------------------------------------------ paket bahan
def _round(v, nd=4):
    return None if v is None else (round(v, nd) if isinstance(v, float) else v)


def build_package(data: dict, P, table: dict, info: dict, facts: list, highlight: list) -> dict:
    """Paket ringkas (hemat token): angka dalam satuan tampilan, pertumbuhan dalam %, fakta terverifikasi bernomor."""
    from bot2_extractor import statements
    from core.fmt import unit_info, unit_header
    cur = data.get("currency", "IDR")
    div = unit_info(cur)[0]
    v = table["view"]
    rows = []
    for r in v["rows"]:
        if r.get("kind") == "sec":
            rows.append({"bagian": r["label_en"]})
            continue
        if r.get("fmt") == "x":
            continue
        scale = 100 if r.get("fmt") == "pct" else 1 / div
        rows.append({"k": r.get("key"), "pos": r["label_en"],
                     "nilai": [None if x is None else round(x * scale, 2) for x in r["vals"]],
                     "tumbuh_pct": [None if not isinstance(g, (int, float)) else
                                    (round(g * 100, 1) if r.get("fmt") != "pct" else round(g / 100, 1))
                                    for g in r.get("growth") or []]})
    ratios = []                                   # rasio utama 5 kolom (sama dengan Performance Summary), dalam %
    for r in table.get("rows") or []:
        if r.get("fmt") == "pct" and r.get("key") and r.get("vals") and r["vals"][1] is not None:
            ratios.append({"k": r["key"], "pos": r["label"],
                           "nilai": [None if x is None else round(x * 100, 2) for x in r["vals"]]})
    st3 = statements.build(data, P)
    def _g(a, b):
        return None if a in (None, 0) or b is None else round((b / a - 1) * 100 * (1 if a > 0 else -1), 1)
    tiga = [{"laporan": s["title"], "kolom": s["cols"] + ["YoY %", "vs FY %"],
             "baris": [[x["label"]] + [None if y is None else round(y / div, 1) for y in x["vals"]]
                       + ([_g(x["vals"][2], x["vals"][3]),
                           _g(x["vals"][1], x["vals"][3]) if s["title"] == "Balance Sheet" else None]
                          if len(x["vals"]) == 4
                          else [_g(x["vals"][0], x["vals"][1]), None])
                       for x in s["rows"]]}
            for s in st3["sections"]]
    slots = []                                   # komponen yang berubah besar: Duet wajib mencari alasannya
    for r in v["rows"]:
        g = (r.get("growth") or [None])[0]
        if r.get("kind") != "sec" and r.get("fmt") == "num" and isinstance(g, float) and abs(g) >= 0.05:
            slots.append({"pos": r["label_en"], "yoy_pct": round(g * 100, 1)})
    pkg = {
        "versi": VERSION, "kode": data["ticker"], "nama": data.get("name"), "periode": P.label,
        "templat": data["template"], "mata_uang": cur, "satuan": unit_header(cur), "pembagi": div,
        "kolom_tabel": v["cols"],
        "tabel": rows, "tiga_laporan": tiga,
        "rasio_utama": {"kolom": table.get("cols"), "baris": ratios},
        "saham": {k: _round(info.get(k)) for k in ("price", "price_date", "shares", "mcap", "per", "pbv",
                                                   "free_float", "low52", "high52") if info.get(k) is not None},
        "pemegang_saham": [[n, round(x, 2)] for n, x in info.get("holders") or []],
        "fakta": [{"no": i + 1, "teks": f.get("text") or f.get("teks"), "sumber": f.get("source") or f.get("sumber"),
                   "tanggal": f.get("date"), "periode": f.get("period")} for i, f in enumerate(facts)],
        "alasan_dibutuhkan": slots,
        "highlight_bot": highlight,
        "aturan": [
            "Isi laporan dalam Bahasa Indonesia baku (EYD), gaya analis riset berpengalaman: lugas, ceritanya kuat, "
            "jelaskan KENAPA, mudah dipahami nasabah ritel. Hindari kalimat panjang berbelit dan istilah yang tidak perlu.",
            "'judul_en': judul utama dalam bahasa Inggris, 5-7 kata, menangkap inti kinerja; tanpa kode saham.",
            "5-7 poin, masing-masing berjudul; jelaskan KENAPA setiap pos di 'alasan_dibutuhkan' naik/turun. "
            "Panjang total poin maksimal 380 kata agar muat di halaman 1.",
            "Halaman 2: 'profil' (1 paragraf: bisnis utama, posisi, pemegang saham pengendali bila ada di fakta), "
            "'kejadian' (positif / perhatian / permasalahan; tiap butir 1 kalimat, kosongkan bila tidak ada), "
            "'prospek' (target, rencana, panduan manajemen dari fakta). Semua wajib bersumber (catatan kaki).",
            "Angka hanya dari paket ini (tabel, tiga_laporan, saham, fakta). Jangan menghitung angka baru.",
            "Alasan dari luar laporan keuangan wajib bernomor pangkat seperti ¹⁾ dan dicantumkan di 'catatan_kaki' "
            "(nama dokumen/media + tanggal). Fakta paket boleh dikutip; berita boleh dicari untuk validasi.",
            "Bila tidak ada alasan di sumber mana pun, tulis tanpa alasan. Dilarang menebak.",
            "Tanpa rekomendasi, target harga, atau penyebutan AI/otomatis. Gaya analis berpengalaman, to the point.",
            "Pola kalimat: 'naik sebesar X% YoY menjadi [nilai]'. Tanpa kata 'hanya'.",
        ],
        "format_hasil": {"kode": "KODE", "periode": "LABEL", "judul_en": "Five To Seven Word English Headline",
                         "id": {"poin": [{"judul": "...", "isi": "..."}], "catatan_kaki": ["¹⁾ ..."]},
                         "profil": "...", "kejadian": {"positif": ["..."], "perhatian": ["..."], "permasalahan": []},
                         "prospek": ["..."], "catatan_kaki_hal2": ["³⁾ ..."],
                         "evaluasi": [{"jenis": "angka_janggal|pemetaan_akun|rumus_kode", "lokasi": "...",
                                       "masalah": "...", "usulan": "..."}]},
        "simpan_ke": f"_Sistem/_ClaudeDuet/hasil/{key(data['ticker'], P)}.json",
    }
    return pkg


def tambah_grafik(st, data, P, pkg: dict) -> None:
    """Data grafik laporan masuk paket supaya Duet menulis teksnya; gagal = paket tanpa grafik (teks bot dipakai)."""
    if not (cfg.SETTINGS.get("report") or {}).get("grafik"):
        return
    try:
        from bot3_narrator import figur
        g = figur.paket(figur.susun(st, data, P))
    except Exception as e:
        log.warning("%s: data grafik tidak masuk paket: %s", data["ticker"], e)
        return
    if not g:
        return
    pkg["grafik"] = g
    pkg["aturan"].append(
        "'grafik' (hasil): untuk tiap id di 'grafik' paket tulis {'judul', 'paragraf', 'sumber'}. 'judul' = temuan utama "
        "4-9 kata, bukan nama grafik. 'paragraf' = 2-3 paragraf, total 80-110 kata: (1) perjalanan datanya dan titik "
        "baliknya, (2) penyebab dari fakta paket dan jalur pengaruhnya ke pendapatan, biaya, atau laba emiten ini, (3) "
        "artinya untuk periode berikutnya: pembanding atau risiko yang perlu diperhatikan, tanpa ramalan. 'sumber' = "
        "dokumen fakta yang dikutip, kosongkan bila tidak ada.")
    pkg["aturan"].append(
        "'cerita' (hasil): satu halaman yang merangkai makro, industri, dan laporan keuangan menjadi satu alur sebab-"
        "akibat. 'judul' 6-12 kata. 'blok' tepat 4: Latar, Titik balik, Dampak ke kinerja, Yang perlu dicermati. Tiap "
        "blok: 'angka' (satu angka kunci dari paket), 'keterangan' (maks. 6 kata), 'judul' (4-9 kata), 'isi' (60-90 "
        "kata). Tiap blok menyambung blok sebelumnya; jangan mengulang isi halaman 1. 'sumber' = dokumen yang dikutip.")
    pkg["aturan"].append(
        "Gaya cerita: mulai dari temuan, bukan definisi. Satu paragraf satu gagasan. Setiap angka harus punya pembanding "
        "dan arti. Bedakan fakta (ada di paket), mekanisme umum (boleh, tanpa angka baru), dan dugaan (dilarang). Bila "
        "ada data yang bertentangan dengan cerita, tuliskan. Tanpa kata dramatis (meroket, anjlok, fantastis).")
    pkg["format_hasil"]["grafik"] = {g[0]["id"]: {"judul": "...", "paragraf": ["...", "...", "..."], "sumber": "..."}}
    pkg["format_hasil"]["cerita"] = {"judul": "...", "blok": [{"angka": "...", "keterangan": "...", "judul": "...",
                                                               "isi": "..."}], "sumber": "..."}


def teks_grafik(result: dict) -> list[tuple[str, str]]:
    g = result.get("grafik") or {}
    if not isinstance(g, dict):
        return []
    return [(k, t) for k, v in g.items() for t in (lambda x: [x["judul"], *x["paragraf"]])(isi_grafik(v)) if t]


def isi_grafik(v) -> dict:
    """Teks satu grafik; bentuk lama (daftar paragraf) tetap diterima."""
    d = v if isinstance(v, dict) else {"paragraf": v}
    p = d.get("paragraf") or []
    return {"judul": str(d.get("judul") or "").strip(), "sumber": str(d.get("sumber") or "").strip(),
            "paragraf": [str(t) for t in ([p] if isinstance(p, str) else p) if str(t).strip()][:3]}


def blok_cerita(result: dict) -> list[dict]:
    c = result.get("cerita")
    b = c.get("blok") if isinstance(c, dict) else None
    return [{k: str(x.get(k) or "").strip() for k in ("angka", "keterangan", "judul", "isi")} for x in b or [] if
            isinstance(x, dict)]


def write_package(st, pkg: dict) -> bool:
    """Unggah paket bila baru/berubah. True bila ditulis."""
    body = json.dumps(pkg, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.md5(body.encode()).hexdigest()
    folder = st.folder(f"{DIR}/antrean")
    name = f"{pkg['kode']}_{pkg['periode']}.json"
    old = st.find(folder, name)
    if old and old.get("md5") == digest:
        return False
    path = cfg.WORK_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    st.upload(path, folder, name, "application/json")
    return True


# ------------------------------------------------------------------ pemeriksaan hasil
NUM_ID = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)(?!\d|[.,]\d)")
NUM_EN = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\d|[.,]\d)")
SKIP = re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-](?:19|20)\d{2}\b|"          # tanggal 16/12/2026
                  r"\b(?:[1-4]Q\d{2}|[369]M\d{2}|12M\d{2}|FY\d{2,4}|[12]H\d{2}|H[12]\d{2})\b|(?:19|20)\d{2}\b|"
                  r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|Mei|May|Jun|Jul|Agu|Aug|Sep|Okt|Oct|Nov|Des|Dec)\w*", re.I)


UNIT = [(re.compile(r"^(triliun|trillion|tn|t)\b", re.I), 1e12), (re.compile(r"^(miliar|billion|bn|b)\b", re.I), 1e9),
        (re.compile(r"^(juta|million|mn|m)\b", re.I), 1e6), (re.compile(r"^(ribu|thousand|k)\b", re.I), 1e3)]


def _nums(text: str, lang: str, keep_small: bool = True, tagged: bool = False) -> list:
    """Angka di teks. tagged=True -> [(nilai, jenis)], jenis 'pct' | 'amt' (nominal absolut) | 'num'."""
    text = re.sub(r"<[^>]+>|\*\*", "", text)
    text = MARK_RE.sub("", text)
    text = SKIP.sub(" ", text)
    text = re.sub(r"(Rp|US\$|USD|IDR)(?=\d)", r"\1 ", text)
    rx = NUM_ID if lang == "id" else NUM_EN
    out = []
    for m in rx.finditer(text):
        s = m.group(1)
        if m.end() < len(text) and text[m.end()].isalpha() and not re.match(r"(x|tn|bn|mn|t|b|m|k|bps)\b",
                                                                              text[m.end():], re.I):
            continue                                   # bagian dari kode/nama (mis. 4G, 5W), bukan angka data
        after = text[m.end():m.end() + 12].lstrip()
        kind, mult = "num", 1
        if after[:1] == "%" or after.lower().startswith("bp"):
            kind = "pct"
        elif re.match(r"(x|×)\b", after, re.I):
            kind = "mult"
        else:
            for rxu, mu in UNIT:
                if rxu.match(after):
                    kind, mult = "amt", mu
                    break
        if not keep_small and "," not in s and "." not in s and int(s) <= 10 and kind == "num":
            continue
        s = s.replace(".", "").replace(",", ".") if lang == "id" else s.replace(",", "")
        dec = len(s.split(".")[1]) if "." in s else 0
        try:
            v = float(s) * mult
        except ValueError:
            continue
        if tagged == "full":
            out.append((v, kind, 0.5 * 10 ** -dec * mult))        # setengah digit terakhir = batas pembulatan
        else:
            out.append((v, kind) if tagged else v)
    return out


def _allowed(pkg: dict) -> dict:
    """Nilai yang boleh muncul: 'pct' (pertumbuhan, rasio, persen di fakta), 'amt' (nominal absolut dengan satuan
    triliun/miliar/juta) dan 'num' (angka tanpa satuan: harga, kelipatan, nilai tabel apa adanya)."""
    div = float(pkg.get("pembagi") or 1e9)
    pct, amt, num, mult = [], [], [], []
    for r in pkg.get("tabel", []):
        if "nilai" not in r:
            continue
        pct += [g for g in r.get("tumbuh_pct") or [] if g is not None]
        vals = [v for v in r["nilai"] if v is not None]
        if r.get("k") and any(x in r.get("k", "") for x in ("casa", "ldr", "fdr", "nim", "ratio", "margin")) \
                or "%" in r.get("pos", "") or "Ratio" in r.get("pos", ""):
            pct += vals
        else:
            amt += [v * div for v in vals]
            num += vals
    for r in (pkg.get("rasio_utama") or {}).get("baris", []):
        pct += [v for v in r.get("nilai") or [] if v is not None]
    for sec in pkg.get("tiga_laporan", []):
        for row in sec["baris"]:
            amt += [v * div for v in row[1:-2] if v is not None]
            num += [v for v in row[1:-2] if v is not None]
            pct += [v for v in row[-2:] if v is not None]
    pct += [float(x) for _, x in pkg.get("pemegang_saham") or []]
    for g in pkg.get("grafik") or []:                  # grafik: nilai seri + perubahan yang sudah dihitung bot
        jenis, d2 = g.get("jenis_nilai", "num"), float(g.get("pembagi") or div)
        for v in [x for vs in g["seri"].values() for x in vs if x is not None]:
            if jenis == "amt":
                amt.append(v * d2)
                num.append(v)
            elif jenis == "pct":
                pct.append(v)
            else:
                num.append(v)
                amt += [v * 1e6, v * 1e3]              # mis. 30,4 juta ton, 596 ribu unit
        for _, v, jn in g.get("hitung") or []:
            (pct if jn == "pct" else amt if jn == "amt" else num).append(v * d2 if jn == "amt" else v)
            if jn == "num":
                amt += [v * 1e6, v * 1e3]
    for k, v in (pkg.get("saham") or {}).items():
        if isinstance(v, (int, float)):
            (pct if k == "free_float" else mult if k in ("per", "pbv") else num).append(float(v))
            if k in ("mcap", "shares"):
                amt.append(float(v))
    for f in pkg.get("fakta", []) + [{"teks": h} for h in pkg.get("highlight_bot", [])]:
        for lang in ("id", "en"):
            for v, kind in _nums(f.get("teks") or "", lang, tagged=True):
                {"pct": pct, "amt": amt, "num": num, "mult": mult}[kind].append(v)
    for r in pkg.get("tabel", []):                     # kelipatan di tabel (mis. PBV) bila ada
        if "x" in (r.get("pos") or "") and "nilai" in r:
            mult += [v for v in r["nilai"] if v is not None]
    return {k: [abs(v) for v in lst if v] for k, lst in (("pct", pct), ("amt", amt), ("num", num), ("mult", mult))}


def headline(result: dict) -> str:
    """Judul utama (Inggris). Versi 1 (dua bahasa) memakai en.judul."""
    return (result.get("judul_en") or (result.get("en") or {}).get("judul") or "").strip()


def page2_texts(result: dict) -> list[str]:
    k = result.get("kejadian") or {}
    out = [result.get("profil") or ""]
    for grp in ("positif", "perhatian", "permasalahan"):
        out += [x for x in (k.get(grp) or []) if isinstance(x, str)]
    out += [x for x in (result.get("prospek") or []) if isinstance(x, str)]
    return [x for x in out if x]


def check(result: dict, pkg: dict) -> list[str]:
    """Daftar pelanggaran (kosong = lolos). Versi 2: isi Indonesia + judul Inggris + halaman 2 (opsional)."""
    errs = []
    allowed = _allowed(pkg)
    v2 = "judul_en" in result or "en" not in result
    langs = ("id",) if v2 else ("id", "en")
    if v2:
        n = len(re.findall(r"[\wÀ-ÿ%.,'-]+", headline(result)))
        if not 5 <= n <= 7:
            errs.append(f"judul_en harus 5-7 kata (sekarang {n})")
        if BANNED.search(headline(result)):
            errs.append("kata terlarang di judul_en")
        notes2 = " ".join(result.get("catatan_kaki_hal2") or []) + " " + " ".join(
            (result.get("id") or {}).get("catatan_kaki") or [])
        for txt in page2_texts(result):
            if BANNED.search(txt):
                errs.append(f"halaman 2: kata terlarang '{BANNED.search(txt).group(0)}'")
            for mk in MARK_RE.findall(txt):
                if f"{mk}⁾" not in notes2:
                    errs.append(f"halaman 2: catatan kaki {mk}⁾ tidak ada")
            for v, kind, rnd in _nums(txt, "id", keep_small=False, tagged="full"):
                v = abs(v)
                if kind == "pct" and v < 0.05:
                    continue
                tol = (lambda a: max(0.15, rnd)) if kind == "pct" else (lambda a: max(TOL * a, rnd, 0.051))
                if not any(abs(a - v) <= tol(a) for a in allowed[kind]):
                    errs.append(f"halaman 2: angka {v:g} tidak ada di data (\"{txt[:60]}...\")")
    ada = {g["id"] for g in pkg.get("grafik") or []}
    cerita = blok_cerita(result)
    if cerita and (len(cerita) != 4 or any(not all(b.values()) for b in cerita)):
        errs.append("cerita: harus 4 blok lengkap (angka, keterangan, judul, isi)")
    for i, b in enumerate(cerita, 1):
        if len(b["isi"].split()) > 105:
            errs.append(f"cerita blok {i}: {len(b['isi'].split())} kata, maksimal 105")
    for gid, v in (result.get("grafik") or {}).items() if isinstance(result.get("grafik"), dict) else ():
        n = sum(len(t.split()) for t in isi_grafik(v)["paragraf"])
        if n > 130:
            errs.append(f"grafik {gid}: {n} kata, maksimal 130")
    for gid, txt in teks_grafik(result) + [(f"cerita blok {i}", " | ".join(b.values())) for i, b in enumerate(cerita, 1)] + \
            ([("cerita", str(result["cerita"].get("judul") or ""))] if cerita else []):
        if ada and gid not in ada and not gid.startswith("cerita"):
            continue                                       # grafik yang tidak dipakai lagi: teksnya diabaikan
        if BANNED.search(txt):
            errs.append(f"grafik {gid}: kata terlarang '{BANNED.search(txt).group(0)}'")
        for v, kind, rnd in _nums(txt, "id", keep_small=False, tagged="full"):
            v = abs(v)
            if kind == "pct" and v < 0.05:
                continue
            # angka makro/industri dikutip apa adanya: hanya selisih pembulatan, tanpa toleransi 5%
            tol = max(0.15, rnd) if kind == "pct" and v < 100 else rnd * 1.02 + 1e-6 * v
            if not any(abs(a - v) <= tol for a in allowed[kind]):
                errs.append(f"grafik {gid}: angka {v:g} tidak ada di data (\"{txt[:60]}...\")")
    for lang in langs:
        part = result.get(lang) or {}
        title = (part.get("judul") or "").strip() if not v2 else headline(result)
        n = len(re.findall(r"[\wÀ-ÿ%.,'-]+", title))
        if not v2 and not 5 <= n <= 7:
            errs.append(f"{lang}: judul harus 5-7 kata (sekarang {n})")
        poin = part.get("poin") or []
        if not poin:
            errs.append(f"{lang}: tidak ada poin")
        notes = " ".join(part.get("catatan_kaki") or [])
        for p in poin:
            txt = f"{p.get('judul', '')} {p.get('isi', '')}"
            if BANNED.search(txt):
                errs.append(f"{lang}: kata terlarang '{BANNED.search(txt).group(0)}'")
            for mk in MARK_RE.findall(txt):
                if f"{mk}⁾" not in notes:
                    errs.append(f"{lang}: catatan kaki {mk}⁾ tidak ada")
            for v, kind, rnd in _nums(txt, lang, keep_small=False, tagged="full"):  # bilangan bulat kecil = nomor
                # persen dikutip apa adanya: hanya selisih pembulatan (0,15 poin); nominal: toleransi 5% atau
                # selisih pembulatan angka yang ditulis (mis. Rp0,8 miliar = 0,75-0,85 miliar), mana yang lebih besar
                v = abs(v)
                if kind == "pct" and v < 0.05:
                    continue                                   # 0,0% / -0,0% (perubahan nihil)
                tol = (lambda a: max(0.15, rnd)) if kind == "pct" else (lambda a: max(TOL * a, rnd, 0.051))
                if not any(abs(a - v) <= tol(a) for a in allowed[kind]):
                    errs.append(f"{lang}: angka {v:g} tidak ada di data (\"{txt[:60]}...\")")
        if not v2 and BANNED.search(title):
            errs.append(f"{lang}: kata terlarang di judul")
    return errs[:20]


def send_back(st, kode, P, pkg: dict | None, why: str) -> bool:
    """C23: narasi yang gagal pemeriksaan dipindah ke hasil/_ditolak dan paketnya diperbarui dengan evaluasi,
    sehingga Duet (yang hanya mengerjakan paket tanpa hasil) menulis ulang. Maksimal 3 kali per periode."""
    folder = st.folder(f"{DIR}/hasil", create=False)
    f = st.find(folder, f"{key(kode, P)}.json") if folder else None
    if not f or pkg is None:
        return False
    hist = list(pkg.get("evaluasi_sebelumnya") or [])
    if len(hist) >= 3:
        return False
    hist.append({"waktu": now_iso(), "masalah": [x.strip() for x in why.split(";") if x.strip()][:20],
                 "petunjuk": "Perbaiki hanya bagian yang disebut; angka wajib persis dari paket (lihat aturan)."})
    pkg = {**pkg, "evaluasi_sebelumnya": hist}
    try:
        st.move(f["id"], st.folder(f"{DIR}/hasil/_ditolak"), folder,
                new_name=f"{key(kode, P)}_{datetime.now(timezone.utc):%Y%m%d%H%M}.json")
    except TypeError:
        st.move(f["id"], st.folder(f"{DIR}/hasil/_ditolak"), folder)
    write_package(st, pkg)
    log.info("%s %s: narasi Duet dikembalikan dengan evaluasi (%d)", kode, P.label, len(hist))
    return True


def read_result(st, kode, P, pkg: dict | None):
    """Narasi Duet yang lolos pemeriksaan, atau (None, alasan)."""
    folder = st.folder(f"{DIR}/hasil", create=False)
    if not folder:
        return None, "folder hasil belum ada"
    f = st.find(folder, f"{key(kode, P)}.json")
    if not f:
        return None, "belum ada narasi Duet"
    local = cfg.WORK_DIR / f"duet_{key(kode, P)}.json"
    st.download(f["id"], local)
    try:
        res = json.loads(local.read_text(encoding="utf-8"))
    except Exception as e:
        return None, f"format JSON rusak: {e}"
    if pkg is None:
        return None, "paket tidak tersedia untuk pemeriksaan"
    errs = check(res, pkg)
    if errs:
        return None, "; ".join(errs)
    res["_md5"] = f.get("md5")
    return res, None


# ------------------------------------------------------------------ evaluasi Duet
def process_evaluations(st) -> int:
    """evaluasi/*.json dan bagian 'evaluasi' di hasil -> Pelacak Masalah. Angka janggal -> ditandai (flags)
    sehingga tidak dipakai di narasi/PDF. Rumus/kode tidak diubah otomatis (dilaporkan untuk diperbaiki)."""
    from core import pelacak
    folder = st.folder(f"{DIR}/evaluasi", create=False)
    if not folder:
        return 0
    done_dir = None
    data = pelacak.load(st)
    flags = st.read_json(DIR, "flags.json", default={}) or {}
    n = 0
    for f in st.list(folder):
        if f.get("is_folder") or not f["name"].endswith(".json"):
            continue
        local = cfg.WORK_DIR / f"eval_{f['name']}"
        st.download(f["id"], local)
        try:
            items = json.loads(local.read_text(encoding="utf-8"))
        except Exception:
            items = None
        items = items.get("evaluasi", items) if isinstance(items, dict) else items
        for it in items or []:
            kode, per = (it.get("kode") or "").upper(), it.get("periode") or ""
            jenis = (it.get("jenis") or "").lower()
            act = {"angka_janggal": "Angka ditandai: tidak dipakai di narasi/PDF sampai dicek",
                   "pemetaan_akun": "Dicatat; diterapkan setelah total dicek cocok (toleransi 5%)",
                   "rumus_kode": "Tidak diubah otomatis; menunggu perbaikan kode"}.get(jenis, "Dicatat")
            pelacak.add(data, kode, per, it.get("masalah", "")[:300], it.get("lokasi", ""), "Claude Duet",
                        jenis.replace("_", " ").capitalize() or "Lainnya", it.get("usulan", ""), act)
            if jenis == "angka_janggal" and it.get("lokasi"):
                flags.setdefault(f"{kode}_{per}", [])
                if it["lokasi"] not in flags[f"{kode}_{per}"]:
                    flags[f"{kode}_{per}"].append(it["lokasi"])
            n += 1
        done_dir = done_dir or st.folder(f"{DIR}/evaluasi/_diproses")
        st.move(f["id"], done_dir, folder)
    if n:
        pelacak.save(st, data)
        st.write_json(DIR, "flags.json", flags)
    return n


def flags_for(st, kode, P) -> list[str]:
    try:
        return (st.read_json(DIR, "flags.json", default={}) or {}).get(key(kode, P), [])
    except Exception:
        return []


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
