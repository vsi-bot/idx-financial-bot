"""Jalur kedua ekstraksi dokumen pendukung: Claude Duet (di samping Gemini API).

Folder Drive `_Sistem/_ClaudeDuet/ekstrak`:
  antrean/KODE__<file_id>.json   paket dari bot (diisi sekali sehari, dikelompokkan per emiten): link PDF, emiten, jenis, prompt & format hasil (sama dengan jalur Gemini)
  hasil/KODE__<file_id>.json     fakta dari Claude Duet -> diverifikasi bot (kutipan dicocokkan ke teks PDF, oleh kode)
  teks/KODE__<file_id>.teks.json  teks per halaman PDF >= 9,5 MB (pdfplumber yang sama dengan pencocok kutipan)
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
TEKS_DIR = f"{DIR}/teks"          # teks per halaman untuk PDF besar (konektor Drive Claude menolak unduhan > 10 MB)
TEKS_MIN_BYTES = 9_500_000


def settings() -> dict:
    s = (cfg.SETTINGS.get("claude_duet") or {}).get("ekstrak") or {}
    return {"enabled": bool(s.get("enabled", False)), "per_putaran": int(s.get("paket_harian", s.get("paket_aktif", 10))),
            "kunci_jam": float(s.get("kunci_jam", 24)), "jam_isi": int(s.get("jam_isi_wib", 6))}


def pkg_name(fid: str, d: dict) -> str:
    """Nama paket dikelompokkan per emiten: 'KODE__<file_id>.json' (urut abjad = urut emiten di Drive)."""
    return f"{d['ticker']}__{fid}.json"


def fid_of(name: str) -> str:
    """file_id dari nama paket/hasil ('KODE__<id>.json' atau '<id>.json')."""
    base = name[:-5] if name.lower().endswith(".json") else name
    return base.split("__", 1)[1] if "__" in base else base


def claimed(d: dict, now: datetime | None = None) -> bool:
    """True bila dokumen sedang dikerjakan Claude Duet (klaim belum kedaluwarsa)."""
    t = d.get("klaim_claude")
    if not t:
        return False
    now = now or datetime.now(timezone.utc)
    return datetime.fromisoformat(t) > now - timedelta(hours=settings()["kunci_jam"])


def teks_name(fid: str, d: dict) -> str:
    return f"{d['ticker']}__{fid}.teks.json"


def _pdf_size(st, fid: str, d: dict, cache: dict) -> int:
    """Ukuran PDF dari daftar isi foldernya (satu panggilan per folder)."""
    fol = d.get("folder")
    if fol not in cache:
        try:
            cache[fol] = {f["id"]: int(f.get("size") or 0) for f in st.list(fol)}
        except Exception as e:
            log.warning("Isi folder %s tidak terbaca untuk cek ukuran: %s", fol, e)
            cache[fol] = {}
    return cache[fol].get(fid, 0)


def ensure_teks(st, fid: str, d: dict) -> str:
    """Buat (atau pakai yang ada) KODE__<file_id>.teks.json di ekstrak/teks; kembalikan ID Drive-nya.
    Teks dari docs.page_texts: pdfplumber extract_text() yang sama dengan pencocok kutipan bot, tanpa OCR.
    Halaman kosong (hasil scan) tetap disimpan apa adanya."""
    from core import docs
    folder = st.folder(TEKS_DIR)
    name = teks_name(fid, d)
    ex = st.find(folder, name)
    if ex:
        return ex["id"]
    local = cfg.WORK_DIR / f"duett_{_safe(fid)}.pdf"
    st.download(fid, local)
    pages = docs.page_texts(local)
    out = cfg.WORK_DIR / f"duett_{_safe(fid)}.teks.json"
    out.write_text(json.dumps({"file_id": fid, "kode": d["ticker"], "nama_file": d["name"],
                               "jumlah_halaman": len(pages), "halaman": pages}, ensure_ascii=False),
                   encoding="utf-8")
    info = st.upload(out, folder, name, "application/json")
    try:
        local.unlink()
    except OSError:
        pass
    if not info or not info.get("id"):
        raise RuntimeError(f"unggah {name} tidak mengembalikan ID")
    return info["id"]


def _package(fid: str, d: dict, prompt: str, teks_id: str = "") -> dict:
    from core import docs
    return {
        "file_id": fid,
        "link_pdf": f"https://drive.google.com/file/d/{fid}/view",
        "kode": d["ticker"], "nama_file": d["name"], "jenis_dugaan": d["kind"],
        "instruksi": prompt,
        "teks_file_id": teks_id,
        "cara_baca_pdf": ("Bila teks_file_id terisi (PDF besar), baca file teks itu: halaman[0] = halaman 1, jangan unduh "
                          "PDF-nya. Bila kosong, unduh PDF utuh (jangan hanya pratinjau 80 halaman), baca per halaman dengan "
                          "pdfplumber; halaman pertama file = 1. Kutipan disalin persis dari teks halaman itu."),
        "topik_yang_boleh": docs.TOPICS,
        "jenis_yang_boleh": [k for k, _, _ in docs.KINDS] + ["lainnya"],
        "format_hasil": {"file_id": fid, "jenis": "annual_report|pubex|...", "judul": "", "tanggal": "YYYY-MM-DD",
                         "tahun_laporan": "", "fakta": [{"topik": "", "kalimat": "", "periode": "", "halaman": 1,
                                                          "kutipan": ""}]},
        "simpan_ke": f"{DIR}/hasil/{pkg_name(fid, d)}",
        "dibuat": datetime.now(timezone.utc).isoformat(),
    }


def _group(order: list) -> list:
    """Urutan prioritas, tetapi dokumen satu emiten dikumpulkan berurutan (emiten diurut menurut dokumen terdepannya)."""
    by, seq = {}, []
    for fid, d in order:
        if d["ticker"] not in by:
            by[d["ticker"]] = []
            seq.append(d["ticker"])
        by[d["ticker"]].append((fid, d))
    return [x for t in seq for x in by[t]]


def due_today(q: dict, now: datetime | None = None) -> bool:
    """Pengisian harian: sekali per hari (WIB), mulai jam_isi WIB."""
    now = now or datetime.now(timezone.utc)
    wib = now + timedelta(hours=7)
    return wib.hour >= settings()["jam_isi"] and q.get("duet_isi_terakhir") != wib.date().isoformat()


def export(st, q: dict, order: list, force: bool = False, jumlah: int | None = None,
           budget_s: float | None = None, on_progress=None) -> int:
    """Sekali sehari: isi antrean Claude Duet sampai `per_putaran` paket aktif, dikelompokkan per emiten.
    force + jumlah: tambah `jumlah` paket baru sekarang (di luar jadwal harian).
    `order` = [(fid, d)] urutan prioritas jalur Gemini."""
    import time
    from core import docs
    s = settings()
    now = datetime.now(timezone.utc)
    t0 = time.monotonic()
    if not (force or due_today(q, now)):
        return 0
    if not force:
        q["duet_isi_terakhir"] = (now + timedelta(hours=7)).date().isoformat()
    active = sum(1 for d in q["docs"].values() if d.get("status") in ("antre", "coba_lagi") and claimed(d, now))
    room = jumlah if jumlah else s["per_putaran"] - active
    if room <= 0:
        return 0
    folder = st.folder(f"{DIR}/antrean")
    n = 0
    subs, sizes = {}, {}
    from bot2_extractor import store
    for fid, d in _group(order):
        if n >= room:
            break
        if budget_s and time.monotonic() - t0 > budget_s:
            log.info("Batas waktu pengisian tercapai; sisa paket diisi pada pengisian berikutnya.")
            break
        if d.get("status") not in ("antre", "coba_lagi") or claimed(d, now):
            continue
        name = pkg_name(fid, d)
        if st.find(folder, name):                     # paket sudah ada (mis. dari putaran lain) -> jangan dobel
            d["klaim_claude"] = now.isoformat()
            n += 1
            continue
        if d["ticker"] not in subs:
            subs[d["ticker"]] = (store.load(d["ticker"]) or {}).get("subsector")
        teks_id = ""
        if _pdf_size(st, fid, d, sizes) >= TEKS_MIN_BYTES:
            try:
                teks_id = ensure_teks(st, fid, d)          # teks dulu sampai berhasil, baru paketnya
            except Exception as e:
                log.warning("File teks %s gagal dibuat; paket ditunda: %s", d["name"], e)
                continue
        prompt = docs._prompt(d["ticker"], d["kind"], cfg.sector_questions(subs[d["ticker"]]))
        path = cfg.WORK_DIR / f"duetx_{_safe(fid)}.json"
        path.write_text(json.dumps(_package(fid, d, prompt, teks_id), ensure_ascii=False, indent=1), encoding="utf-8")
        st.upload(path, folder, name, "application/json")
        d["klaim_claude"] = now.isoformat()
        n += 1
        if on_progress and n % 10 == 0:
            on_progress()                               # simpan klaim berkala (PDF besar butuh waktu)
    if n:
        log.info("%d dokumen (%d emiten) dipaketkan untuk Claude Duet hari ini.", n,
                 len({q["docs"][f]["ticker"] for f, d in order if d.get("klaim_claude") == now.isoformat()}))
    return n


def _safe(fid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", fid)[-60:]


def _drop_teks(st, fid: str, d: dict | None) -> None:
    """File teks ikut dipindah ke _diproses setelah paketnya selesai/kedaluwarsa."""
    if not d:
        return
    tf = st.folder(TEKS_DIR, create=False)
    if tf:
        f = st.find(tf, teks_name(fid, d))
        if f:
            _done(st, f, tf)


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
        fid = fid_of(f["name"])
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
        if antrean and d:
            for nm in {pkg_name(fid, d), f"{fid}.json"}:
                pk = st.find(antrean, nm)
                if pk:
                    _done(st, pk, antrean)
        if d and d.get("status") == "selesai":
            _drop_teks(st, fid, d)
    return touched


def release(st, q: dict) -> int:
    """Klaim kedaluwarsa: paket dipindah ke _diproses, dokumen kembali ke antrean umum."""
    now = datetime.now(timezone.utc)
    stale = [fid for fid, d in q["docs"].items() if d.get("klaim_claude") and not claimed(d, now)]
    if not stale:
        return 0
    antrean = st.folder(f"{DIR}/antrean", create=False)
    for fid in stale:
        d = q["docs"][fid]
        d.pop("klaim_claude", None)
        _drop_teks(st, fid, d)
        if antrean:
            for nm in {pkg_name(fid, d), f"{fid}.json"}:
                pk = st.find(antrean, nm)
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
        d = q["docs"].get(fid_of(f["name"]))
        live = d and d.get("status") in ("antre", "coba_lagi") and claimed(d, now)
        if not live or f["name"] in seen:
            _done(st, f, antrean)
            if not live:
                _drop_teks(st, fid_of(f["name"]), d)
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


def backfill_teks(st, q: dict, only: set | None = None) -> list:
    """Sekali jalan: paket aktif tanpa teks_file_id untuk PDF besar -> buat file teks, tambahkan teks_file_id ke
    paket lama (nama paket, status dan klaim tidak berubah; unggah nama sama = isi ditimpa). Kembalikan laporan."""
    antrean = st.folder(f"{DIR}/antrean", create=False)
    rep, sizes = [], {}
    if not antrean:
        return rep
    for f in st.list(antrean):
        if not f["name"].lower().endswith(".json") or (only and f["name"][:-5] not in only):
            continue
        fid = fid_of(f["name"])
        d = q["docs"].get(fid)
        if not d:
            rep.append((f["name"], "dokumen tidak ada di antrean"))
            continue
        local = cfg.WORK_DIR / f"duetb_{_safe(fid)}.json"
        st.download(f["id"], local)
        pkg = json.loads(local.read_text(encoding="utf-8"))
        if pkg.get("teks_file_id"):
            rep.append((f["name"], f"sudah ada {pkg['teks_file_id']}"))
            continue
        size = _pdf_size(st, fid, d, sizes)
        if only is None and size < TEKS_MIN_BYTES:
            continue
        try:
            tid = ensure_teks(st, fid, d)
        except Exception as e:
            rep.append((f["name"], f"GAGAL membuat teks: {e}"))
            continue
        pkg["teks_file_id"] = tid
        pkg["cara_baca_pdf"] = _package(fid, d, "", tid)["cara_baca_pdf"]
        local.write_text(json.dumps(pkg, ensure_ascii=False, indent=1), encoding="utf-8")
        st.upload(local, antrean, f["name"], "application/json")
        rep.append((f["name"], f"teks {tid} ({size:,} byte)"))
    return rep
