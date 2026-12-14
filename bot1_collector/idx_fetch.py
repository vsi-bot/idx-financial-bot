"""Pengambil data idx.co.id bertingkat, dengan pagar keamanan.

Tahap 1  curl_cffi   : request biasa yang meniru sidik jari TLS/HTTP2 Chrome (cepat, gratis).
Tahap 2  Camoufox    : browser Firefox stealth; dipakai bila Tahap 1 diminta verifikasi Cloudflare.
Tahap 3  layanan API : ScraperAPI / ScrapingBee / ZenRows (opsional, hanya untuk file yang tertunda).

Keamanan:
- Hanya URL https://www.idx.co.id / https://idx.co.id yang boleh diambil (selain itu ditolak).
- Verifikasi sertifikat TLS selalu aktif; tidak ada proxy gratisan.
- Ke layanan Tahap 3 hanya dikirim URL publik IDX (tanpa cookie, token, atau data lain).
- API key tidak pernah ditulis ke log (disensor dari pesan galat).
"""
import base64
import logging
import os
import random
import re
import time
from urllib.parse import quote, urlsplit

from core import config as cfg

log = logging.getLogger(__name__)
C = cfg.SETTINGS.get("idx_scraper", {})
BASE = "https://www.idx.co.id"
ALLOWED_HOSTS = {"www.idx.co.id", "idx.co.id"}
WARMUP = "/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/"
TIER_NAME = {1: "Tahap 1 (curl_cffi)", 2: "Tahap 2 (Camoufox)", 3: "Tahap 3 (layanan scraping)"}

_JS_FETCH = """async (url) => {
  const r = await fetch(url, {credentials: 'include'});
  const ctype = r.headers.get('content-type') || '';
  const mit = r.headers.get('cf-mitigated') || '';
  const buf = new Uint8Array(await r.arrayBuffer());
  let bin = ''; const chunk = 0x8000;
  for (let i = 0; i < buf.length; i += chunk) bin += String.fromCharCode.apply(null, buf.subarray(i, i + chunk));
  return {status: r.status, ctype, mit, data: btoa(bin)};
}"""


class Blocked(Exception):
    """IDX/Cloudflare menolak atau meminta verifikasi."""


def safe_url(url_or_path: str) -> str:
    """Ubah path IDX menjadi URL lengkap dan pastikan tujuannya hanya idx.co.id lewat HTTPS."""
    u = (url_or_path or "").strip().replace("\\", "/")
    if not u:
        raise ValueError("URL kosong")
    if "://" in u and not u.lower().startswith(("http://", "https://")):
        raise ValueError("skema URL tidak diizinkan")
    if not u.lower().startswith("http"):
        u = BASE + quote(u if u.startswith("/") else "/" + u, safe="/:%?=&.-_~")
    elif " " in u:
        u = quote(u, safe="/:%?=&.-_~")
    p = urlsplit(u)
    if p.scheme == "http" and p.hostname in ALLOWED_HOSTS:
        u = "https" + u[4:]
        p = urlsplit(u)
    if p.scheme != "https" or p.hostname not in ALLOWED_HOSTS or p.username or p.password or (p.port not in (None, 443)):
        raise ValueError(f"URL di luar idx.co.id ditolak: {p.scheme}://{p.hostname}")
    return u


def is_challenge(status: int, ctype: str, head: bytes, mitigated: str = "", expect_html: bool = False) -> bool:
    if (mitigated or "").lower() == "challenge":
        return True
    low = (head or b"")[:4000].lower()
    if b"<title>just a moment" in low or b"attention required" in low or b"cf-chl-" in low:
        return True
    if status in (403, 429, 503):
        return True
    return (not expect_html) and "text/html" in (ctype or "").lower()


def pause():
    time.sleep(random.uniform(C.get("delay_min", 2), C.get("delay_max", 4)))


def redact(text: str) -> str:
    return re.sub(r"(api_?key|apikey|key)=[^&\s]+", r"\1=***", str(text), flags=re.I)


# ------------------------------------------------------------------ Tahap 1
class Direct:
    tier = 1

    def __init__(self):
        from curl_cffi import requests as cr
        self.s = cr.Session(impersonate="chrome", timeout=60)
        self.s.headers.update({"Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7"})
        self.warm = False

    def _warmup(self):
        """Buka halaman IDX dulu (seperti pengunjung). Bila halaman ini diblokir, API tetap dicoba langsung:
        Cloudflare kadang hanya menantang halaman HTML, bukan endpoint data."""
        self.warm = True
        try:
            r = self.s.get(BASE + WARMUP)
            if is_challenge(r.status_code, r.headers.get("content-type", ""), r.content[:4000],
                            r.headers.get("cf-mitigated", ""), expect_html=True):
                log.info("Halaman IDX meminta verifikasi (HTTP %s); API dicoba langsung.", r.status_code)
        except Exception as e:
            log.info("Halaman IDX tidak terbuka (%s); API dicoba langsung.", type(e).__name__)
        pause()

    def get(self, url: str, binary: bool) -> tuple[bytes, str]:
        if not self.warm:
            self._warmup()
        r = self.s.get(url, headers={"Referer": BASE + WARMUP,
                                     "Accept": "*/*" if binary else "application/json, text/plain, */*"})
        ctype = r.headers.get("content-type", "")
        if is_challenge(r.status_code, ctype, r.content[:4000], r.headers.get("cf-mitigated", "")):
            self.warm = False
            raise Blocked(f"ditolak (HTTP {r.status_code})")
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return r.content, ctype

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


# ------------------------------------------------------------------ Tahap 2
class Browser:
    tier = 2

    def __init__(self):
        from camoufox.sync_api import Camoufox
        mode = C.get("browser_headless", "virtual")
        base = dict(headless=("virtual" if mode == "virtual" else True), humanize=True, block_webrtc=True)
        last = None
        # os harus SATU nilai: daftar (["windows","macos"]) membuat generator sidik jari gagal ("yielded no possible values")
        for extra in (dict(os="windows", locale="id-ID"), dict(locale="id-ID"), {}):
            try:
                self._cm = Camoufox(**base, **extra)
                self.browser = self._cm.__enter__()
                break
            except Exception as e:
                last = e
                log.warning("Camoufox gagal dibuka dengan %s: %s", extra, str(e)[:150])
        else:
            raise RuntimeError(f"Camoufox tidak bisa dibuka: {str(last)[:150]}")
        self.page = self.browser.new_page()
        self.page.goto(BASE + WARMUP, wait_until="domcontentloaded", timeout=90_000)
        for _ in range(45):                       # tantangan JS non-interaktif biasanya selesai sendiri
            if not self._challenge():
                break
            time.sleep(1)
        if self._challenge():
            self.close()
            raise Blocked("browser stealth juga diminta verifikasi")
        time.sleep(random.uniform(2, 4))

    def _challenge(self) -> bool:
        try:
            t = (self.page.title() or "").lower()
        except Exception:
            return False
        return any(x in t for x in ("just a moment", "attention required", "tunggu sebentar"))

    def get(self, url: str, binary: bool) -> tuple[bytes, str]:
        r = self.page.evaluate(_JS_FETCH, url)
        data = base64.b64decode(r["data"] or "")
        if is_challenge(r["status"], r["ctype"], data[:4000], r.get("mit", "")):
            raise Blocked(f"ditolak di browser (HTTP {r['status']})")
        if r["status"] != 200:
            raise RuntimeError(f"HTTP {r['status']}")
        return data, r["ctype"]

    def close(self):
        try:
            self._cm.__exit__(None, None, None)
        except Exception:
            pass


# ------------------------------------------------------------------ Tahap 3
PROVIDERS = {
    "scraperapi": ("https://api.scraperapi.com/", lambda k, u: {"api_key": k, "url": u, "country_code": "id"}),
    "scrapingbee": ("https://app.scrapingbee.com/api/v1/", lambda k, u: {"api_key": k, "url": u, "render_js": "false",
                                                                          "country_code": "id", "premium_proxy": "true"}),
    "zenrows": ("https://api.zenrows.com/v1/", lambda k, u: {"apikey": k, "url": u, "premium_proxy": "true",
                                                              "proxy_country": "id"}),
}


class Api:
    tier = 3

    def __init__(self, key: str, provider: str):
        import requests
        if provider not in PROVIDERS:
            raise ValueError(f"tahap3_provider tidak dikenal: {provider}")
        self.http = requests.Session()
        self.key, self.provider = key, provider

    def get(self, url: str, binary: bool) -> tuple[bytes, str]:
        endpoint, params = PROVIDERS[self.provider]
        try:
            r = self.http.get(endpoint, params=params(self.key, url), timeout=120)   # TLS diverifikasi (bawaan)
        except Exception as e:
            raise RuntimeError(redact(f"layanan scraping tidak merespons: {type(e).__name__}"))
        ctype = r.headers.get("content-type", "")
        if r.status_code in (401, 403) and b"idx" not in r.content[:2000].lower():
            raise RuntimeError(f"layanan scraping menolak API key (HTTP {r.status_code})")
        if r.status_code == 429:
            raise RuntimeError("kuota layanan scraping habis (HTTP 429)")
        if is_challenge(r.status_code, ctype, r.content[:4000]):
            raise Blocked(f"layanan scraping juga diblokir (HTTP {r.status_code})")
        if r.status_code != 200:
            raise RuntimeError(f"layanan scraping HTTP {r.status_code}")
        return r.content, ctype

    def close(self):
        self.http.close()


# ------------------------------------------------------------------ pengatur tahap
class Fetcher:
    """Mencoba Tahap 1, lalu 2, lalu (bila diizinkan) 3. Tahap yang gagal tidak diulang dalam satu putaran."""

    def __init__(self, api_budget):
        self.api_budget = api_budget              # fungsi: kembalikan True & catat pemakaian bila kuota masih ada
        self.direct = None
        self.browser = None
        self.api = None
        self.failed: set[int] = set()
        self.used: set[int] = set()
        self.notes: list[str] = []
        key = os.getenv("SCRAPER_API_KEY", "").strip()
        if key:
            try:
                self.api = Api(key, C.get("tahap3_provider", "scraperapi"))
            except Exception as e:
                self.notes.append(redact(str(e)))

    def new_cycle(self):
        """Putaran baru: Tahap 1 dicoba lagi; browser ditutup agar memori bersih."""
        self.failed.clear()
        self.used.clear()
        self.notes.clear()
        if self.browser:
            self.browser.close()
            self.browser = None

    @property
    def blocked(self) -> bool:
        return {1, 2} <= self.failed

    def _tier(self, n):
        if n == 1:
            if self.direct is None:
                self.direct = Direct()
            return self.direct
        if n == 2:
            if self.browser is None:
                self.browser = Browser()
            return self.browser
        return self.api

    def get(self, url: str, binary: bool = False, allow_api: bool = False) -> tuple[bytes, int]:
        url = safe_url(url)
        last = None
        for n in (1, 2, 3):
            if n in self.failed:
                continue
            if n == 3 and not (allow_api and self.api):
                break
            if n == 3 and not self.api_budget():
                self.notes.append("kuota harian Tahap 3 habis")
                break
            try:
                data, _ = self._tier(n).get(url, binary)
                self.used.add(n)
                pause()
                return data, n
            except Blocked as e:
                self.failed.add(n)
                self.notes.append(f"{TIER_NAME[n]}: {redact(e)}")
                last = e
                log.warning("%s diblokir: %s", TIER_NAME[n], redact(e))
            except ImportError as e:
                self.failed.add(n)
                self.notes.append(f"{TIER_NAME[n]} tidak terpasang ({e.name})")
                last = Blocked(str(e))
            except Exception as e:
                if n == 2 and self.browser is None:     # browser gagal dibuka
                    self.failed.add(n)
                    self.notes.append(f"{TIER_NAME[n]} gagal dibuka: {redact(e)[:120]}")
                    last = Blocked(str(e))
                    continue
                raise RuntimeError(redact(e)) from None
        raise last if isinstance(last, Blocked) else Blocked("semua tahap gagal atau tidak tersedia")

    def close(self):
        for t in (self.direct, self.browser, self.api):
            if t:
                t.close()
