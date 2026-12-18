"""Aturan waktu rilis: jam kirim Discord dan tenggat menunggu narasi Claude (semua dalam WIB)."""
import os
from datetime import datetime, time, timedelta, timezone

from core import config as cfg

WIB = timezone(timedelta(hours=7))


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def now_wib() -> datetime:
    return datetime.now(WIB)


def in_send_window(now: datetime | None = None) -> bool:
    """True bila sekarang di jam kirim (default 07.00-17.30 WIB) atau dipaksa (FORCE_SEND=1).
    send_window.hold_until (YYYY-MM-DD) menahan SEMUA kiriman rilis ke Discord sampai tanggal itu, juga pada run
    manual dengan 'force'; pemrosesan bot tetap berjalan dan antrean menunggu di _Sistem/outbox."""
    sw = cfg.SETTINGS.get("send_window", {}) or {}
    hold = str(sw.get("hold_until") or "").strip()
    if hold and (now or now_wib()).astimezone(WIB).date().isoformat() < hold:
        return False
    if os.environ.get("FORCE_SEND") == "1":
        return True
    n = (now or now_wib()).astimezone(WIB).time()
    return _t(sw.get("start", "07:00")) <= n <= _t(sw.get("end", "17:30"))


def claude_deadline(now: datetime | None = None) -> datetime:
    """Tenggat menunggu Claude: now + wait_hours, tetapi tidak melewati deadline_latest hari itu.
    Bila laporan masuk terlalu sore (sisa < 30 menit sebelum deadline_latest) atau di luar jam kerja,
    tenggat dipindah ke esok pagi (next_day_deadline) agar tidak terkirim tengah malam."""
    cm = cfg.SETTINGS.get("claude_manual", {}) or {}
    now = (now or now_wib()).astimezone(WIB)
    wait = timedelta(hours=float(cm.get("wait_hours", 2)))
    latest = datetime.combine(now.date(), _t(cm.get("deadline_latest", "16:45")), WIB)
    start = datetime.combine(now.date(), _t((cfg.SETTINGS.get("send_window") or {}).get("start", "07:00")), WIB)
    nxt = _t(cm.get("next_day_deadline", "09:00"))
    if now < start:                                   # dini hari: tenggat pagi ini
        return max(datetime.combine(now.date(), nxt, WIB), now + timedelta(minutes=30))
    if now + wait <= latest:
        return now + wait
    if latest - now >= timedelta(minutes=30):
        return latest
    return datetime.combine(now.date() + timedelta(days=1), nxt, WIB)


def fmt(dt: datetime) -> str:
    return dt.astimezone(WIB).strftime("%d/%m %H:%M WIB")
