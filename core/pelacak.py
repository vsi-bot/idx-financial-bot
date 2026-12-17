"""Spreadsheet `_Sistem/Pelacak Masalah`: setiap masalah yang ditemukan bot atau Claude Duet, beserta progresnya.

Status disimpan per emiten di `_Sistem/_Pelacak/KODE.json` (proses emiten berjalan paralel, jadi tiap proses hanya
menulis berkasnya sendiri; masukan Claude Duet di `_duet.json`). Kolom Status dan Catatan boleh diubah pengguna di Google Sheet;
perubahan itu dibaca balik (butuh aksi read_sheet di jembatan) sebelum sheet ditulis ulang. Bila sheet sudah ada
tetapi tidak bisa dibaca, sheet TIDAK ditimpa supaya catatan pengguna tidak hilang.
Masalah dari pemeriksaan bot otomatis ditandai Selesai bila tidak muncul lagi saat emiten-periode itu diproses ulang.
"""
import hashlib
import logging
from datetime import datetime, timezone, timedelta

from core import config as cfg

log = logging.getLogger(__name__)
NAME = "Pelacak Masalah"
DIRP = "_Pelacak"
COLS = ["ID", "Tanggal", "Emiten", "Periode", "Masalah", "Lokasi", "Sumber", "Jenis", "Usulan Solusi",
        "Tindakan Otomatis", "Status", "Catatan", "Selesai"]
WIB = timezone(timedelta(hours=7))


def _now():
    return datetime.now(WIB).strftime("%Y-%m-%d %H:%M")


def _id(kode, periode, lokasi, masalah):
    return hashlib.sha1(f"{kode}|{periode}|{lokasi}|{masalah}".encode()).hexdigest()[:10]


def _path():
    return f"{cfg.FOLDERS['system']}/{DIRP}"


def load(st, shard: str = "_duet") -> dict:
    d = st.read_json(_path(), f"{shard}.json", default=None) or {"items": {}}
    d["_shard"] = shard
    return d


def save(st, data):
    st.write_json(_path(), f"{data.get('_shard', '_duet')}.json", {"items": data["items"]})


def load_all(st) -> list[dict]:
    f = st.folder(_path(), create=False)
    if not f:
        return []
    return [load(st, x["name"][:-5]) for x in st.list(f) if x["name"].endswith(".json")]


def add(data, kode, periode, masalah, lokasi, sumber, jenis, usulan="", tindakan="") -> str:
    """Tambah/aktifkan kembali satu masalah. Mengembalikan ID."""
    iid = _id(kode, periode, lokasi, masalah)
    it = data["items"].get(iid)
    if it is None:
        data["items"][iid] = {"Tanggal": _now(), "Emiten": kode, "Periode": periode, "Masalah": masalah,
                              "Lokasi": lokasi, "Sumber": sumber, "Jenis": jenis, "Usulan Solusi": usulan,
                              "Tindakan Otomatis": tindakan, "Status": "Baru", "Catatan": "", "Selesai": ""}
    elif it["Status"] == "Selesai" and it.get("auto_done"):
        it.update(Status="Baru", Selesai="", Tanggal=_now())   # muncul lagi
        it.pop("auto_done", None)
    return iid


def sync_checks(st, kode, periode, checks: list, extra: list | None = None):
    """Hasil validasi bot untuk satu emiten-periode -> pelacak. Masalah lama yang tidak muncul lagi = Selesai."""
    data = load(st, kode)
    seen = set()
    for ch in checks or []:
        if ch.get("status") not in ("WARN", "FAIL"):
            continue
        jenis = "Angka janggal" if ch.get("core") or ch.get("status") == "FAIL" else "Pemeriksaan pendukung"
        seen.add(add(data, kode, periode, f"[{ch['status']}] {ch.get('name')}: {ch.get('detail', '')}"[:300],
                     "Validasi laporan keuangan", "Bot", jenis,
                     "Cek angka di laporan/Excel IDX; bila templat salah petakan, laporkan untuk perbaikan kode",
                     "Rilis ditahan" if ch.get("status") == "FAIL" else "Ditandai di log"))
    for e in extra or []:
        seen.add(add(data, kode, periode, e["masalah"], e.get("lokasi", ""), "Bot", e.get("jenis", "Angka janggal"),
                     e.get("usulan", ""), e.get("tindakan", "")))
    for iid, it in data["items"].items():
        if (it["Emiten"], it["Periode"]) == (kode, periode) and it["Sumber"] == "Bot" and iid not in seen \
                and it["Status"] != "Selesai":
            it.update(Status="Selesai", Selesai=_now(), auto_done=True)
    save(st, data)
    return data


def publish(st) -> bool:
    """Tulis Google Sheet. Gabungkan dulu Status/Catatan yang diubah pengguna di sheet."""
    shards = load_all(st)
    data = {"items": {}}
    owner = {}
    for sh in shards:
        for iid, it in sh["items"].items():
            data["items"][iid] = it
            owner[iid] = sh
    sysf = st.folder(cfg.FOLDERS["system"])
    try:
        tabs = st.read_sheet(sysf, NAME)
    except Exception as e:
        tabs = "ERR"
        log.info("Pelacak Masalah tidak terbaca (%s)", e)
    if tabs == "ERR":
        if st.find(sysf, NAME):
            log.info("Pelacak Masalah sudah ada tetapi tidak terbaca: tidak ditimpa (catatan pengguna aman).")
            return False
    elif tabs:
        rows = next((v for k, v in tabs.items() if not k.startswith("_")), [])
        if rows:
            head = [str(h).strip() for h in rows[0]]
            for r in rows[1:]:
                rec = dict(zip(head, r))
                it = data["items"].get(rec.get("ID", ""))
                if not it:
                    continue
                if rec.get("Catatan", "") != it.get("Catatan", ""):
                    it["Catatan"] = rec.get("Catatan", "")
                st_user = (rec.get("Status") or "").strip()
                if st_user in ("Baru", "Diproses", "Selesai") and st_user != it["Status"]:
                    it["Status"] = st_user
                    it.pop("auto_done", None)
                    if st_user == "Selesai" and not it.get("Selesai"):
                        it["Selesai"] = _now()
                owner[rec["ID"]]["_dirty"] = True
        for sh in shards:
            if sh.pop("_dirty", False):
                save(st, sh)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "Masalah"
    ws.append(COLS)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="C00000")
    order = {"Baru": 0, "Diproses": 1, "Selesai": 2}
    for iid, it in sorted(data["items"].items(), key=lambda kv: (order.get(kv[1]["Status"], 3), kv[1]["Tanggal"]),
                          reverse=False):
        ws.append([iid] + [it.get(k, "") for k in COLS[1:]])
    dv = DataValidation(type="list", formula1='"Baru,Diproses,Selesai"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add(f"K2:K{max(2, ws.max_row + 200)}")
    for col, w in zip("ABCDEFGHIJKLM", (11, 16, 8, 8, 60, 24, 10, 18, 40, 22, 10, 30, 16)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:M{ws.max_row}"
    path = cfg.WORK_DIR / f"{NAME}.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    st.publish_sheet(path, sysf, NAME, public=False)
    return True
