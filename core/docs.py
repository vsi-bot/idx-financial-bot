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
    return st.read_json(F["system"], QUEUE, default=None) or {"docs": {}, "retry_after": None}


def save_queue(st, q: dict) -> None:
    q["pending"] = sum(1 for d in q["docs"].values() if d.get("status") in ("antre", "coba_lagi"))
    st.write_json(F["system"], QUEUE, q)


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
    for f, parent, hint in items:
        if not f["name"].lower().endswith(".pdf"):
            continue
        kind, text, local = classify(f["name"]), "", None
        if not kind and parent != unknown:
            continue                                    # laporan keuangan biasa: urusan collector
        if not kind:                                    # file tak dikenal: isi dicek sekali saja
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
                               f"`{F['inbox']}/{F['unknown']}`. Tambahkan kode saham di nama file (mis. `AADI {f['name']}`).",
                               "warn")
            continue
        archive = f["name"].upper().startswith("ARSIP ")     # dokumen lama dari bookmarklet/isi mundur
        dest = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}" + ("/Arsip" if archive else ""))
        others = [c for c in st.list(dest) if not c["is_folder"]]
        other_dir = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}" + ("" if archive else "/Arsip"), create=False)
        if other_dir:
            others += [c for c in st.list(other_dir) if not c["is_folder"]]
        if any(c["name"] == f["name"] or (f.get("md5") and c.get("md5") == f.get("md5")) for c in others):
            # sudah ada (nama sama, atau isi sama walau nama beda): jangan dobel
            st.move(f["id"], st.folder(f"{F['inbox']}/_Duplikat"), parent)
            continue
        mv = st.move(f["id"], dest, parent) or {}
        if archive:                                         # arsip: disimpan saja, tidak diekstrak Gemini
            moved.append(f"{tk}: {f['name']} (arsip)")
            continue
        q = q or load_queue(st)
        q["docs"][mv.get("id") or f["id"]] = {"ticker": tk, "name": f["name"], "kind": kind, "folder": dest, "status": "antre",
                              "added": datetime.now(timezone.utc).isoformat(), "attempts": 0}
        moved.append(f"{tk}: {f['name']}")
    if q:
        q["checked"] = (q.get("checked") or [])[-500:]
        save_queue(st, q)
    if moved:
        discord.status("Dokumen pendukung masuk antrean ekstraksi: " + "; ".join(moved), "info")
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
def extract_pending(st, max_docs: int = 10) -> dict:
    q = load_queue(st)
    now = datetime.now(timezone.utc)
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
    todo = [(fid, d) for fid, d in q["docs"].items() if d.get("status") in ("antre", "coba_lagi")][:max_docs]
    touched = set()
    for fid, d in todo:
        fname = re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json"
        try:                                      # sudah pernah diekstrak (antrean sempat tidak tersimpan)? lewati
            if st.find(d["folder"], fname):
                d.update(status="selesai", vver=d.get("vver", VVER))
                save_queue(st, q)
                continue
        except Exception:
            pass
        local = cfg.WORK_DIR / f"doc_{re.sub(r'[^A-Za-z0-9_-]', '_', fid)[-60:]}.pdf"
        try:
            st.download(fid, local)
            pages = page_texts(local)
            sub = (store.load(d["ticker"]) or {}).get("subsector")
            res = _gemini(local, _prompt(d["ticker"], d["kind"], cfg.sector_questions(sub)))
        except QuotaError as e:
            q["retry_after"] = (now + timedelta(seconds=e.wait_s)).isoformat()
            log.warning("%s: %s", d["name"], e)
            break
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if code in (404, 500, 502, 503, 504) or "timed out" in str(e).lower():
                d["status"] = "coba_lagi"           # gangguan sementara di layanan: tidak dihitung sebagai gagal
                q["retry_after"] = (now + timedelta(minutes=5)).isoformat()
                d["error"] = str(e)[:300]
                log.warning("Ekstraksi %s tertunda (layanan sibuk): %s", d["name"], e)
                break
            d["attempts"] = d.get("attempts", 0) + 1
            d["status"] = "gagal" if d["attempts"] >= 3 else "coba_lagi"
            d["error"] = str(e)[:300]
            log.warning("Ekstraksi %s gagal: %s", d["name"], e)
            continue
        kind = res.get("jenis") if res.get("jenis") in [k for k, _, _ in KINDS] else d["kind"]
        facts, ok = [], 0
        for f in res.get("fakta", []):
            good, why = verify(f, pages)
            f["terverifikasi"], f["cek"] = good, why
            f["sumber"] = _source(d["ticker"], kind, res, int(f.get("halaman") or 0))
            facts.append(f)
            ok += good
        out = {"file": d["name"], "file_id": fid, "ticker": d["ticker"], "jenis": kind, "judul": res.get("judul"),
               "tanggal": res.get("tanggal"), "tahun_laporan": res.get("tahun_laporan"), "model": _MODEL_CACHE.get("m", MODEL),
               "diekstrak": now.isoformat(), "halaman_tanpa_teks": sum(1 for p in pages if not p.strip()),
               "fakta": facts}
        path = cfg.WORK_DIR / (re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json")
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        st.upload(path, d["folder"], path.name, "application/json")
        d.update(status="selesai", jenis=kind, facts=len(facts), verified=ok, done=now.isoformat(), vver=VVER)
        d.pop("error", None)
        touched.add(d["ticker"])
        save_queue(st, q)                         # simpan progres per dokumen
        log.info("%s: %d fakta, %d terverifikasi.", d["name"], len(facts), ok)
        try:
            local.unlink()
        except OSError:
            pass
    else:
        q["retry_after"] = None
    for tk in touched:
        rebuild_index(st, tk)
    save_queue(st, q)
    return q


VVER = 2   # versi pemeriksa kutipan; dokumen lama diperiksa ulang tanpa memanggil Gemini lagi


def reverify(st, q: dict) -> None:
    touched = set()
    for fid, d in q["docs"].items():
        if d.get("status") != "selesai" or d.get("vver", 1) >= VVER:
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


def rebuild_index(st, tk: str) -> None:
    """Gabungkan semua *.facts.json emiten -> _indeks.json (hanya fakta terverifikasi, terbaru dulu)."""
    folder = st.folder(f"{F['emiten']}/{tk}/{SUPPORT_DIR}")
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
    st.write_json(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", INDEX, {"updated": date.today().isoformat(), "facts": rows})


def load_facts(st, tk: str, period) -> list[dict]:
    """Fakta terverifikasi yang relevan untuk periode narasi (tahun yang sama, atau bersifat ke depan)."""
    try:
        idx = st.read_json(f"{F['emiten']}/{tk}/{SUPPORT_DIR}", INDEX, default=None) or {}
    except Exception:
        return []
    y4, y2 = str(period.year), str(period.year)[2:]
    out = []
    for r in idx.get("facts", []):
        per = r.get("period") or ""
        if y4 in per or re.search(rf"\b\dQ{y2}\b|\b\dM{y2}\b|\bFY{y2}\b", per) or r["topic"] in FORWARD:
            out.append(r)
    return out
