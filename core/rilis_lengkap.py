"""Rilis awal untuk emiten yang datanya sudah lengkap, walau kolom `narasi_mulai` (mis. FY26) belum tercapai.

Emiten dianggap lengkap bila:
  1. periode `data.narrate_from` (mis. 3Q26) sudah ada di data bot dan belum pernah dirilis,
  2. validasi tabelnya tidak FAIL dan Rilis di Pengaturan Bot bukan Tahan/Tidak,
  3. ekstrak dokumen pendukung (JSON Gemini, `_indeks.json`) sudah berisi minimal `min_fakta` fakta untuk tahun itu.

Dari yang lengkap, dipilih maksimal `max_emiten` dengan kapitalisasi pasar terbesar. Daftar disimpan di
`_Sistem/rilis_lengkap.json` dan tidak berubah setelah dipilih (tidak bertambah melebihi batas). Emiten terpilih
lalu ikut jalur rilis biasa: prompt ke `_Sistem/untuk_claude` (narasi + gambar untuk Discord) dan paket ke
`_Sistem/_ClaudeDuet/antrean` (laporan lengkap).
"""
import logging
from datetime import datetime, timedelta, timezone

from core import config as cfg

log = logging.getLogger(__name__)
NAME = "rilis_lengkap.json"
WIB = timezone(timedelta(hours=7))


def _conf() -> dict:
    return cfg.SETTINGS.get("rilis_lengkap", {}) or {}


def load(st) -> dict:
    try:
        return st.read_json(cfg.FOLDERS["system"], NAME, default=None) or {"dipilih": [], "dicek": None, "catatan": {}}
    except Exception:
        return {"dipilih": [], "dicek": None, "catatan": {}}


_CACHE = None


def selected(st=None) -> set[str]:
    """Emiten yang sudah dipilih untuk rilis awal (dibaca sekali per proses)."""
    global _CACHE
    if _CACHE is None:
        if not _conf().get("enabled", False):
            _CACHE = set()
        else:
            from core.storage import get_storage
            _CACHE = set(load(st or get_storage()).get("dipilih", []))
    return _CACHE


def _facts_count(st, tk, P) -> int:
    from core import docs
    base = st.folder(f"{cfg.FOLDERS['emiten']}/{tk}", create=False)
    if not base or not st.find(base, docs.SUPPORT_DIR):
        return 0
    return len(docs.load_facts(st, tk, P))


def refresh(st) -> list[str]:
    """Pilih emiten lengkap (maks. sekali per `interval_menit`). Mengembalikan daftar terpilih yang belum dirilis."""
    c = _conf()
    if not c.get("enabled", False):
        return []
    from bot2_extractor import metrics, store
    from core.periods import Period
    from core.sysfiles import release_mode, watchlist
    state = load(st)
    chosen = list(state.get("dipilih", []))
    P = Period.parse_label(cfg.DATA["narrate_from"])
    now = datetime.now(WIB)
    last = state.get("dicek")
    due = not last or now - datetime.fromisoformat(last) >= timedelta(minutes=int(c.get("interval_menit", 60)))
    max_n = int(c.get("max_emiten", 10))
    if due and len(chosen) < max_n:
        caps = {}
        try:
            from core import market
            for code, days in (market.load_cache(st).get("px") or {}).items():
                if days:
                    v = days[max(days)]
                    if isinstance(v, (list, tuple)) and len(v) > 1 and v[0] and v[1]:
                        caps[code] = v[0] * v[1]
        except Exception as e:
            log.info("Kapitalisasi pasar tidak terbaca: %s", e)
        wl = watchlist()
        cand = []
        for tk, w in wl.items():
            own = str(w.get("narasi_mulai") or "").strip()
            if tk in chosen or not own:
                continue
            try:
                if Period.parse_label(own) <= P:
                    continue                        # emiten lama: sudah ikut jalur biasa
            except ValueError:
                continue
            cand.append(tk)
        cand.sort(key=lambda t: caps.get(t, 0), reverse=True)
        notes = state.setdefault("catatan", {})
        for tk in cand:
            if len(chosen) >= max_n:
                break
            try:
                if release_mode(tk) != "Ya":
                    notes[tk] = "Rilis di Pengaturan Bot bukan Ya"
                    continue
                data = store.load(tk)
                if P.key not in (data.get("periods") or {}):
                    notes[tk] = f"data {P.label} belum ada"
                    continue
                if P.key in (data.get("narrated") or []):
                    continue
                t = metrics.build(data, P)
                if t.get("status") == "FAIL":
                    notes[tk] = "validasi tabel FAIL"
                    continue
                n = _facts_count(st, tk, P)
                if n < int(c.get("min_fakta", 3)):
                    notes[tk] = f"fakta dokumen pendukung {n} (< {c.get('min_fakta', 3)})"
                    continue
                chosen.append(tk)
                notes[tk] = f"dipilih {now:%Y-%m-%d %H:%M}: {P.label} {t.get('status')}, {n} fakta"
                log.info("Rilis lengkap: %s dipilih (%s, %d fakta)", tk, t.get("status"), n)
            except Exception as e:
                notes[tk] = f"tidak terbaca: {type(e).__name__}"
        state.update(dipilih=chosen, dicek=now.isoformat(timespec="seconds"), periode=P.label)
        st.write_json(cfg.FOLDERS["system"], NAME, state)
    global _CACHE
    _CACHE = set(chosen)
    pending = []
    ob = st.folder(f"{cfg.FOLDERS['system']}/outbox")
    queued = {f["name"] for f in st.list(ob)} if ob else set()
    for tk in chosen:
        if f"{tk}_{P.label}.json" in queued:
            continue                                  # sudah di antrean kirim (menunggu narasi Claude / jam kirim)
        try:
            from bot2_extractor import store as _s
            if P.key not in (_s.load(tk).get("narrated") or []):
                pending.append(tk)
        except Exception:
            pending.append(tk)
    return pending
