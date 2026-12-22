"""Jalur kedua ekstraksi dokumen pendukung: Claude Duet (di samping Gemini API).

Folder Drive `_Sistem/_ClaudeDuet/ekstrak`:
  antrean/<file_id>.json   paket dari bot: link PDF, emiten, jenis, prompt & format hasil (sama dengan jalur Gemini)
  hasil/<file_id>.json     fakta dari Claude Duet -> diverifikasi bot (kutipan dicocokkan ke teks PDF, oleh kode)
  _diproses/               paket & hasil yang sudah selesai / kedaluwarsa

Kedua jalur memakai satu antrean (`_Sistem/antrean_ekstrak.json`):
- dokumen yang dipaketkan untuk Claude diberi `klaim_claude` (waktu) -> jalur Gemini melewatinya;
- klaim lepas otomatis setelah `kunci_jam` jam tanpa hasil -> dokumen kembali ke antrean umum;
- hasil mana pun yang masuk lebih dulu dan lolos verifikasi dipakai; hasil kedua diabaikan.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone

from core import config as cfg

log = logging.getLogger("duet_ekstrak")
DIR = f"{cfg.FOLDERS['system']}/_ClaudeDuet/ekstrak"


def settings() -> dict:
    s = (cfg.SETTINGS.get("claude_duet") or {}).get("ekstrak") or {}
    return {"enabled": bool(s.get("enabled", False)), "per_putaran": int(s.get("paket_aktif", 10)),
            "kunci_jam": float(s.get("kunci_jam", 24))}


def claimed(d: dict, now: datetime | None = None) -> bool:
    """True bila dokumen sedang dikerjakan Claude Duet (klaim belum kedaluwarsa)."""
    t = d.get("klaim_claude")
    if not t:
        return False
    now = now or datetime.now(timezone.utc)
    return datetime.fromisoformat(t) > now - timedelta(hours=settings()["kunci_jam"])


def _package(fid: str, d: dict, prompt: str) -> dict:
    from core import docs
    return {
        "file_id": fid,
        "link_pdf": f"https://drive.google.com/file/d/{fid}/view",
        "kode": d["ticker"], "nama_file": d["name"], "jenis_dugaan": d["kind"],
        "instruksi": prompt,
        "cara_baca_pdf": ("Unduh PDF utuh (jangan hanya pratinjau 80 halaman), baca per halaman dengan pdfplumber; "
                          "halaman pertama file = 1. Kutipan disalin persis dari teks halaman itu."),
        "topik_yang_boleh": docs.TOPICS,
        "jenis_yang_boleh": [k for k, _, _ in docs.KINDS] + ["lainnya"],
        "format_hasil": {"file_id": fid, "jenis": "annual_report|pubex|...", "judul": "", "tanggal": "YYYY-MM-DD",
                         "tahun_laporan": "", "fakta": [{"topik": "", "kalimat": "", "periode": "", "halaman": 1,
                                                          "kutipan": ""}]},
        "simpan_ke": f"{DIR}/hasil/{fid}.json",
        "dibuat": datetime.now(timezone.utc).isoformat(),
    }


def export(st, q: dict, order: list) -> int:
    """Tambah paket sampai jumlah paket aktif = per_putaran. `order` = [(fid, d)] urutan prioritas jalur Gemini."""
    from core import docs
    s = settings()
    now = datetime.now(timezone.utc)
    active = sum(1 for d in q["docs"].values() if d.get("status") in ("antre", "coba_lagi") and claimed(d, now))
    room = s["per_putaran"] - active
    if room <= 0:
        return 0
    folder = st.folder(f"{DIR}/antrean")
    n = 0
    subs = {}
    from bot2_extractor import store
    for fid, d in order:
        if n >= room:
            break
        if d.get("status") not in ("antre", "coba_lagi") or claimed(d, now):
            continue
        if d["ticker"] not in subs:
            subs[d["ticker"]] = (store.load(d["ticker"]) or {}).get("subsector")
        prompt = docs._prompt(d["ticker"], d["kind"], cfg.sector_questions(subs[d["ticker"]]))
        if st.find(folder, f"{fid}.json"):              # paket sudah ada (mis. dari putaran lain) -> jangan dobel
            d["klaim_claude"] = now.isoformat()
            n += 1
            continue
        path = cfg.WORK_DIR / f"duetx_{_safe(fid)}.json"
        path.write_text(json.dumps(_package(fid, d, prompt), ensure_ascii=False, indent=1), encoding="utf-8")
        st.upload(path, folder, f"{fid}.json", "application/json")
        d["klaim_claude"] = now.isoformat()
        n += 1
    if n:
        log.info("%d dokumen dipaketkan untuk Claude Duet.", n)
    return n


def _safe(fid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", fid)[-60:]


def _done(st, f: dict, src_folder: str) -> None:
    try:
        st.move(f["id"], st.folder(f"{DIR}/_diproses"), src_folder)
    except Exception as e:
        log.warning("Gagal memindahkan %s ke _diproses: %s", f.get("name"), e)


def ingest(st, q: dict) -> set:
    """hasil/*.json -> verifikasi kutipan ke PDF -> .facts.json di folder emiten. Mengembalikan emiten yang berubah."""
    from core import docs
    touched = set()
    hasil = st.folder(f"{DIR}/hasil", create=False)
    if not hasil:
        return touched
    antrean = st.folder(f"{DIR}/antrean", create=False)
    now = datetime.now(timezone.utc)
    for f in st.list(hasil):
        if not f["name"].lower().endswith(".json"):
            continue
        fid = f["name"][:-5]
        d = q["docs"].get(fid)
        try:
            lj = cfg.WORK_DIR / f"duetr_{_safe(fid)}.json"
            st.download(f["id"], lj)
            res = json.loads(lj.read_text(encoding="utf-8"))
        except Exception as e:
            log.warning("Hasil Claude %s tidak terbaca: %s", f["name"], e)
            _done(st, f, hasil)
            continue
        if not d:
            log.warning("Hasil Claude %s: dokumen tidak ada di antrean.", f["name"])
        elif d.get("status") == "selesai":
            log.info("%s sudah diekstrak jalur lain; hasil Claude diabaikan.", d["name"])
        elif not isinstance(res.get("fakta"), list):
            log.warning("Hasil Claude %s tanpa daftar 'fakta'; dokumen kembali ke antrean.", d["name"])
            d.pop("klaim_claude", None)
        else:
            local = cfg.WORK_DIR / f"duetp_{_safe(fid)}.pdf"
            try:
                st.download(fid, local)
                pages = docs.page_texts(local)
                docs._save_result(st, q, fid, d, local, pages, res, now, model="claude-duet")
                d.pop("klaim_claude", None)
                touched.add(d["ticker"])
            except Exception as e:
                log.warning("Verifikasi hasil Claude %s gagal: %s", d["name"], e)
                continue                                  # coba lagi putaran berikutnya
        _done(st, f, hasil)
        if antrean:
            pk = st.find(antrean, f["name"])
            if pk:
                _done(st, pk, antrean)
    return touched


def release(st, q: dict) -> int:
    """Klaim kedaluwarsa: paket dipindah ke _diproses, dokumen kembali ke antrean umum."""
    now = datetime.now(timezone.utc)
    stale = [fid for fid, d in q["docs"].items() if d.get("klaim_claude") and not claimed(d, now)]
    if not stale:
        return 0
    antrean = st.folder(f"{DIR}/antrean", create=False)
    for fid in stale:
        q["docs"][fid].pop("klaim_claude", None)
        if antrean:
            pk = st.find(antrean, f"{fid}.json")
            if pk:
                _done(st, pk, antrean)
    log.info("%d paket Claude Duet kedaluwarsa; dokumennya kembali ke antrean umum.", len(stale))
    return len(stale)


def tidy(st, q: dict) -> int:
    """Paket yang tidak lagi dikerjakan (dokumen selesai / klaim lepas) atau salinan ganda -> _diproses."""
    antrean = st.folder(f"{DIR}/antrean", create=False)
    if not antrean:
        return 0
    now, seen, n = datetime.now(timezone.utc), set(), 0
    for f in st.list(antrean):
        if not f["name"].lower().endswith(".json"):
            continue
        d = q["docs"].get(f["name"][:-5])
        live = d and d.get("status") in ("antre", "coba_lagi") and claimed(d, now)
        if not live or f["name"] in seen:
            _done(st, f, antrean)
            n += 1
        seen.add(f["name"])
    if n:
        log.info("%d paket Claude Duet basi/ganda dipindah ke _diproses.", n)
    return n


def sync(st, q: dict, order: list | None = None) -> set:
    """Satu putaran jalur Claude: ambil hasil, lepas klaim kedaluwarsa, isi paket baru."""
    if not settings()["enabled"]:
        return set()
    from core import docs
    touched = ingest(st, q)
    release(st, q)
    tidy(st, q)
    if order is None:
        order = docs.priority_order(st, q)
    export(st, q, order)
    return touched
