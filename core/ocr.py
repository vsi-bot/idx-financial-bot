"""OCR untuk PDF hasil scan (tanpa lapisan teks), agar kutipannya bisa dicocokkan.

Angka di OCR bisa salah baca, sedangkan fakta tidak boleh salah. Karena itu tiap halaman dibaca dua kali (resolusi
berbeda); angka yang tidak muncul di kedua bacaan ditandai ragu, dan fakta yang kutipannya memuat angka itu tidak lolos.
Tanda % juga sering terbaca sebagai angka ("7,8%" -> "7,84"), jadi angka tanpa % atau satuan sesudahnya ikut ditolak.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("ocr")
BAHASA = "ind+eng"
DPI = (300, 200)
MAKS_HALAMAN = 300


def siap() -> bool:
    """Tesseract + bahasa Indonesia tersedia; di GitHub Actions dipasang saat pertama kali dibutuhkan."""
    def ada():
        if not shutil.which("tesseract"):
            return False
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True)
        return {"ind", "eng"} <= set((r.stdout + r.stderr).split())
    if ada():
        return True
    if os.getenv("GITHUB_ACTIONS") == "true":
        for cmd in (["sudo", "apt-get", "update", "-qq"],
                    ["sudo", "apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-ind"]):
            subprocess.run(cmd, capture_output=True, timeout=300)
        return ada()
    return False


def angka(teks: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*", teks or ""))


SAMBUNG = set("di dari ke pada menjadi dan atau yang untuk dengan serta dibanding dibandingkan terhadap sebesar "
              "sehingga karena seiring dalam oleh per sampai hingga of to from in and or by the for on as at with versus "
              "vs compared while which".split())


def tanpa_satuan(teks: str) -> set[str]:
    """Angka (selain tahun) yang tidak diikuti %, satuan, atau kata benda: bisa jadi tanda % yang salah baca."""
    out = set()
    for m in re.finditer(r"\d+(?:[.,]\d+)*", teks or ""):
        a, sisa = m.group(0), (teks[m.end():m.end() + 25]).lstrip()
        if re.fullmatch(r"(19|20)\d\d", a) or sisa[:1] == "%":
            continue
        kata = re.match(r"[A-Za-zÀ-ÿ]+", sisa)
        if not kata or kata.group(0).lower() in SAMBUNG:
            out.add(a)
    return out


def _baca(png: Path) -> str:
    r = subprocess.run(["tesseract", str(png), "stdout", "-l", BAHASA, "--psm", "3"], capture_output=True, text=True,
                       timeout=180, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    return r.stdout or ""


def halaman(pdf_path, teks_asli: list[str]) -> tuple[list[str], list[list[str]]]:
    """(teks per halaman, angka ragu per halaman). Halaman yang sudah punya teks dipakai apa adanya."""
    import pypdfium2 as pdfium
    if not siap():
        raise RuntimeError("tesseract (bahasa ind) tidak tersedia")
    kosong = [i for i, t in enumerate(teks_asli) if not (t or "").strip()]
    if len(kosong) > MAKS_HALAMAN:
        raise RuntimeError(f"terlalu banyak halaman scan ({len(kosong)})")
    out, ragu = list(teks_asli), [[] for _ in teks_asli]
    kerja = Path(pdf_path).with_suffix("")
    pdf = pdfium.PdfDocument(str(pdf_path))
    n = max(2, os.cpu_count() or 2)
    try:
        with ThreadPoolExecutor(max_workers=n) as ex:
            for a in range(0, len(kosong), n):                 # gambar dibuat berurutan (pdfium tidak aman antar-utas)
                kel = kosong[a:a + n]
                berkas = []
                for i in kel:
                    for d in DPI:
                        p = Path(f"{kerja}_{i}_{d}.png")
                        pdf[i].render(scale=d / 72, grayscale=True).to_pil().save(p)
                        berkas.append(p)
                teks = list(ex.map(_baca, berkas))
                for p in berkas:
                    p.unlink(missing_ok=True)
                for k, i in enumerate(kel):
                    t1, t2 = teks[2 * k], teks[2 * k + 1]
                    out[i], ragu[i] = t1, sorted(angka(t1) - angka(t2))
    finally:
        pdf.close()
    return out, ragu
