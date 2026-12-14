"""Uji offline scraper IDX (tanpa internet, tanpa Drive asli): python tests/test_idx_scraper.py"""
import io
import re
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(STORAGE="local", LOCAL_ROOT=str(TMP / "drive"), WORK_DIR=str(TMP / "work"), DISCORD_DRY_RUN="true",
                  FAST_TEST="1")
(TMP / "work").mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot1_collector import idx_watch as W                    # noqa: E402
from bot1_collector.idx_fetch import Blocked, safe_url, is_challenge   # noqa: E402
from bot1_collector.identify import identify                 # noqa: E402
from core import docs                                        # noqa: E402
from core.storage import get_storage                         # noqa: E402

PDF = b"%PDF-1.7\n" + b"0" * 4000


def xlsx(macro=False) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("xl/workbook.xml", "<x/>" + "0" * 3000)
        if macro:
            z.writestr("xl/vbaProject.bin", "x")
    return b.getvalue()


class FakeFx:
    """Pengganti Fetcher: respons IDX tiruan."""

    def __init__(self, block=False):
        self.block, self.api, self.used, self.failed, self.notes = block, None, set(), set(), []
        self.api_budget = lambda: False
        self.calls = []

    blocked = property(lambda self: self.block)

    def new_cycle(self):
        self.used.clear()
        self.notes.clear()

    def get(self, url, binary=False, allow_api=False):
        url = safe_url(url)
        self.calls.append(url)
        if self.block:
            self.failed |= {1, 2}
            raise Blocked("tiruan: diblokir")
        self.used.add(1)
        if "GetAnnouncement" in url and "kodeEmiten=&" in url:
            return json.dumps({"ResultCount": 3, "Replies": [
                {"pengumuman": {"Id2": 1, "Kode_Emiten": "BBCA ", "JudulPengumuman": "Materi Public Expose Tahunan",
                                "TglPengumuman": "2026-12-14T10:00:00"},
                 "attachments": [{"FullSavePath": "https://www.idx.co.id/StaticData/x/pubex.pdf",
                                  "OriginalFilename": "Materi Pubex BBCA.pdf"}]},
                {"pengumuman": {"Id2": 2, "Kode_Emiten": "BBCA", "JudulPengumuman": "Rencana Penyelenggaraan Public Expose"},
                 "attachments": [{"FullSavePath": "https://www.idx.co.id/StaticData/x/rencana.pdf"}]},
                {"pengumuman": {"Id2": 3, "Kode_Emiten": "ZZZZ", "JudulPengumuman": "Laporan Tahunan"},
                 "attachments": [{"FullSavePath": "https://www.idx.co.id/StaticData/x/zz.pdf"}]},
                {"pengumuman": {"Id2": 4, "Kode_Emiten": "TLKM", "JudulPengumuman": "Penyampaian Laporan Keuangan Interim"},
                 "attachments": [{"FullSavePath": "https://evil.example.com/a.pdf"}]},
            ]}).encode(), 1
        if "GetAnnouncement" in url and "kodeEmiten=BBCA" in url:      # isi mundur per emiten-tahun
            if "dateFrom=2023" not in url:
                return b'{"Replies": []}', 1
            return json.dumps({"Replies": [
                {"pengumuman": {"Id2": 9, "Kode_Emiten": "BBCA", "JudulPengumuman": "Materi Public Expose 2023",
                                "TglPengumuman": "2023-08-01T10:00:00"},
                 "attachments": [{"FullSavePath": "https://www.idx.co.id/StaticData/old/pubex23.pdf",
                                  "OriginalFilename": "Pubex 2023.pdf"}]}]}).encode(), 1
        if "GetFinancialReport" in url and "reportType=rda" in url:
            y = re.search(r"year=(\d{4})", url).group(1)
            if "kodeEmiten=BBCA" in url and y in ("2024", "2025"):
                return json.dumps({"Results": [{"KodeEmiten": "BBCA", "Attachments": [
                    {"File_Name": f"AR BBCA {y}.pdf", "File_Path": f"/Portals/0/StaticData/AR/AR_BBCA_{y}.pdf",
                     "File_Size": 9}]}]}).encode(), 1
            return b'{"Results": []}', 1
        if "GetFinancialReport" in url and "kodeEmiten=BBCA" in url and "year=2022" in url and "periode=tw3" in url:
            return json.dumps({"Results": [{"KodeEmiten": "BBCA", "Attachments": [
                {"File_Name": "FinancialStatement-2022-III-BBCA.xlsx",
                 "File_Path": "/Portals/0/StaticData/old/FinancialStatement-2022-III-BBCA.xlsx", "File_Size": 5}]}]}).encode(), 1
        if "GetFinancialReport" in url:
            if "kodeEmiten=BBCA" in url and "periode=tw3" in url and "year=2026" in url:
                return json.dumps({"Results": [{"KodeEmiten": "BBCA", "Attachments": [
                    {"File_Name": "FinancialStatement-2026-III-BBCA.xlsx",
                     "File_Path": "/Portals/0/StaticData/ListedCompanies/BBCA/FinancialStatement-2026-III-BBCA.xlsx",
                     "File_Size": 5000},
                    {"File_Name": "LK BBCA Sept 2026.pdf", "File_Path": "/Portals/0/StaticData/BBCA/LK BBCA Sept 2026.pdf",
                     "File_Size": 90000}]}]}).encode(), 1
            return b'{"Results": []}', 1
        if url.endswith(".xlsx"):
            return xlsx(), 1
        return PDF, 1


def test_checks():
    assert W.check_file(PDF, "pdf") is None
    assert W.check_file(b"<!DOCTYPE html>" + b"x" * 3000, "pdf")
    assert W.check_file(xlsx(), "xlsx") is None
    assert "makro" in W.check_file(xlsx(macro=True), "xlsx")
    assert W.check_file(b"%PDF", "pdf")                      # terlalu kecil
    assert W.safe_name("../../etc/passwd.pdf", "pdf") == "passwd.pdf"
    for bad in ("https://evil.com/x.pdf", "http://idx.co.id.evil.com/x", "https://user:pw@www.idx.co.id/x",
                "ftp://www.idx.co.id/x", "https://www.idx.co.id:8443/x"):
        try:
            safe_url(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert safe_url("/Portals/0/a b.pdf") == "https://www.idx.co.id/Portals/0/a%20b.pdf"
    assert is_challenge(403, "text/html", b"")
    assert is_challenge(200, "text/html", b"<title>Just a moment...</title>", expect_html=True)
    assert not is_challenge(200, "text/html", b"<html>ok</html>", expect_html=True)
    assert W.classify_title("Rencana Public Expose") is None
    assert W.classify_title("Laporan Tahunan 2025") == "annual_report"


def test_cycle():
    W.B["enabled"] = False                                    # isi mundur diuji terpisah
    st = get_storage()
    wl = {"BBCA": {}, "TLKM": {}}
    run = W.cycle(st, FakeFx(), wl)
    assert run["diunduh"] == 3, run
    names = sorted(p.name for p in (TMP / "drive" / "Inbox" / "BBCA").iterdir())
    assert names == ["BBCA Public Expose 20261214 - Materi Pubex BBCA.pdf", "BBCA_3Q26_LK BBCA Sept 2026.pdf",
                     "FinancialStatement-2026-III-BBCA.xlsx"], names
    assert docs.classify(names[0]) == "pubex"                # Bot 1: dokumen pendukung
    assert identify(names[1], wl)[1].label == "3Q26"         # Bot 1: laporan keuangan PDF
    assert identify(names[2], wl)[0] == "BBCA"
    state, hist = W.load(st)
    assert W.emiten_status(state)["BBCA"]["status"] == "lengkap"
    assert len(hist["files"]) == 3 and hist["runs"][-1]["cloudflare"] == "lolos"
    assert not any("evil" in u for u in state["items"])      # URL luar idx.co.id tidak pernah diambil
    out = sorted((TMP / "work" / "discord_outbox").glob("*.json"))
    assert out and "Scraper IDX" in json.loads(out[-1].read_text())["embeds"][0]["description"]
    assert (TMP / "drive" / "_Sistem" / "Progres Scraper IDX.xlsx").exists()
    fx = FakeFx()
    assert W.cycle(st, fx, wl)["diunduh"] == 0               # putaran kedua: tidak mengunduh ulang
    assert not any(u.endswith((".pdf", ".xlsx")) for u in fx.calls)


def test_blocked():
    st = get_storage()
    for _ in range(3):
        run = W.cycle(st, FakeFx(block=True), {"BBCA": {}})
    assert run["blocked_streak"] == 3 and run["cloudflare"] == "diblokir"
    state, _ = W.load(st)
    state["blocked_since"] = "2026-01-01T07:00:00+07:00"
    assert any("diblokir Cloudflare" in m for m in W.alerts(state))
    assert W.cycle(st, FakeFx(), {"BBCA": {}})["blocked_streak"] == 0


def test_backfill():
    st = get_storage()
    W.B.update(enabled=True, calls_per_cycle=500, downloads_per_cycle=500)
    tasks = W.backfill_tasks({"BBCA": {}}, W.load(st)[0], {})
    assert tasks[0][0] >= tasks[-1][0]                          # urut dari yang terbaru
    assert not any("|2026-tw2" in t[2] or "|2026-tw3" in t[2] for t in tasks)   # 2 periode terakhir: jalur biasa
    run = W.cycle(st, FakeFx(), {"BBCA": {}})
    assert run["isi_mundur_file"] == 4, run
    root = TMP / "drive"
    assert (root / "Emiten/BBCA/Financial Update - 3Q22/FinancialStatement-2022-III-BBCA.xlsx").exists()
    assert any(p.name.startswith("BBCA Annual Report FY2025") for p in (root / "Inbox/BBCA").iterdir())
    arsip = sorted(p.name for p in (root / "Emiten/BBCA/Dokumen Pendukung/Arsip").iterdir())
    assert len(arsip) == 2 and any("2024" in n for n in arsip) and any("Public Expose" in n for n in arsip), arsip
    state, _ = W.load(st)
    assert W.backfill_tasks({"BBCA": {}}, state, {}) == []      # semua tugas selesai
    assert not any("BBCA Annual" in m for m in W.alerts(state))  # dokumen lama tidak memicu peringatan 45 menit
    assert W.cycle(st, FakeFx(), {"BBCA": {}})["isi_mundur_file"] == 0


def test_schedule():
    from datetime import datetime
    d = datetime(2026, 12, 14, 7, 4, tzinfo=W.WIB)
    assert W.next_slot(d).minute == 13
    assert W.next_slot(datetime(2026, 12, 14, 7, 13, tzinfo=W.WIB)).minute == 23
    assert W.in_window(d) and not W.in_window(datetime(2026, 12, 14, 18, 0, tzinfo=W.WIB))
    assert W.minutes_to_window(datetime(2026, 12, 14, 6, 30, tzinfo=W.WIB)) == 30


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("OK", name)
