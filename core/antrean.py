"""Simpan antrean ekstraksi tanpa menimpa perubahan proses lain.

`_Sistem/antrean_ekstrak.json` ditulis oleh dua workflow yang bisa jalan bersamaan ("IDX Financial Bot" dan
"Ekstrak dokumen pendukung"). Dulu tiap proses membaca file di awal lalu menulis balik seluruh isinya beberapa menit
kemudian, sehingga status 'selesai' atau klaim yang disimpan proses lain di antaranya hilang.

Sekarang setiap simpan = baca versi terbaru -> gabungkan tiga arah (versi saat dibaca, versi proses ini, versi terbaru)
-> tulis -> baca lagi untuk memastikan tidak tertimpa, diulang bila perlu. Hanya kolom yang diubah proses ini yang
menang; selebihnya ikut versi terbaru.
"""
from __future__ import annotations

import copy
import json
import logging
import random
import time

log = logging.getLogger("antrean")
MENUNGGU = ("antre", "coba_lagi")
TINGKAT = {"selesai": 2, "dilewati": 1, "dibuang": 1, "rusak": 1}      # status akhir tidak boleh mundur karena salinan lama
ULANG = 6
JEDA_S = 1.5                    # jeda antar percobaan baca
CEK_S = 6.0                     # tunggu sebelum memastikan: lebih lama dari jarak baca->tulis proses lain (1-3 detik)
_HILANG = object()


class Antrean(dict):
    """dict biasa + salinan isi saat terakhir dibaca/disimpan (dasar penggabungan)."""
    dasar: dict | None = None


def _bersih(q: dict) -> dict:
    """Salinan murni JSON, agar bisa dibandingkan dengan isi file."""
    return json.loads(json.dumps(q, ensure_ascii=False, default=str))


def _gabung_kolom(dasar: dict, kita: dict, lain: dict, lewati=()) -> dict:
    out = {}
    for k in list(lain) + [k for k in kita if k not in lain]:
        if k in lewati:
            continue
        b, o, t = dasar.get(k, _HILANG), kita.get(k, _HILANG), lain.get(k, _HILANG)
        v = t if o == b else o                              # kolom yang tidak kita ubah ikut versi terbaru
        if v is not _HILANG:
            out[k] = copy.deepcopy(v)
    return out


def _gabung_dokumen(dasar: dict, kita: dict, lain: dict) -> dict:
    tk, tl = TINGKAT.get(kita.get("status"), 0), TINGKAT.get(lain.get("status"), 0)
    if lain.get("status") != dasar.get("status") and tl > tk:
        out = copy.deepcopy(lain)                           # proses lain sudah menuntaskan dokumen ini
    else:
        out = _gabung_kolom(dasar, kita, lain)
    if out.get("status") == "selesai":
        out.pop("klaim_claude", None)
    return out


def gabung(dasar: dict, kita: dict, lain: dict) -> dict:
    """Gabungan tiga arah seluruh antrean."""
    out = _gabung_kolom(dasar, kita, lain, lewati=("docs", "pending", "checked"))
    cek = list(lain.get("checked") or [])
    ada = set(cek)
    cek += [x for x in kita.get("checked") or [] if x not in ada]
    if cek or "checked" in lain or "checked" in kita:
        out["checked"] = cek[-500:]
    bd, kd, ld = dasar.get("docs") or {}, kita.get("docs") or {}, lain.get("docs") or {}
    docs = {}
    for fid in list(ld) + [f for f in kd if f not in ld]:
        b, o, t = bd.get(fid), kd.get(fid), ld.get(fid)
        if o is None:
            if b is None:
                docs[fid] = copy.deepcopy(t)                # ditambah proses lain (kalau b ada: kita yang menghapus)
        elif t is None:
            if b is None or o != b:
                docs[fid] = copy.deepcopy(o)                # ditambah/diubah kita (selain itu: dihapus proses lain)
        else:
            docs[fid] = _gabung_dokumen(b or {}, o, t)
    out["docs"] = docs
    out["pending"] = sum(1 for d in docs.values() if d.get("status") in MENUNGGU)
    return out


def _terapkan(q: dict, baru: dict) -> None:
    """Isi q diganti di tempat: objek dokumen yang sedang dipegang kode lain tetap objek yang sama."""
    lama = q.get("docs") or {}
    docs = {}
    for fid, d in baru["docs"].items():
        obj = lama.get(fid)
        if obj is None:
            obj = {}
        obj.clear()
        obj.update(copy.deepcopy(d))
        docs[fid] = obj
    lama.clear()
    lama.update(docs)
    for k in [k for k in q if k not in baru]:
        del q[k]
    for k, v in baru.items():
        q[k] = lama if k == "docs" else copy.deepcopy(v)
    if isinstance(q, Antrean):
        q.dasar = copy.deepcopy(baru)


def _baca(st, folder: str, nama: str, dasar: dict) -> dict:
    """Versi terbaru di Drive. File hilang/rusak padahal tadinya berisi: pakai dasar, jangan anggap semua dihapus."""
    for i in range(3):
        isi = st.read_json(folder, nama, default=None)
        if isinstance(isi, dict) and isinstance(isi.get("docs"), dict) and (isi["docs"] or not dasar.get("docs")):
            return isi
        if not dasar.get("docs"):
            return {"docs": {}}
        time.sleep(JEDA_S * (i + 1))
    log.warning("%s tidak terbaca saat menyimpan; memakai versi terakhir yang dibaca.", nama)
    return dasar


def muat(st, folder: str, nama: str) -> Antrean:
    isi = st.read_json(folder, nama, default=None)
    for i in range(2):
        if isi is not None or not st.find(st.folder(folder), nama):
            break
        time.sleep(JEDA_S * (i + 1))                        # file ada tetapi tidak terbaca: coba lagi
        isi = st.read_json(folder, nama, default=None)
    q = Antrean(isi or {"docs": {}, "retry_after": None})
    q.setdefault("docs", {})
    q.dasar = _bersih(q)
    return q


def segarkan(st, folder: str, nama: str, q: dict) -> None:
    """Ambil perubahan proses lain ke q tanpa menulis. Perubahan kita yang belum disimpan tetap ada."""
    dasar = getattr(q, "dasar", None) or {"docs": {}}
    lain = _baca(st, folder, nama, dasar)
    _terapkan(q, gabung(dasar, _bersih(q), lain))
    if isinstance(q, Antrean):
        q.dasar = _bersih(lain)


def simpan(st, folder: str, nama: str, q: dict) -> None:
    """Baca terbaru -> gabung -> tulis -> tunggu -> pastikan perubahan kita masih ada; ulangi bila tertimpa."""
    dasar = getattr(q, "dasar", None) or {"docs": {}}
    kita = _bersih(q)                                       # perubahan kita selalu dihitung dari sini, juga saat mengulang
    for i in range(ULANG):
        lain = _baca(st, folder, nama, dasar)
        baru = gabung(dasar, kita, lain)
        if baru == lain:
            break                                           # sudah tersimpan utuh (atau memang tidak ada perubahan)
        if i:
            log.info("Antrean ditulis proses lain saat disimpan; digabung ulang (%d).", i)
        st.write_json(folder, nama, baru)
        time.sleep(CEK_S * random.uniform(1, 1.5))
    else:
        log.warning("Antrean masih berubah setelah %d kali simpan; disamakan lagi pada simpan berikutnya.", ULANG)
    _terapkan(q, baru)
