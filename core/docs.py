"""Dokumen pendukung (annual report, paparan publik, presentasi, siaran pers) -> fakta terverifikasi untuk narasi.

Alur:
1. route_support(): PDF di Inbox / Inbox/_Tidak Dikenali yang namanya atau isinya menunjukkan dokumen pendukung
   dipindah ke `Emiten/KODE/Dokumen Pendukung` dan masuk antrean `_Sistem/antrean_ekstrak.json`.
2. extract_pending(): satu permintaan Gemini per dokumen (PDF utuh, sampai ~1.000 halaman). Gemini hanya mengambil
   informasi di LUAR laporan keuangan (harga, volume, target, alasan aksi korporasi, proyek, regulasi, strategi, risiko),
   masing-masing dengan halaman dan kutipan asli.
3. verify(): setiap kutipan dicocokkan ke teks asli halaman PDF (dibaca kode, bukan AI); angka di kalimat wajib ada di
   kutipan. Yang tidak cocok (atau halaman hasil scan tanpa teks) ditandai tidak terverifikasi dan TIDAK dipakai narasi.
4. Hasil: `<nama>.facts.json` per dokumen + `_indeks.json` per emiten (dibaca narrator).
Kuota Gemini habis (HTTP 429): antrean menunggu; Apps Script memicu ulang tiap 5 menit setelah waktunya lewat.
"""
import base64
import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

from core import antrean
from core import config as cfg

log = logging.getLogger(__name__)
F = cfg.FOLDERS
SUPPORT_DIR = "Dokumen Pendukung"
QUEUE = "antrean_ekstrak.json"
INDEX = "_indeks.json"
MODEL = os.getenv("GEMINI_MODEL", "").strip()        # kosong = pilih otomatis model "flash" terbaru yang tersedia
API = "https://generativelanguage.googleapis.com"

KINDS = [  # (jenis, pola nama/isi, label sumber)
    ("annual_report", r"annual\s*report|laporan\s*tahunan|\bAR\s?20\d\d\b", "Laporan Tahunan"),
    ("pubex", r"public\s*expose|paparan\s*publik|\bpubex\b|publix\s*expose", "Paparan Publik"),
    ("siaran_pers", r"press\s*release|siaran\s*pers|keterbukaan\s*informasi", "Siaran Pers"),
    ("presentasi", r"presentation|presentasi|investor\s*(update|day|meeting)|analyst\s*(meeting|briefing)|"
                   r"earnings\s*call|company\s*update|corporate\s*update|info\s*memo", "Presentasi"),
]
TOPICS = ["harga", "volume", "operasional", "pendapatan", "biaya", "margin", "pajak", "aksi_korporasi", "proyek",
          "target", "belanja_modal", "regulasi", "strategi", "risiko", "biaya_dana", "nim", "kualitas_aset", "bisnis",
          "dividen", "lainnya"]
FORWARD = {"target", "strategi", "risiko", "proyek", "belanja_modal", "regulasi", "dividen"}


def classify(name: str, text: str = "") -> str | None:
    for kind, rx, _ in KINDS:
        if re.search(rx, name, re.I):
            return kind
    for kind, rx, _ in KINDS:
        if text and re.search(rx, text[:4000], re.I):
            return kind
    return None


def _ticker(name: str, text: str, wl: dict, hint: str | None = None) -> str | None:
    if hint and hint.strip().upper() in wl:
        return hint.strip().upper()
    for tok in re.findall(r"(?<![A-Z])[A-Z]{4}(?![A-Z])", name.upper()):
        if tok in wl:
            return tok
    m = re.search(r"(?:IDX|BEI|kode saham|ticker)\s*[:\-]?\s*([A-Z]{4})\b", text or "")
    if m and m.group(1) in wl:
        return m.group(1)
    from bot1_collector.identify import _ticker_from_name
    return _ticker_from_name((name + " " + (text or "")[:5000]).replace("_", " "), wl)


def _first_text(local, pages=3) -> str:
    try:
        from pypdf import PdfReader
        r = PdfReader(str(local))
        if r.is_encrypted:
            r.decrypt("")
        return " ".join((r.pages[i].extract_text() or "") for i in range(min(pages, len(r.pages))))
    except Exception:
        return ""


# ------------------------------------------------------------------ antrean
def load_queue(st) -> dict:
    return antrean.muat(st, F["system"], QUEUE)


def save_queue(st, q: dict) -> None:
    """Digabung dengan versi terbaru di Drive, supaya perubahan workflow lain tidak tertimpa (core/antrean.py)."""
    antrean.simpan(st, F["system"], QUEUE, q)


def refresh_queue(st, q: dict) -> None:
    antrean.segarkan(st, F["system"], QUEUE, q)


def route_support(st, wl: dict) -> list[str]:
    """Pindahkan dokumen pendukung dari Inbox (dan _Tidak Dikenali) ke folder emiten; kembalikan nama file."""
    from core import discord
    moved = []
    inbox = st.folder(F["inbox"])
    unknown = st.folder(f"{F['inbox']}/{F['unknown']}")
    items = []
    for f in st.list(inbox):
        if f["is_folder"]:
            if f["name"] == "_Duplikat":
                continue
            hint = None if f["name"] == F["unknown"] else f["name"]
            items += [(c, f["id"], hint) for c in st.list(f["id"]) if not c["is_folder"]]
        else:
            items.append((f, inbox, None))
    q = None
    checked = None
    ready = []                                          # (f, parent, tk, kind) setelah dikenali
    for f, parent, hint in items:
        if not f["name"].lower().endswith(".pdf"):
            continue
        try:
            kind, text, local = classify(f["name"]), "", None
            if not kind and parent != unknown:
                continue                                # laporan keuangan biasa: urusan collector
            if not kind:                                # file tak dikenal: isi dicek sekali saja
                q = q or load_queue(st)
                checked = q.setdefault("checked", [])
                if f["id"] in checked:
                    continue
                checked.append(f["id"])
            if not kind or not _ticker(f["name"], "", wl, hint):
                local = cfg.WORK_DIR / f"sup_{re.sub(r'[^A-Za-z0-9._-]', '_', f['name'])}"
                st.download(f["id"], local)
                text = _first_text(local)
                kind = kind or classify(f["name"], text)
            if not kind:
                continue
            tk = _ticker(f["name"], text, wl, hint)
            if not tk:
                if parent != unknown:
                    st.move(f["id"], unknown, parent)
                    discord.status(f"Dokumen pendukung **{f['name']}** tidak dikenali emitennya; dipindah ke "
                                   f"`{F['inbox']}/{F['unknown']}`. Tambahkan kode saham di nama file "
                                   f"(mis. `AADI {f['name']}`).", "warn")
                continue
            ready.append((f, parent, tk, kind))
        except Exception as e:                          # satu file bermasalah tidak menghentikan putaran
            log.warning("Dokumen %s dilewati putaran ini: %s", f["name"], e)

    # per emiten: isi folder Dokumen Pendukung (+ Arsip) dibaca SEKALI, lalu semua file emiten itu dipindah
    by_tk: dict[str, list] = {}
    for it in ready:
        by_tk.setdefault(it[2], []).append(it)
    dup_dir = None
    for tk, group in by_tk.items():
        try:
            base = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}")
            arch = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}/Arsip", create=False)   # tidak dibuat bila belum perlu
            known = [c for c in st.list(base) + (st.list(arch) if arch else []) if not c["is_folder"]]
        except Exception as e:
            log.warning("Folder dokumen %s tidak terbaca, dicoba putaran berikutnya: %s", tk, e)
            continue
        names = {c["name"] for c in known}
        md5s = {c.get("md5") for c in known if c.get("md5")}
        for f, parent, _, kind in group:
            try:
                from core.aturan_dokumen import keep
                if keep(f["name"], kind) is False:            # di luar aturan tahun (mis. annual report FY2023)
                    st.move(f["id"], st.folder(f"_Dibuang/{tk}"), parent)
                    moved.append(f"{tk}: {f['name']} (di luar aturan tahun -> _Dibuang)")
                    continue
                if f["name"] in names or (f.get("md5") and f["md5"] in md5s):
                    # sudah ada (nama sama, atau isi sama walau nama beda): jangan dobel
                    dup_dir = dup_dir or st.folder(f"{F['inbox']}/_Duplikat")
                    st.move(f["id"], dup_dir, parent)
                    continue
                archive = f["name"].upper().startswith("ARSIP ")     # dokumen lama dari bookmarklet/isi mundur
                if archive and not arch:
                    arch = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}/Arsip")
                dest = arch if archive else base
                mv = st.move(f["id"], dest, parent) or {}
                names.add(f["name"])
                if f.get("md5"):
                    md5s.add(f["md5"])
                if archive:                                 # arsip: disimpan saja, tidak diekstrak Gemini
                    moved.append(f"{tk}: {f['name']} (arsip)")
                    continue
                q = q or load_queue(st)
                q["docs"][mv.get("id") or f["id"]] = {"ticker": tk, "name": f["name"], "kind": kind, "folder": dest,
                                                      "status": "antre", "attempts": 0,
                                                      "added": datetime.now(timezone.utc).isoformat()}
                moved.append(f"{tk}: {f['name']}")
            except Exception as e:
                log.warning("Dokumen %s dilewati putaran ini: %s", f["name"], e)
    if q:
        q["checked"] = (q.get("checked") or [])[-500:]
        save_queue(st, q)
    if moved:
        shown = moved if len(moved) <= 20 else moved[:20] + [f"... dan {len(moved) - 20} dokumen lain"]
        discord.status(f"Dokumen pendukung masuk antrean ekstraksi ({len(moved)}): " + "; ".join(shown), "info")
    return moved


# ------------------------------------------------------------------ Gemini
def _prompt(tk: str, kind: str, questions: list[str]) -> str:
    qs = "\n".join(f"- {q}" for q in questions) or "- (umum)"
    return f"""Anda analis riset ekuitas. Dokumen terlampir adalah dokumen perusahaan {tk} (jenis dugaan: {kind}).

Ambil HANYA informasi penting yang menjadi PENGGERAK kinerja dan TIDAK ada di laporan keuangan, misalnya: harga jual
dan acuan harga (komoditas, indeks), volume produksi/penjualan, data operasional, target/guidance, belanja modal,
alasan dan dampak aksi korporasi (divestasi, akuisisi, obligasi, rights issue, dividen), proyek dan ekspansi,
kontrak besar, regulasi/kebijakan, strategi, risiko, dan pendorong pertumbuhan.
Pertanyaan yang ingin dijawab untuk sektor ini:
{qs}

ATURAN KERAS:
1. Hanya fakta yang TERTULIS di dokumen. Dilarang menyimpulkan, menghitung, atau menambah informasi dari luar.
2. JANGAN mengambil angka dari laporan keuangan audit (neraca, laba rugi, arus kas, catatan atas laporan keuangan).
3. "halaman" = nomor halaman fisik PDF (halaman pertama file = 1), bukan nomor yang tercetak di halaman.
4. "kutipan" = salinan PERSIS kalimat sumber dari halaman itu (maks. 300 karakter), bahasa aslinya.
5. "kalimat" = satu klausa Bahasa Indonesia yang setia pada kutipan, tanpa titik di akhir, bisa disisipkan dalam
   kalimat narasi (contoh: "harga batubara sub-bituminous Indonesia naik sejak awal 2026 karena pasokan spot terbatas").
   Setiap angka di "kalimat" harus ada di "kutipan".
6. "periode" = periode yang dibicarakan fakta (mis. "FY25", "9M26", "2026", "Jan 2026"); kosong bila tidak jelas.
7. Maksimal 40 fakta, utamakan yang paling berdampak ke laporan keuangan, pertumbuhan, dan keberlanjutan perusahaan.
8. Dokumen dua bahasa: ambil satu bahasa saja, jangan dobel."""


SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "jenis": {"type": "STRING", "enum": [k for k, _, _ in KINDS] + ["lainnya"]},
        "judul": {"type": "STRING"},
        "tanggal": {"type": "STRING", "description": "YYYY-MM-DD bila tertulis, kosong bila tidak"},
        "tahun_laporan": {"type": "STRING"},
        "fakta": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "topik": {"type": "STRING", "enum": TOPICS},
            "kalimat": {"type": "STRING"},
            "periode": {"type": "STRING"},
            "halaman": {"type": "INTEGER"},
            "kutipan": {"type": "STRING"}},
            "required": ["topik", "kalimat", "halaman", "kutipan"]}},
    },
    "required": ["jenis", "fakta"],
}


class QuotaError(Exception):
    def __init__(self, wait_s):
        super().__init__(f"kuota Gemini habis, coba lagi {wait_s} detik")
        self.wait_s = wait_s


_MODEL_CACHE = {}


def pick_model(hdr) -> str:
    """Model Gemini: GEMINI_MODEL bila diisi, selain itu model 'flash' terbaru yang mendukung generateContent
    (nama model Google berganti dari waktu ke waktu, jadi tidak ditanam di kode)."""
    if MODEL:
        return MODEL
    if "m" in _MODEL_CACHE:
        return _MODEL_CACHE["m"]
    import requests
    names, token = [], None
    for _ in range(5):
        r = requests.get(f"{API}/v1beta/models", headers=hdr, params={"pageSize": 1000, **({"pageToken": token} if token else {})},
                         timeout=60)
        r.raise_for_status()
        js = r.json()
        names += [m["name"].split("/", 1)[1] for m in js.get("models", [])
                  if "generateContent" in m.get("supportedGenerationMethods", [])]
        token = js.get("nextPageToken")
        if not token:
            break
    bad = ("lite", "image", "tts", "live", "audio", "thinking", "exp", "8b", "embedding", "learnlm", "robotics")

    def ver(n):
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        return (float(m.group(1)) if m else 0, "preview" not in n, -len(n))
    cand = [n for n in names if n.startswith("gemini-") and "flash" in n and not any(b in n for b in bad)]
    if not cand:
        cand = [n for n in names if n.startswith("gemini-") and not any(b in n for b in bad)]
    if not cand:
        raise RuntimeError("tidak ada model Gemini yang tersedia untuk API key ini")
    _MODEL_CACHE["m"] = max(cand, key=ver)
    log.info("Model Gemini dipakai: %s", _MODEL_CACHE["m"])
    return _MODEL_CACHE["m"]


def _gemini(pdf_path, prompt: str) -> dict:
    import requests
    key = os.environ["GEMINI_API_KEY"]
    hdr = {"x-goog-api-key": key}
    model = pick_model(hdr)
    data = pdf_path.read_bytes()
    if len(data) <= 18 * 1024 * 1024:
        part = {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(data).decode()}}
    else:                                                    # File API untuk PDF besar (sampai 50 MB)
        r = requests.post(f"{API}/upload/v1beta/files", headers={**hdr, "X-Goog-Upload-Protocol": "resumable",
                          "X-Goog-Upload-Command": "start", "X-Goog-Upload-Header-Content-Length": str(len(data)),
                          "X-Goog-Upload-Header-Content-Type": "application/pdf", "Content-Type": "application/json"},
                          json={"file": {"display_name": pdf_path.name}}, timeout=60)
        r.raise_for_status()
        up = r.headers["x-goog-upload-url"]
        r = requests.post(up, headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
                          data=data, timeout=600)
        r.raise_for_status()
        part = {"file_data": {"mime_type": "application/pdf", "file_uri": r.json()["file"]["uri"]}}
    body = {"contents": [{"parts": [part, {"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "responseSchema": SCHEMA}}
    for wait in (30, 60, 120, 240, None):          # server sibuk (5xx): coba lagi di putaran yang sama dulu
        r = requests.post(f"{API}/v1beta/models/{model}:generateContent", headers=hdr, json=body, timeout=900)
        if r.status_code not in (500, 502, 503, 504) or wait is None:
            break
        log.info("Gemini sibuk (%s), coba lagi %d detik lagi.", r.status_code, wait)
        time.sleep(wait)
    if r.status_code == 429:
        wait = 3600
        m = re.search(r'"retryDelay":\s*"(\d+)s"', r.text)
        if m:
            wait = max(60, int(m.group(1)))
        raise QuotaError(wait)
    r.raise_for_status()
    js = r.json()
    txt = js["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(txt)


# ------------------------------------------------------------------ verifikasi (kode, bukan AI)
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-zà-ÿ]+", " ", (s or "").lower())).strip()


def _digits(s: str) -> list[str]:
    return [re.sub(r"[.,]", "", x) for x in re.findall(r"\d[\d.,]*\d|\d", s or "")]


def page_texts(pdf_path) -> list[str]:
    import pdfplumber
    out = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for p in pdf.pages:
            try:
                out.append(p.extract_text() or "")
            except Exception:
                out.append("")
    return out


def verify(fact: dict, pages: list[str]) -> tuple[bool, str]:
    q, hal = _norm(fact.get("kutipan")), int(fact.get("halaman") or 0)
    if len(q) < 15:
        return False, "kutipan terlalu pendek"
    cand = [i for i in range(hal - 3, hal + 2) if 0 <= i < len(pages)]      # toleransi selisih nomor halaman
    found = None
    for i in cand:
        t = _norm(pages[i])
        if not t:
            continue
        if q in t:
            found = i
            break
        w = q.split()
        grams = [" ".join(w[k:k + 4]) for k in range(max(1, len(w) - 3))]
        if grams and sum(g in t for g in grams) / len(grams) >= 0.85:
            found = i
            break
        # tabel/grafik: urutan teks di PDF berbeda dengan kutipan. Syarat: SEMUA angka kutipan ada di halaman itu
        # dan minimal 70% kata kutipan ada di halaman itu.
        pd_, qd_ = set(_digits(pages[i])), _digits(fact.get("kutipan"))
        words = [x for x in w if len(x) >= 3 and not x.isdigit()]
        tw = set(t.split())
        if qd_ and all(d in pd_ for d in qd_) and words and sum(x in tw for x in words) / len(words) >= 0.7:
            found, mode = i, "cocok (tabel)"
            break
    if found is None:
        return False, "kutipan tidak ditemukan di teks halaman (atau halaman hasil scan)"
    known = set(_digits(fact.get("kutipan"))) | set(_digits(pages[found]))
    if any(d not in known for d in _digits(fact.get("kalimat"))):
        return False, "angka di kalimat tidak ada di kutipan maupun di halaman"
    fact["halaman"] = found + 1
    return True, locals().get("mode", "cocok")


def _source(tk: str, kind: str, meta: dict, page: int) -> str:
    label = next((lb for k, _, lb in KINDS if k == kind), "Dokumen")
    when = meta.get("tanggal") or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
        when = f"{when[8:10]}/{when[5:7]}/{when[:4]}"
    else:
        when = meta.get("tahun_laporan") or ""
    loc = f"hlm. {page}" if kind == "annual_report" else f"slide {page}" if kind in ("pubex", "presentasi") else f"hlm. {page}"
    return f"{label} {tk}" + (f" {when}" if kind == "annual_report" else f", {when}" if when else "") + f", {loc}"


# ------------------------------------------------------------------ proses antrean
# ------------------------------------------------------------------ antrean: prioritas, saringan, paralel
CONC_MAX = int(os.getenv("GEMINI_PARALEL", "3"))      # kuota gratis: 3 dokumen bersamaan, turun otomatis bila 429
AR_YEARS = 2                                           # annual report yang diekstrak: 2 tahun buku terakhir
BUDGET_S = 95 * 60                                     # batas waktu satu putaran (job GitHub 120 menit)
COVER_MAX_PAGES = 2


def _doc_date(d: dict) -> str:
    """Tanggal dokumen dari nama file (YYYYMMDD) atau tahun annual report; cadangan: waktu masuk antrean."""
    m = re.search(r"(20\d\d)(\d\d)(\d\d)", d["name"])
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    y = _ar_year(d)
    if y:
        return f"{y + 1}-04-30"                         # annual report FY terbit sekitar April tahun berikutnya
    return (d.get("added") or "")[:10]


def _ar_year(d: dict) -> int | None:
    if d.get("kind") != "annual_report":
        return None
    ys = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", d["name"])]
    return max(ys) if ys else None


def _report_due(P) -> date:
    """Batas terbit laporan IDX: Q1 30/4, H1 31/7, 9M 31/10, FY 31/3 tahun berikutnya."""
    if P.quarters == 4:
        return date(P.year + 1, 3, 31)
    return {1: date(P.year, 4, 30), 2: date(P.year, 7, 31), 3: date(P.year, 10, 31)}[P.quarters]


def _ticker_tiers(st, tickers) -> dict[str, int]:
    """0 = laporan keuangan sudah masuk tetapi narasinya belum terkirim (termasuk antrean Claude);
    1 = laporan berikutnya jatuh tempo <= 45 hari lagi; 2 = lainnya."""
    from bot2_extractor import store
    from core.periods import Period
    start = Period.parse_label(cfg.DATA["narrate_from"])
    today = datetime.now(timezone.utc).date()
    out = {}
    for tk in tickers:
        tier = 2
        try:
            data = store.load(tk) or {}
            keys = sorted(data.get("periods", {}))
            if any(Period.parse_key(k) >= start and k not in data.get("narrated", []) for k in keys):
                tier = 0
            elif keys:
                nxt = Period.parse_key(keys[-1]).next()
                if (_report_due(nxt) - today).days <= 45:
                    tier = 1
        except Exception as e:  # pragma: no cover
            log.info("prioritas %s tidak terbaca: %s", tk, e)
        out[tk] = tier
    return out


def _filter_old_ar(q: dict) -> int:
    """Annual report di luar 2 tahun buku terakhir: disimpan saja (status 'dilewati'), tidak dikirim ke Gemini."""
    newest = datetime.now(timezone.utc).year - 1            # FY terbaru yang mungkin sudah terbit
    n = 0
    for d in q["docs"].values():
        y = _ar_year(d)
        if d.get("status") in ("antre", "coba_lagi") and y and y <= newest - AR_YEARS and not d.get("paksa"):
            d.update(status="dilewati", alasan=f"annual report lama (FY{y}); disimpan tanpa ekstraksi")
            n += 1
    return n


def _orig_name(d: dict) -> str:
    """Nama file asli: bagian setelah awalan '<KODE> <jenis> <tanggal> - ', tanpa ' - Copy' / ' (1)'."""
    n = d["name"].split(" - ", 1)[1] if " - " in d["name"] else d["name"]
    return re.sub(r"( - copy| \(\d+\))(?=\.pdf$)", "", n.strip().lower())


def _dedupe(q: dict) -> int:
    """Dokumen yang sama masuk antrean lebih dari sekali (diunggah ulang / disalin): ekstrak satu saja.
    Yang sudah selesai dipertahankan; selebihnya ditandai 'dilewati' (file di Drive tidak diubah)."""
    groups: dict = {}
    for fid, d in q["docs"].items():
        groups.setdefault((d["ticker"], _orig_name(d)), []).append((fid, d))
    n = 0
    for items in groups.values():
        if len(items) < 2:
            continue
        items.sort(key=lambda x: (x[1].get("status") != "selesai", x[1].get("added") or ""))
        keep = items[0][1]
        for _, d in items[1:]:
            if d.get("status") in ("antre", "coba_lagi") and not d.get("paksa"):
                d.update(status="dilewati", alasan=f"duplikat dari {keep['name']}"[:200])
                n += 1
    return n


def _cover_letter(d: dict, q: dict, n_pages: int) -> bool:
    """Surat pengantar IDX: PDF <= 2 halaman yang punya lampiran `<nama>_lampN.pdf` di antrean."""
    if n_pages > COVER_MAX_PAGES or re.search(r"_lamp\d*\.pdf$", d["name"], re.I):
        return False
    stem = re.sub(r"\.pdf$", "", d["name"], flags=re.I)
    return any(o is not d and o["ticker"] == d["ticker"] and o["name"].lower().startswith(stem.lower() + "_lamp")
               for o in q["docs"].values())


def requeue(st, tickers: list[str]) -> int:
    """Masukkan lagi dokumen yang 'dilewati' (mis. annual report lama) untuk emiten tertentu, atas permintaan."""
    q = load_queue(st)
    tks = {t.strip().upper() for t in tickers if t.strip()}
    n = 0
    for d in q["docs"].values():
        if d["ticker"] in tks and d.get("status") == "dilewati":
            d.update(status="antre", paksa=True)
            d.pop("alasan", None)
            n += 1
    save_queue(st, q)
    return n


def _key_id() -> str:
    """Sidik pendek API key (hash, bukan key-nya) untuk mengenali pergantian key."""
    import hashlib
    k = os.getenv("GEMINI_API_KEY", "").strip()
    return hashlib.sha256(k.encode()).hexdigest()[:12] if k else ""


def duet_sync(st, q: dict) -> None:
    """Jalur Claude Duet: ambil hasil, lepas klaim kedaluwarsa, isi paket baru (kunci per dokumen)."""
    try:
        from core import duet_ekstrak
        if not duet_ekstrak.settings()["enabled"]:
            return
        duet_ekstrak.sync(st, q, priority_order(st, q))
        lengkapi_indeks(st, q)
        save_queue(st, q)
    except Exception as e:
        log.warning("Jalur Claude Duet (ekstrak) dilewati: %s", e)


def priority_order(st, q: dict) -> list:
    """Dokumen yang menunggu, urut prioritas: emiten yang laporannya ditunggu -> jatuh tempo dekat ->
    dokumen terbaru dulu (annual report lama paling akhir). Dipakai jalur Gemini dan Claude Duet."""
    waiting = [(fid, d) for fid, d in q["docs"].items() if d.get("status") in ("antre", "coba_lagi")]
    tiers = _ticker_tiers(st, {d["ticker"] for _, d in waiting})
    waiting.sort(key=lambda x: (tiers.get(x[1]["ticker"], 2), _ar_year(x[1]) is not None and x[1].get("paksa", False),
                                _neg(_doc_date(x[1]))))
    return waiting


def extract_pending(st, max_docs: int = 30, reset_quota: bool = False, budget_s: float | None = None) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    q = load_queue(st)
    now = datetime.now(timezone.utc)
    t0 = time.monotonic()
    kid = _key_id()
    if q.get("retry_after"):
        if reset_quota:
            log.info("Jeda kuota Gemini direset manual (sebelumnya sampai %s).", q["retry_after"])
            q["retry_after"] = None
        elif kid and q.get("key_id") and q["key_id"] != kid:
            log.info("API key Gemini berganti: jeda kuota key lama (sampai %s) diabaikan.", q["retry_after"])
            q["retry_after"] = None
        if not q["retry_after"]:
            q["conc"], q["good_waves"] = None, 0
    if kid:
        q["key_id"] = kid
    dup = _dedupe(q)                              # rapikan antrean juga saat menunggu kuota
    if dup:
        log.info("%d dokumen duplikat di antrean ditandai 'dilewati'.", dup)
        save_queue(st, q)
    duet_sync(st, q)                              # jalur Claude Duet jalan juga saat kuota Gemini habis
    if q.get("retry_after") and datetime.fromisoformat(q["retry_after"]) > now:
        log.info("Kuota Gemini masih menunggu sampai %s.", q["retry_after"])
        return q
    if not os.getenv("GEMINI_API_KEY"):
        log.warning("GEMINI_API_KEY belum diisi: ekstraksi dokumen dilewati.")
        return q
    from bot2_extractor import store
    for d in q["docs"].values():                  # gagal karena gangguan layanan (versi lama) -> dicoba lagi sekali
        if d.get("status") == "gagal" and not d.get("revived") and \
                re.search(r"\b(404|50[0-4])\b|timed out", d.get("error") or "", re.I):
            d.update(status="coba_lagi", attempts=0, revived=True)
    reverify(st, q)
    skipped_ar = _filter_old_ar(q)
    if skipped_ar:
        log.info("%d annual report lama disimpan tanpa ekstraksi.", skipped_ar)

    from core import duet_ekstrak
    waiting = [(fid, d) for fid, d in priority_order(st, q) if not duet_ekstrak.claimed(d)]
    todo = waiting[:max_docs]
    hdr = {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}
    pick_model(hdr)                               # sekali di utas utama
    conc = max(1, min(CONC_MAX, int(q.get("conc") or CONC_MAX)))
    good_waves = int(q.get("good_waves") or 0)
    touched = set()
    subs = {}
    i = 0
    stop = False
    while i < len(todo) and not stop:
        if time.monotonic() - t0 > (BUDGET_S if budget_s is None else budget_s):
            log.info("Batas waktu putaran tercapai; sisa antrean dilanjutkan putaran berikutnya.")
            break
        wave = []
        while i < len(todo) and len(wave) < conc:
            fid, d = todo[i]
            i += 1
            if d.get("status") not in ("antre", "coba_lagi") or duet_ekstrak.claimed(d):
                continue                          # sementara itu sudah dituntaskan/diambil jalur lain
            fname = re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json"
            try:                                  # sudah pernah diekstrak (antrean sempat tidak tersimpan)? lewati
                if not d.get("ulang") and st.find(d["folder"], fname):
                    d.update(status="selesai", vver=d.get("vver", VVER))
                    continue
            except Exception:
                pass
            local = cfg.WORK_DIR / f"doc_{re.sub(r'[^A-Za-z0-9_-]', '_', fid)[-60:]}.pdf"
            try:
                st.download(fid, local)
                pages = duet_ekstrak.teks_ocr(st, fid, d)[0] if d.get("ocr") else page_texts(local)
            except Exception as e:
                d["attempts"] = d.get("attempts", 0) + 1
                d["status"] = "gagal" if d["attempts"] >= 3 else "coba_lagi"
                d["error"] = f"unduh/baca PDF: {e}"[:300]
                log.warning("Dokumen %s tidak bisa dibaca: %s", d["name"], e)
                continue
            if not d.get("ulang") and _cover_letter(d, q, len(pages)):
                d.update(status="dilewati", alasan="surat pengantar (isi ada di lampiran)")
                log.info("%s: surat pengantar, dilewati.", d["name"])
                continue
            if d["ticker"] not in subs:
                subs[d["ticker"]] = (store.load(d["ticker"]) or {}).get("subsector")
            prompt = _prompt(d["ticker"], d["kind"], cfg.sector_questions(subs[d["ticker"]]))
            wave.append((fid, d, local, pages, prompt))
        if not wave:
            save_queue(st, q)
            continue
        with ThreadPoolExecutor(max_workers=len(wave)) as ex:          # hanya panggilan Gemini yang paralel
            futs = [(w, ex.submit(_gemini, w[2], w[4])) for w in wave]
            results = []
            for w, fu in futs:
                try:
                    results.append((w, fu.result(), None))
                except Exception as e:
                    results.append((w, None, e))
        quota = None
        for (fid, d, local, pages, _), res, err in results:
            if isinstance(err, QuotaError):
                quota = err if quota is None or err.wait_s > quota.wait_s else quota
                continue                          # dokumen tetap di antrean
            if err is not None:
                code = getattr(getattr(err, "response", None), "status_code", None)
                if code in (404, 500, 502, 503, 504) or "timed out" in str(err).lower():
                    d["status"] = "coba_lagi"     # gangguan sementara di layanan: tidak dihitung sebagai gagal
                    d["error"] = str(err)[:300]
                    log.warning("Ekstraksi %s tertunda (layanan sibuk): %s", d["name"], err)
                    continue
                d["attempts"] = d.get("attempts", 0) + 1
                d["status"] = "gagal" if d["attempts"] >= 3 else "coba_lagi"
                d["error"] = str(err)[:300]
                log.warning("Ekstraksi %s gagal: %s", d["name"], err)
                continue
            _save_result(st, q, fid, d, local, pages, res, now)
            touched.add(d["ticker"])
        save_queue(st, q)                         # simpan progres per gelombang
        if quota:
            if conc > 1:                          # kuota per menit: turun jadi 1 dokumen, lanjut setelah jeda singkat
                log.warning("Kuota Gemini (429): paralel diturunkan %d -> 1.", conc)
                conc, good_waves = 1, 0
                todo[i:i] = [(w[0], w[1]) for (w, r, e) in results if isinstance(e, QuotaError)]
                if quota.wait_s <= 120 and time.monotonic() - t0 + quota.wait_s < BUDGET_S:
                    time.sleep(quota.wait_s)
                    continue
            q["retry_after"] = (now + timedelta(seconds=quota.wait_s)).isoformat()
            log.warning("Kuota Gemini habis; lanjut setelah %s.", q["retry_after"])
            stop = True
        else:
            good_waves += 1
            if conc < CONC_MAX and good_waves >= 3:      # naik lagi pelan-pelan
                conc, good_waves = conc + 1, 0
    if not stop:
        q["retry_after"] = None
    q["conc"], q["good_waves"] = conc, good_waves
    for tk in touched:
        rebuild_index(st, tk)
    save_queue(st, q)
    return q


def _neg(datestr: str) -> str:
    """Kunci urut menurun untuk tanggal 'YYYY-MM-DD' (dokumen terbaru dulu)."""
    return "".join(chr(ord("9") - ord(c) + ord("0")) if c.isdigit() else c for c in datestr) or "~"


def _save_result(st, q, fid, d, local, pages, res, now, model: str | None = None):
    from core import duet_ekstrak, ocr
    ragu = duet_ekstrak.teks_ocr(st, fid, d)[1] if d.get("ocr") else []
    kind = res.get("jenis") if res.get("jenis") in [k for k, _, _ in KINDS] else d["kind"]
    facts, ok = [], 0
    for f in res.get("fakta", []):
        good, why = verify(f, pages)
        if good and ragu:                         # hasil OCR: angka harus sama di kedua bacaan
            h = int(f.get("halaman") or 0) - 1
            pakai = ocr.angka(f.get("kalimat")) or ocr.angka(f.get("kutipan"))
            curiga = ocr.tanpa_satuan(f.get("kutipan")) | (set(ragu[h]) if 0 <= h < len(ragu) else set())
            if pakai & curiga:
                good, why = False, "angka hasil OCR tidak pasti"
        f["terverifikasi"], f["cek"] = good, why
        f["sumber"] = _source(d["ticker"], kind, res, int(f.get("halaman") or 0))
        facts.append(f)
        ok += good
    out = {"file": d["name"], "file_id": fid, "ticker": d["ticker"], "jenis": kind, "judul": res.get("judul"),
           "tanggal": res.get("tanggal"), "tahun_laporan": res.get("tahun_laporan"), "model": model or _MODEL_CACHE.get("m", MODEL),
           "diekstrak": now.isoformat(), "halaman_tanpa_teks": sum(1 for p in pages if not p.strip()),
           "fakta": facts}
    path = cfg.WORK_DIR / (re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json")
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    st.upload(path, d["folder"], path.name, "application/json")
    d.update(status="selesai", jenis=kind, facts=len(facts), verified=ok, done=datetime.now(timezone.utc).isoformat(),
             vver=VVER)
    d.pop("error", None)
    d.pop("ulang", None)
    log.info("%s: %d fakta, %d terverifikasi.", d["name"], len(facts), ok)
    try:
        local.unlink()
    except OSError:
        pass


VVER = 2   # versi pemeriksa kutipan; dokumen lama diperiksa ulang tanpa memanggil Gemini lagi


def reverify(st, q: dict) -> None:
    touched = set()
    for fid, d in q["docs"].items():
        if d.get("status") != "selesai" or d.get("vver", 1) >= VVER or d.get("ocr"):
            continue
        try:
            name = re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json"
            f = st.find(d["folder"], name)
            if not f:
                continue
            lj = cfg.WORK_DIR / f"rv_{re.sub(r'[^A-Za-z0-9_-]', '_', fid)[-60:]}.json"
            lp = lj.with_suffix(".pdf")
            st.download(f["id"], lj)
            st.download(fid, lp)
            doc, pages = json.loads(lj.read_text(encoding="utf-8")), page_texts(lp)
            ok = 0
            for x in doc.get("fakta", []):
                good, why = verify(x, pages)
                x["terverifikasi"], x["cek"] = good, why
                ok += good
            doc["verifikasi"] = VVER
            lj.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            st.upload(lj, d["folder"], name, "application/json")
            d.update(verified=ok, vver=VVER)
            touched.add(d["ticker"])
            log.info("%s: diperiksa ulang, %d fakta terverifikasi.", d["name"], ok)
        except Exception as e:
            log.warning("Pemeriksaan ulang %s gagal: %s", d.get("name"), e)
    for tk in touched:
        rebuild_index(st, tk)


def lengkapi_indeks(st, q: dict, maks: int = 12) -> list[str]:
    """Buat ulang _indeks.json emiten yang daftar dokumen selesainya berubah sejak indeks terakhir dibuat. Sidiknya
    disimpan di antrean, jadi indeks yang belum sempat dibuat (job terhenti) dilanjutkan pada putaran berikutnya."""
    import hashlib
    sidik: dict = {}
    for fid, d in sorted(q["docs"].items()):
        if d.get("status") == "selesai" and d.get("facts"):
            sidik.setdefault(d["ticker"], hashlib.md5()).update(f"{fid}|{d.get('done')}|{d.get('vver')}".encode())
    sudah = dict(q.get("indeks") or {})
    tunggu = [tk for tk, h in sorted(sidik.items()) if sudah.get(tk) != h.hexdigest()]
    for tk in tunggu[:maks]:
        try:
            rebuild_index(st, tk)
            sudah[tk] = sidik[tk].hexdigest()
        except Exception as e:
            log.warning("%s: indeks fakta belum dibuat: %s", tk, e)
    if tunggu:
        log.info("Indeks fakta: %d emiten diperbarui, %d menunggu putaran berikutnya.", len(tunggu[:maks]),
                 max(0, len(tunggu) - maks))
        q["indeks"] = sudah
    return tunggu[:maks]


def _kumpul_fakta(st, folder: str) -> list[dict]:
    rows = []
    for f in st.list(folder):
        if not f["name"].endswith(".facts.json"):
            continue
        local = cfg.WORK_DIR / f"idx_{re.sub(r'[^A-Za-z0-9_-]', '_', f['id'])[-60:]}.json"
        st.download(f["id"], local)
        doc = json.loads(local.read_text(encoding="utf-8"))
        prio = 0 if doc.get("jenis") in ("presentasi", "pubex", "siaran_pers") else 1
        for x in doc.get("fakta", []):
            if x.get("terverifikasi"):
                rows.append({"topic": x["topik"], "text": x["kalimat"], "period": x.get("periode") or "",
                             "source": x["sumber"], "date": doc.get("tanggal") or doc.get("tahun_laporan") or "",
                             "prio": prio, "file": doc.get("file")})
    rows.sort(key=lambda r: r["date"], reverse=True)          # terbaru dulu, lalu dokumen perusahaan terbaru
    rows.sort(key=lambda r: r["prio"])
    return rows


def rebuild_index(st, tk: str) -> None:
    """Gabungkan semua *.facts.json emiten -> _indeks.json (hanya fakta terverifikasi, terbaru dulu)."""
    rows = _kumpul_fakta(st, st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}"))
    st.write_json(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", INDEX, {"updated": date.today().isoformat(), "facts": rows})


PROFIL = {"bisnis", "operasional"}


def load_facts(st, tk: str, period, segar: bool = False, profil: bool = False) -> list[dict]:
    """Fakta terverifikasi yang relevan untuk periode narasi (tahun yang sama, atau bersifat ke depan).
    segar  = baca langsung dari *.facts.json (tanpa indeks, tanpa menulis apa pun).
    profil = tambahkan fakta bisnis/operasional tahun buku sebelumnya (bahan Company Profile)."""
    try:
        if segar:
            fid = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", create=False)
            idx = {"facts": _kumpul_fakta(st, fid) if fid else []}
        else:
            idx = st.read_json(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", INDEX, default=None) or {}
    except Exception:
        return []
    y4, y2 = str(period.year), str(period.year)[2:]
    lalu = re.compile(rf"{period.year - 1}|\b(?:FY|12M){period.year - 1 - 2000:02d}\b")
    out, tambahan = [], []
    for r in idx.get("facts", []):
        per = r.get("period") or ""
        if y4 in per or re.search(rf"\b\d+[QMH]{y2}\b|\b(?:FY|H[12] ?){y2}\b", per) or r["topic"] in FORWARD:
            out.append(r)
        elif profil and r["topic"] in PROFIL and lalu.search(per):
            tambahan.append(r)
    return out + tambahan[:12]
