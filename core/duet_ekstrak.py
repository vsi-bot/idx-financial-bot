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
from pathlib import Path

from core import config as cfg

log = logging.getLogger("duet_ekstrak")
DIR = f"{cfg.FOLDERS['system']}/_ClaudeDuet/ekstrak"
TEKS_DIR = f"{DIR}/teks"          # teks per halaman untuk PDF besar (konektor Drive Claude menolak unduhan > 10 MB)
TEKS_MIN_BYTES = 9_500_000
SIMPAN_TIAP = 5                   # hasil Claude: antrean disimpan tiap 5 dokumen, baru file hasilnya dipindah
KLAIM_TIAP = 10                   # paket baru: klaim 10 dokumen disimpan dulu, baru paketnya diunggah
YATIM_JAM = 2.0                   # klaim tanpa paket maupun hasil selama ini -> dicek dan dibereskan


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
    Teks dari docs.page_texts: pdfplumber extract_text() yang sama dengan pencocok kutipan bot.
    Dokumen bertanda `ocr` (hasil scan): halaman kosong diisi hasil OCR, angka yang meragukan dicatat di `ragu`."""
    from core import docs
    folder = st.folder(TEKS_DIR)
    name = teks_name(fid, d)
    ex = st.find(folder, name)
    if ex:
        return ex["id"]
    local = cfg.WORK_DIR / f"duett_{_safe(fid)}.pdf"
    st.download(fid, local)
    pages, extra = docs.page_texts(local), {}
    if d.get("ocr"):
        from core import ocr
        pages, ragu = ocr.halaman(local, pages)
        extra = {"ocr": True, "ragu": ragu}
    out = cfg.WORK_DIR / f"duett_{_safe(fid)}.teks.json"
    out.write_text(json.dumps({"file_id": fid, "kode": d["ticker"], "nama_file": d["name"],
                               "jumlah_halaman": len(pages), "halaman": pages, **extra}, ensure_ascii=False),
                   encoding="utf-8")
    info = st.upload(out, folder, name, "application/json")
    try:
        local.unlink()
    except OSError:
        pass
    if not info or not info.get("id"):
        raise RuntimeError(f"unggah {name} tidak mengembalikan ID")
    return info["id"]


def teks_ocr(st, fid: str, d: dict) -> tuple[list[str], list[list[str]]]:
    """(teks per halaman, angka ragu per halaman) dokumen scan; dibuat bila belum ada."""
    lj = cfg.WORK_DIR / f"ocr_{_safe(fid)}.json"
    if not lj.exists():
        st.download(ensure_teks(st, fid, d), lj)
    x = json.loads(lj.read_text(encoding="utf-8"))
    return x["halaman"], x.get("ragu") or []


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
           budget_s: float | None = None) -> int:
    """Sekali sehari: isi antrean Claude Duet sampai `per_putaran` paket aktif, dikelompokkan per emiten.
    force + jumlah: tambah `jumlah` paket baru sekarang (di luar jadwal harian).
    `order` = [(fid, d)] urutan prioritas jalur Gemini.
    Klaim disimpan SEBELUM paketnya diunggah: paket tanpa klaim dianggap basi dan dipindah oleh tidy()."""
    import time
    from core import docs
    s = settings()
    now = datetime.now(timezone.utc)
    t0 = time.monotonic()
    if not force:
        if not due_today(q, now):
            return 0
        q["duet_isi_terakhir"] = (now + timedelta(hours=7)).date().isoformat()
        docs.save_queue(st, q)                        # proses lain tidak ikut mengisi hari ini
    active = sum(1 for d in q["docs"].values() if d.get("status") in ("antre", "coba_lagi") and claimed(d, now))
    room = jumlah if jumlah else s["per_putaran"] - active
    if room <= 0:
        return 0
    folder = st.folder(f"{DIR}/antrean")
    subs, sizes, tickers, siap = {}, {}, set(), []
    n = 0
    from bot2_extractor import store

    def kirim() -> int:
        """Klaim -> simpan -> unggah paket yang sudah disiapkan."""
        stamp = datetime.now(timezone.utc).isoformat()
        for _, d, _, _ in siap:
            d["klaim_claude"] = stamp
        docs.save_queue(st, q)
        ok, gagal = 0, False
        for fid, d, name, path in siap:
            if d.get("status") not in ("antre", "coba_lagi"):
                continue                              # baru saja dituntaskan jalur lain
            try:
                if path is not None:
                    st.upload(path, folder, name, "application/json")
                ok += 1
                tickers.add(d["ticker"])
            except Exception as e:
                log.warning("Paket %s gagal diunggah; klaim dilepas: %s", d["name"], e)
                d.pop("klaim_claude", None)
                gagal = True
        if gagal:
            docs.save_queue(st, q)
        siap.clear()
        return ok

    for fid, d in _group(order):
        if n + len(siap) >= room:
            break
        if budget_s and time.monotonic() - t0 > budget_s:
            log.info("Batas waktu pengisian tercapai; sisa paket diisi pada pengisian berikutnya.")
            break
        if d.get("status") not in ("antre", "coba_lagi") or claimed(d):
            continue
        name = pkg_name(fid, d)
        path = None
        if not st.find(folder, name):                 # paket sudah ada (mis. dari putaran lain) -> cukup diklaim
            if d["ticker"] not in subs:
                subs[d["ticker"]] = (store.load(d["ticker"]) or {}).get("subsector")
            teks_id = ""
            if d.get("ocr") or _pdf_size(st, fid, d, sizes) >= TEKS_MIN_BYTES:
                try:
                    teks_id = ensure_teks(st, fid, d)          # teks dulu sampai berhasil, baru paketnya
                except Exception as e:
                    log.warning("File teks %s gagal dibuat; paket ditunda: %s", d["name"], e)
                    continue
            prompt = docs._prompt(d["ticker"], d["kind"], cfg.sector_questions(subs[d["ticker"]]))
            path = cfg.WORK_DIR / f"duetx_{_safe(fid)}.json"
            path.write_text(json.dumps(_package(fid, d, prompt, teks_id), ensure_ascii=False, indent=1), encoding="utf-8")
        siap.append((fid, d, name, path))
        if len(siap) >= KLAIM_TIAP:
            n += kirim()
    if siap:
        n += kirim()
    if n:
        log.info("%d dokumen (%d emiten) dipaketkan untuk Claude Duet hari ini.", n, len(tickers))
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
    """hasil/*.json -> verifikasi kutipan ke PDF -> .facts.json di folder emiten. Mengembalikan emiten yang berubah.
    Status disimpan dulu, baru file hasil & paketnya dipindah: bila putaran terputus, hasilnya terbaca lagi."""
    from core import docs
    touched = set()
    hasil = st.folder(f"{DIR}/hasil", create=False)
    if not hasil:
        return touched
    antrean = st.folder(f"{DIR}/antrean", create=False)
    files = [f for f in st.list(hasil) if f["name"].lower().endswith(".json")]
    if not files:
        return touched
    docs.refresh_queue(st, q)
    now = datetime.now(timezone.utc)
    beres = []

    def tutup():
        """Simpan status, lalu bereskan file hasil, paket, dan teksnya."""
        if not beres:
            return
        docs.save_queue(st, q)
        for f, fid, d in beres:
            _done(st, f, hasil)
            if antrean and d:
                for nm in {pkg_name(fid, d), f"{fid}.json"}:
                    pk = st.find(antrean, nm)
                    if pk:
                        _done(st, pk, antrean)
            if d and d.get("status") in ("selesai", "rusak"):
                _drop_teks(st, fid, d)
        beres.clear()

    for f in files:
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
                try:
                    pages = teks_ocr(st, fid, d)[0] if d.get("ocr") else docs.page_texts(local)
                except Exception as e:
                    if d.get("ocr") or res["fakta"]:
                        raise
                    _rusak(d, e)                          # PDF rusak dan Claude juga tidak bisa membacanya
                    beres.append((f, fid, d))
                    continue
                if perlu_ocr(d, pages, res):
                    ulangi(d, ocr=True)
                    beres.append((f, fid, d))
                    log.info("%s: hasil scan tanpa teks, diulang dengan OCR.", d["name"])
                    continue
                docs._save_result(st, q, fid, d, local, pages, res, now, model="claude-duet")
                d.pop("klaim_claude", None)
                touched.add(d["ticker"])
            except Exception as e:
                log.warning("Verifikasi hasil Claude %s gagal: %s", d["name"], e)
                continue                                  # coba lagi putaran berikutnya
        beres.append((f, fid, d))
        if len(beres) >= SIMPAN_TIAP:
            tutup()
    tutup()
    return touched


WAJAR = re.compile(r"surat pengantar (?!dan )|cover letter|daftar hadir|attend|formulir|perubahan (waktu|jadwal)|"
                   r"versi (awal|bahasa)|salinan|bukti publikasi|laporan keuangan audit", re.I)


def perlu_ocr(d: dict, pages: list[str], res: dict) -> bool:
    """Dokumen scan (>= 2 halaman tanpa teks) yang hasilnya kosong dan bukan surat pengantar/daftar hadir."""
    kosong = sum(1 for p in pages if not (p or "").strip())
    return (not d.get("ocr") and not res.get("fakta") and kosong >= 2 and kosong >= len(pages) / 2
            and not WAJAR.search(res.get("judul") or ""))


def ulangi(d: dict, ocr: bool = False) -> None:
    """Dokumen kembali ke antrean walaupun .facts.json lamanya sudah ada."""
    for k in ("facts", "verified", "done", "error", "klaim_claude", "vver"):
        d.pop(k, None)
    d.update(status="antre", attempts=0, ulang=datetime.now(timezone.utc).isoformat())
    if ocr:
        d["ocr"] = True


def _rusak(d: dict, e: Exception) -> None:
    from core import activity
    d.pop("klaim_claude", None)
    d.update(status="rusak", alasan=f"PDF rusak, perlu diunggah ulang: {e}"[:200])
    activity.add(f"{d['ticker']}: PDF rusak dan dilewati, mohon unggah ulang: {d['name']}", "warn")
    log.warning("%s: PDF rusak, dilewati (%s).", d["name"], e)


def cek_kosong(st, q: dict) -> dict:
    """Pilah dokumen 'selesai' tanpa fakta (sekali per dokumen): yang seharusnya ada isinya kembali ke antrean.
    - hasil scan >= 2 halaman yang bukan surat pengantar/daftar hadir -> diulang dengan OCR
    - hasil Gemini yang teksnya panjang (>= 3 halaman atau >= 3.000 huruf) -> diulang"""
    from core import docs
    n = {"ocr": [], "ulang": [], "wajar": 0, "gagal": 0}
    for fid, d in list(q["docs"].items()):
        if d.get("status") != "selesai" or d.get("facts") or d.get("kosong_ok") or d.get("ocr"):
            continue
        try:
            f = st.find(d["folder"], re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json")
            lj = cfg.WORK_DIR / f"kosong_{_safe(fid)}.json"
            old = json.loads(Path(st.download(f["id"], lj)).read_text(encoding="utf-8")) if f else {}
            fk = old.get("fakta") or []
            if fk:                                     # hanya jumlahnya yang belum tercatat
                d.update(facts=len(fk), verified=sum(1 for x in fk if x.get("terverifikasi")))
                continue
            scan, gem = (old.get("halaman_tanpa_teks") or 0) >= 2, not str(old.get("model") or "").startswith("claude")
            if WAJAR.search(old.get("judul") or "") or not (scan or gem):
                d["kosong_ok"] = True
                n["wajar"] += 1
                continue
            lp = lj.with_suffix(".pdf")
            st.download(fid, lp)
            pages = docs.page_texts(lp)
            lp.unlink(missing_ok=True)
            if perlu_ocr(d, pages, old):
                ulangi(d, ocr=True)
                n["ocr"].append(d["name"])
            elif gem and (len(pages) >= 3 or sum(map(len, pages)) >= 3000):
                ulangi(d)
                n["ulang"].append(d["name"])
            else:
                d["kosong_ok"] = True
                n["wajar"] += 1
        except Exception as e:
            log.warning("%s belum bisa diperiksa: %s", d["name"], e)
            n["gagal"] += 1
        if (len(n["ocr"]) + len(n["ulang"]) + n["wajar"]) % 25 == 0:
            docs.save_queue(st, q)
    docs.save_queue(st, q)
    return n


def release(st, q: dict) -> int:
    """Klaim kedaluwarsa: paket dipindah ke _diproses, dokumen kembali ke antrean umum."""
    from core import docs
    docs.refresh_queue(st, q)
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
    from core import docs
    files = st.list(antrean)
    docs.refresh_queue(st, q)                 # SESUDAH daftar paket: klaim paket di daftar itu pasti sudah tersimpan
    now, seen, n = datetime.now(timezone.utc), set(), 0
    for f in files:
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


def pulihkan(st, q: dict) -> tuple[int, int]:
    """Dokumen berklaim yang paket dan hasilnya sudah tidak ada (catatannya pernah tertimpa): bila .facts.json-nya
    sudah ada di folder emiten -> 'selesai'; bila tidak -> klaim dilepas, kembali ke antrean umum."""
    from core import docs
    now = datetime.now(timezone.utc)
    ada = set()
    for sub in ("antrean", "hasil"):
        fol = st.folder(f"{DIR}/{sub}", create=False)
        ada |= {fid_of(f["name"]) for f in (st.list(fol) if fol else [])}
    docs.refresh_queue(st, q)
    batas = now - timedelta(hours=YATIM_JAM)
    selesai = lepas = 0
    for fid, d in list(q["docs"].items()):
        if fid in ada or d.get("status") not in ("antre", "coba_lagi") or not d.get("klaim_claude") \
                or datetime.fromisoformat(d["klaim_claude"]) > batas:
            continue
        try:
            f = st.find(d["folder"], re.sub(r"\.pdf$", "", d["name"], flags=re.I) + ".facts.json")
            if f:
                lj = cfg.WORK_DIR / f"duetf_{_safe(fid)}.json"
                st.download(f["id"], lj)
                doc = json.loads(lj.read_text(encoding="utf-8"))
                if d.get("ulang") and (doc.get("diekstrak") or "") < d["ulang"]:
                    d.pop("klaim_claude", None)          # hasil lama; dokumen ini memang diminta diulang
                    lepas += 1
                    continue
                fk = doc.get("fakta") or []
                d.update(status="selesai", jenis=doc.get("jenis") or d["kind"], facts=len(fk),
                         verified=sum(1 for x in fk if x.get("terverifikasi")),
                         done=doc.get("diekstrak") or now.isoformat(), vver=docs.VVER)
                d.pop("error", None)
                selesai += 1
            else:
                lepas += 1
            d.pop("klaim_claude", None)
        except Exception as e:
            log.warning("Status %s belum bisa dipulihkan: %s", d["name"], e)
    if selesai or lepas:
        docs.save_queue(st, q)
        log.info("Catatan antrean dipulihkan: %d dokumen ternyata sudah selesai, %d klaim tanpa paket dilepas.",
                 selesai, lepas)
    return selesai, lepas


def sync(st, q: dict, order: list | None = None) -> set:
    """Satu putaran jalur Claude: ambil hasil, lepas klaim kedaluwarsa, isi paket baru."""
    if not settings()["enabled"]:
        return set()
    from core import docs
    touched = ingest(st, q)
    pulihkan(st, q)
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
