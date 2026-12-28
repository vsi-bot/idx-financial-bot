"""Perintah slash Discord: /pdf, /word, /excel, /pptx  kode:AADI  [periode:3Q26]  [bahasa:id|en, hanya format lama].

Alur: Discord -> Cloudflare Worker (verifikasi, balas "sedang diproses") -> GitHub workflow `perintah.yml`
-> modul ini membuat file -> dikirim sebagai balasan lewat token interaksi (berlaku 15 menit, tanpa token bot).

Isi file:
- PDF / Word: laporan lengkap format Equity Research VSI (bot3_narrator/report_full.py), versi Indonesia atau
  Inggris sesuai pilihan `bahasa`. Narasi versi analis (Claude Duet) bila sudah lolos pemeriksaan, selain itu versi bot.
  Format lama (tabel ringkas + highlight) tetap tersedia lewat settings `commands.full_report: false`.
- Excel: spreadsheet per rilis dengan rumus hidup (bot2_extractor/release_book.py).
"""
import json
import logging
import os
import re
from pathlib import Path

from core import config as cfg

log = logging.getLogger(__name__)
API = "https://discord.com/api/v10"
CUM = {"3M": "1Q", "6M": "2Q", "9M": "3Q", "12M": "FY"}


def parse_period(text: str | None):
    from core.periods import Period
    if not text:
        return None
    t = text.strip().upper().replace(" ", "")
    m = re.fullmatch(r"(3M|6M|9M|12M)(\d{2})", t)
    if m:
        t = CUM[m.group(1)] + m.group(2)
    if not re.fullmatch(r"(1Q|2Q|3Q|FY)\d{2}", t):
        raise ValueError(f"periode '{text}' tidak dikenal (contoh: 3Q26, 9M26, FY25)")
    return Period.parse_label(t)


def _label(pk):
    from core.periods import Period
    return Period.parse_key(pk).label


def _load(st, kode: str, periode: str | None):
    from bot2_extractor import metrics, store
    from core import market
    from core.periods import Period
    data = store.load(kode)
    if not data.get("periods"):
        raise ValueError(f"data {kode} belum ada di bot")
    keys = sorted(data["periods"])
    P = parse_period(periode) if periode else Period.parse_key(keys[-1])
    if P.key not in data["periods"]:
        raise ValueError(f"periode {P.label} untuk {kode} belum ada. Tersedia: {', '.join(_label(k) for k in keys)}")
    try:
        market.attach(data, market.load_cache(st))
    except Exception:
        pass
    return data, P, metrics.build(data, P)


def _sent_version(st, kode, P):
    from bot1_collector.collector import period_path
    try:
        pf = st.folder(period_path(kode, P), create=False)
        f = st.find(pf, f"{kode}_{P.label}_terkirim.json") if pf else None
        if f:
            local = cfg.WORK_DIR / f"cmd_{kode}_{P.label}.json"
            st.download(f["id"], local)
            return json.loads(local.read_text(encoding="utf-8"))
    except Exception as e:
        log.info("Versi terkirim tidak terbaca: %s", e)
    return None


def _content(st, data, P, table):
    """(judul, paragraf, link spreadsheet, gambar)."""
    from bot3_narrator import narrative, table_image
    kode = data["ticker"]
    sent = _sent_version(st, kode, P)
    if sent:
        title, paras, url = sent["title"], sent["paragraphs"], sent.get("sheet_url")
    else:
        try:
            from core import docs
            data["docs"] = {"facts": docs.load_facts(st, kode, P)}
        except Exception:
            data["docs"] = {"facts": []}
        title, paras, _ = narrative.build(table, data)
        url = None
    img = cfg.WORK_DIR / f"cmd_{kode}_{P.label}.png"
    table_image.render(table, data.get("name", kode), kode, data["currency"], img)
    return title, paras, url, img


def _inline(text: str):
    """'**tebal**' -> potongan [(teks, tebal)]."""
    out = []
    for i, part in enumerate(re.split(r"\*\*", text)):
        if part:
            out.append((part, i % 2 == 1))
    return out


def make_pdf(path: Path, title, paras, url, img, company) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape
    red = colors.HexColor("#" + cfg.SETTINGS.get("theme", {}).get("header", "C00000"))
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=10, leading=14, alignment=TA_LEFT)
    st_t = ParagraphStyle("t", parent=base, fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=red)
    st_s = ParagraphStyle("s", parent=base, fontSize=8, leading=11, textColor=colors.HexColor("#595959"))
    st_bul = ParagraphStyle("u", parent=base, leftIndent=10, bulletIndent=0, spaceAfter=4)

    sup_map = {c: str(i) for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")}

    def rich(t):                                  # angka pangkat -> <super> (font standar PDF tidak punya ⁴-⁹)
        h = "".join(f"<b>{escape(x)}</b>" if b else escape(x) for x, b in _inline(t))
        return re.sub("[⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "<super>" + "".join(sup_map[c] for c in m.group(0)) + "</super>", h)

    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=title, author="Victoria Sekuritas Indonesia")
    W = A4[0] - 32 * mm
    story = [Paragraph(escape(company), st_s), Paragraph(escape(title), st_t), Spacer(1, 4)]
    from PIL import Image as PI
    w, h = PI.open(img).size
    story += [Image(str(img), width=W, height=W * h / w), Spacer(1, 6)]
    for p in paras:
        for ln in p.split("\n"):
            ln = ln.strip()
            if not ln:
                continue
            if ln.startswith("•"):
                story.append(Paragraph(rich(ln[1:].strip()), st_bul, bulletText="•"))
            elif re.match(r"^[⁰¹²³⁴⁵⁶⁷⁸⁹]+\s", ln):
                story.append(Paragraph(rich(ln), st_s))
            else:
                story.append(Paragraph(rich(ln), base))
        story.append(Spacer(1, 4))
    if url:
        story.append(Paragraph(f'Spreadsheet lengkap: <link href="{escape(url)}" color="blue">{escape(url)}</link>', st_s))
    story.append(Spacer(1, 6))
    story.append(Paragraph("Sumber: Perusahaan (IDX), diolah Victoria Sekuritas Indonesia.", st_s))
    doc.build(story)
    return path


def make_docx(path: Path, title, paras, url, img, company) -> Path:
    from docx import Document
    from docx.shared import Mm, Pt, RGBColor
    red = RGBColor.from_string(cfg.SETTINGS.get("theme", {}).get("header", "C00000"))
    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Mm(16)
        s.top_margin = s.bottom_margin = Mm(14)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(10)
    p = d.add_paragraph()
    r = p.add_run(company)
    r.font.size, r.font.color.rgb = Pt(8), RGBColor(0x59, 0x59, 0x59)
    p = d.add_paragraph()
    r = p.add_run(title)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(14), red
    d.add_picture(str(img), width=Mm(178))

    def add(par, text):
        for t, b in _inline(text):
            run = par.add_run(t)
            run.bold = b

    for block in paras:
        for ln in block.split("\n"):
            ln = ln.strip()
            if not ln:
                continue
            if ln.startswith("•"):
                add(d.add_paragraph(style="List Bullet"), ln[1:].strip())
            else:
                par = d.add_paragraph()
                add(par, ln)
                if re.match(r"^[⁰¹²³⁴⁵⁶⁷⁸⁹]+\s", ln):
                    for run in par.runs:
                        run.font.size = Pt(8)
    if url:
        par = d.add_paragraph()
        run = par.add_run(f"Spreadsheet lengkap: {url}")
        run.font.size = Pt(8)
    par = d.add_paragraph()
    run = par.add_run("Sumber: Perusahaan (IDX), diolah Victoria Sekuritas Indonesia.")
    run.font.size = Pt(8)
    d.save(str(path))
    return path


def build_file(cmd: str, kode: str, periode: str | None, bahasa: str | None = "id") -> tuple[Path, str]:
    from core.storage import get_storage
    st = get_storage()
    kode = kode.strip().upper()
    data, P, table = _load(st, kode, periode)
    name = f"{kode} {P.label}"
    if cmd == "excel":
        from bot2_extractor import release_book
        path = cfg.WORK_DIR / f"{kode}_{P.label}_Tabel_Laporan_Keuangan.xlsx"
        if (cfg.SETTINGS.get("report") or {}).get("layout", "v1") == "v2":
            try:                                          # nama file seragam: KODE_PERIODE_Judul.xlsx
                from bot3_narrator import report_v2
                nar = report_v2.get_narrative(st, data, P, table, [])
                if nar and nar.get("title"):
                    path = cfg.WORK_DIR / f"{report_v2.file_base(kode, P, nar['title'])}.xlsx"
            except Exception as e:
                log.info("%s: judul untuk nama file Excel tidak tersedia: %s", kode, e)
        release_book.build(path, table, data)
        return path, f"{name}: spreadsheet laporan keuangan (rumus hidup)"
    if cfg.SETTINGS.get("commands", {}).get("full_report", True):
        from bot3_narrator import report_full
        en = str(bahasa or "id").lower().startswith("en")
        fmt = {"word": "docx", "pptx": "pptx"}.get(cmd, "pdf")
        path, _src = report_full.build(st, data, P, table, "en" if en else "id", fmt)
        kind = {"docx": "Word", "pptx": "PowerPoint"}.get(fmt, "PDF")
        v2 = fmt == "pptx" or (cfg.SETTINGS.get("report") or {}).get("layout", "v1") == "v2"
        if v2 and fmt != "docx":
            return path, f"{name}: Laporan Lengkap ({kind})"
        return path, (f"{name}: Full Report ({kind}, English)" if en else f"{name}: Laporan Lengkap ({kind})")
    title, paras, url, img = _content(st, data, P, table)
    company = data.get("name", kode)
    if cmd == "word":
        path = cfg.WORK_DIR / f"{kode}_{P.label}_Analisis.docx"
        return make_docx(path, title, paras, url, img, company), f"{name}: tabel ringkas dan highlight (Word)"
    path = cfg.WORK_DIR / f"{kode}_{P.label}_Analisis.pdf"
    return make_pdf(path, title, paras, url, img, company), f"{name}: tabel ringkas dan highlight (PDF)"


def reply(app_id: str, token: str, content: str, file: Path | None = None) -> None:
    """Ganti pesan 'sedang diproses' dengan hasil (token interaksi, berlaku 15 menit)."""
    import requests
    url = f"{API}/webhooks/{app_id}/{token}/messages/@original"
    payload = {"content": content[:1900]}
    if file:
        payload["attachments"] = [{"id": 0, "filename": file.name}]
        with open(file, "rb") as fh:
            r = requests.patch(url, data={"payload_json": json.dumps(payload)},
                               files={"files[0]": (file.name, fh)}, timeout=120)
    else:
        r = requests.patch(url, json=payload, timeout=60)
    if r.status_code >= 300:
        log.warning("Balasan Discord gagal (%s): %s", r.status_code, r.text[:300])


def run_from_env() -> None:
    """Dipanggil workflow perintah.yml dengan client_payload dari Worker."""
    p = json.loads(os.environ.get("PERINTAH", "{}"))
    app_id, token = p.get("app_id") or os.getenv("DISCORD_APP_ID", ""), p.get("token", "")
    try:                                          # hanya di channel yang tersambung webhook rilis
        import requests
        wh = requests.get(os.environ["DISCORD_WEBHOOK_URL"], timeout=30).json()
        if p.get("channel_id") and wh.get("channel_id") and p["channel_id"] != wh["channel_id"]:
            reply(app_id, token, f"Perintah ini dipakai di channel <#{wh['channel_id']}>.")
            return
    except Exception as e:
        log.info("Cek channel dilewati: %s", e)
    try:
        path, msg = build_file(p.get("cmd", "pdf"), p.get("kode", ""), p.get("periode"), p.get("bahasa") or "id")
        reply(app_id, token, msg, path)
    except ValueError as e:
        reply(app_id, token, f"Tidak bisa diproses: {e}")
    except Exception as e:
        log.exception("Perintah gagal")
        reply(app_id, token, f"Maaf, file gagal dibuat ({type(e).__name__}). Tim akan mengecek log bot.")


# ------------------------------------------------------------------ pendaftaran perintah slash
def register() -> None:
    """Daftarkan /pdf /word /excel ke server tempat webhook berada (sekali saja, atau saat perintah diubah)."""
    import requests
    app_id, bot = os.environ["DISCORD_APP_ID"], os.environ["DISCORD_BOT_TOKEN"]
    guild = os.getenv("DISCORD_GUILD_ID")
    if not guild:
        guild = requests.get(os.environ["DISCORD_WEBHOOK_URL"], timeout=30).json()["guild_id"]
    opts = [{"type": 3, "name": "kode", "description": "Kode saham, mis. AADI", "required": True, "min_length": 4,
             "max_length": 4},
            {"type": 3, "name": "periode", "description": "Mis. 3Q26, 9M26, FY25 (kosong = terbaru)", "required": False}]
    lang = {"type": 3, "name": "bahasa", "description": "Bahasa laporan (kosong = Indonesia)", "required": False,
            "choices": [{"name": "Indonesia", "value": "id"}, {"name": "English", "value": "en"}]}
    v2 = (cfg.SETTINGS.get("report") or {}).get("layout", "v1") == "v2"
    pdf_opts = opts if v2 else opts + [lang]                 # format baru: Bahasa Indonesia saja
    cmds = [{"name": "pdf", "description": "Laporan lengkap emiten dalam PDF", "options": pdf_opts},
            {"name": "word", "description": "Laporan lengkap emiten dalam Word", "options": opts + [lang]},
            {"name": "excel", "description": "Spreadsheet laporan keuangan dengan rumus", "options": opts},
            {"name": "pptx", "description": "Laporan lengkap emiten dalam PowerPoint", "options": opts}]
    r = requests.put(f"{API}/applications/{app_id}/guilds/{guild}/commands", json=cmds,
                     headers={"Authorization": f"Bot {bot}"}, timeout=60)
    print("Daftar perintah:", r.status_code, r.text[:300])
    r.raise_for_status()
