"""Narasi semi-manual lewat chat Claude (langganan Team, tanpa API).

Alur:
1. Bot menulis file prompt ke _Sistem/untuk_claude/KODE_3Q26.md (tabel, daftar angka resmi, temuan, kandidat katalis).
2. Anda membuka chat Claude (konektor Google Drive aktif) dan mengetik: "proses antrean narasi".
   Claude membaca file prompt dan menyimpan jawabannya ke _Sistem/dari_claude/KODE_3Q26_narasi.md.
3. Bot membaca jawaban, memeriksanya (angka harus persis dari daftar resmi, kata terlarang, katalis wajib link),
   lalu mengirim ke Discord. Bila jawaban tidak masuk dalam batas waktu, narasi otomatis yang dikirim.
"""
import re

from core import config as cfg

CM = cfg.SETTINGS.get("claude_manual", {})


def enabled_for(ticker: str) -> bool:
    raw = CM.get("tickers") or []
    if isinstance(raw, str):                     # mis. "tickers: ALL" atau "tickers: BBCA, BBRI"
        raw = [x for x in raw.replace(";", ",").split(",")]
    t = [str(x).strip().upper() for x in raw if str(x).strip()]
    return "ALL" in t or ticker.upper() in t


def _view_md(table: dict) -> str | None:
    """Tabel format baru (sama dengan gambar Discord). ★ = baris blok hijau (penggerak/perubahan signifikan)."""
    view = table.get("view")
    if not view:
        return None
    c, sc, dec = view["cols"], view["scale"], view["decimals"]
    lines = [f"| Item | {c[0]} | {c[1]} | YoY | {c[2]} | {c[3]} | QoQ |", "|---|---|---|---|---|---|---|"]

    def val(v, fmt):
        if v is None:
            return "-"
        return f"{v * 100:.1f}%" if fmt == "pct" else f"{v / sc:,.{dec}f}"

    def gr(g, fmt):
        if g is None:
            return "-"
        if g in ("nm", "new"):
            return {"nm": "n.m.", "new": "baru"}[g]
        return f"{g:+,} bps" if fmt == "pct" else f"{g * 100:+.1f}%"
    for r in view["rows"]:
        if r["kind"] == "sec":
            lines.append(f"| **{r['label_en']}** | | | | | | |")
            continue
        v = r["vals"]
        star = "★ " if r.get("hl") else ""
        ind = "&nbsp;&nbsp;" if r["kind"] == "comp" else ""
        lines.append(f"| {ind}{star}{r.get('label') or r['label_en']} | {val(v[0], r['fmt'])} | {val(v[1], r['fmt'])} | "
                     f"{gr(r['growth'][0], r['fmt'])} | {val(v[2], r['fmt'])} | {val(v[3], r['fmt'])} | "
                     f"{gr(r['growth'][1], r['fmt'])} |")
    if view.get("note"):
        lines.append(f"\nCatatan tabel: {view['note']}")
    return "\n".join(lines)


def _evidence_md(table: dict, facts) -> str:
    """Bukti penyebab dari catatan atas laporan keuangan (PDF) & arus kas, dengan angka resmi yang boleh dipakai."""
    ev = table.get("evidence") or {}
    names = {"tax": "Rekonsiliasi pajak", "other_income": "Rincian pendapatan lain", "ga": "Rincian beban umum & administrasi",
             "selling": "Rincian beban penjualan", "opex": "Rincian beban usaha", "personnel": "Rincian beban karyawan",
             "cogs": "Rincian beban pokok", "finance": "Rincian beban keuangan", "provision": "Rincian beban pencadangan",
             "cf_investing": "Arus kas investasi (pos terbesar)", "cf_financing": "Arus kas pendanaan (pos terbesar)"}
    out = []
    for k, item in ev.items():
        out.append(f"**{names.get(k, k)}**" + (f" (halaman PDF {item['page']})" if item.get("page") else ""))
        for d in item.get("drivers", []):
            try:
                cur = facts.money(d["cur"], how="note") if d.get("cur") else "-"
                pr = facts.money(d["prior"], how="note") if d.get("prior") else "-"
                g = ""
                if d.get("prior") and d.get("cur") and d["prior"] > 0 and d["cur"] > 0:
                    g = " | perubahan " + facts.pct(d["cur"] / d["prior"] - 1, how="note", signed=True)
            except Exception:
                continue
            out.append(f"- {d['label_id']} ({d['label_en']}): kini {cur}, sebelumnya {pr}{g}"
                       + (" | SEKALI TERJADI" if d.get("one_off") else ""))
        for gname in item.get("groups", []):
            try:
                g = facts.pct(gname["cur"] / gname["prior"] - 1, how="note", signed=True) if gname.get("prior") else ""
                out.append(f"- Subtotal {gname['label']}: kini {facts.money(gname['cur'], how='note')}, sebelumnya "
                           f"{facts.money(gname['prior'], how='note')}" + (f" | perubahan {g}" if g else ""))
            except Exception:
                pass
        if item.get("etr_ex_oneoff") is not None:
            out.append(f"- Tarif pajak efektif tanpa pos sekali terjadi: {facts.level(item['etr_ex_oneoff'])}")
    return "\n".join(out) or "(tidak ada catatan yang terbaca dengan yakin; jangan menebak penyebab)"


def extra_numbers(table: dict, facts) -> None:
    """Daftarkan angka tabel tampilan (nilai, %, bps, bertanda & tanpa tanda) sebagai angka resmi tambahan."""
    view = table.get("view") or {}
    for r in view.get("rows", []):
        if r["kind"] == "sec":
            continue
        for i, v in enumerate(r["vals"]):
            try:
                if v is None:
                    continue
                facts.level(v) if r["fmt"] == "pct" else facts.money(v, how="table")
            except Exception:
                pass
        if r["fmt"] == "num":                       # selisih nominal (mis. "bertambah USD275,1 juta")
            for a, b in ((r["vals"][0], r["vals"][1]), (r["vals"][2], r["vals"][3])):
                if a is not None and b is not None and a != b:
                    try:
                        facts.money(b - a, how="delta")
                    except Exception:
                        pass
        for g in r["growth"]:
            if not isinstance(g, (int, float)):
                continue
            try:
                if r["fmt"] == "pct":
                    facts.bps(g / 10000)
                    facts.bps(g / 10000, signed=False)
                else:
                    facts.pct(g, how="table")
                    facts.pct(g, how="table", signed=True)
            except Exception:
                pass


    for f in list(facts.items):                    # "Rp336,18 triliun" juga boleh ditulis "Rp336,2 triliun"
        m = re.fullmatch(r"(Rp|USD)(\d[\d.]*),(\d)(\d) (triliun|miliar)", f["text"])
        if m and m.group(5) == "triliun":
            v = float(m.group(2).replace(".", "") + "." + m.group(3) + m.group(4))
            alt = f"{m.group(1)}{_idn(round(v, 1), 1)} {m.group(5)}"
            facts._reg(alt, f["value"], None, "rounding", f["tol"] * 10)


def _idn(x, dec):
    s = f"{abs(x):,.{dec}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def _table_md(table: dict) -> str:
    cols = table["cols"]
    lines = [f"| Item | {cols[0]} | {cols[1]} | YoY | {cols[2]} | {cols[3]} | {cols[4]} | QoQ | YoY |",
             "|---|---|---|---|---|---|---|---|---|"]
    div = 1e9 if table.get("decimals", 0) == 0 else 1e6
    for r in table["rows"]:
        if r["kind"] in ("section", "subsection"):
            lines.append(f"| **{r.get('label_en', r['label'])}** | | | | | | | | |")
            continue
        if r["fmt"] == "pct":
            v = ["" if x is None else f"{x * 100:.2f}%" for x in r["vals"]]
            g = ["", "", ""]
        elif r["fmt"] in ("x", "days"):
            v = ["" if x is None else f"{x:.2f}" for x in r["vals"]]
            g = ["", "", ""]
        else:
            v = ["-" if x is None else f"{x / div:,.1f}" for x in r["vals"]]
            g = ["n.m." if x is None else f"{x * 100:+.1f}%" for x in r["growth"]]
        ind = "&nbsp;&nbsp;" if r["kind"] == "comp" else ""
        lines.append(f"| {ind}{r['label']} | {v[0]} | {v[1]} | {g[0]} | {v[2]} | {v[3]} | {v[4]} | {g[1]} | {g[2]} |")
    return "\n".join(lines)


def _format_block(table, P) -> str:
    style = cfg.SETTINGS.get("narrative", {}).get("style", "highlight")
    L = table["view"]["cols"][1] if table.get("view") else table["cols"][1]
    Lpy = table["view"]["cols"][0] if table.get("view") else table["cols"][0]
    if style == "highlight":
        return f"""GAYA: analis profesional tetapi sederhana, untuk nasabah awam yang waktunya terbatas (250-400 kata).
Struktur WAJIB (tanpa sub-judul lain, JANGAN menulis judul "Narasi"):

# <judul: "{{KODE}} {L}: <inti kinerja>, <penyebab utama>", maks. 14 kata>

**Highlight**
• <4-5 poin dari baris tabel terpenting (★ = penggerak/perubahan signifikan); boleh 1 poin QoQ bila ada>

<paragraf 1: apa yang terjadi pada pendapatan & penggerak utamanya>

<paragraf 2: KENAPA laba bergerak: beban, pajak, pos lain; sebut penyebab dari BUKTI PENYEBAB>

<paragraf 3: kuartal terakhir (QoQ, bila ada) + neraca & arus kas>

## Katalis Positif
- <katalis> (sumber, dd/mm/yyyy) https://...

**Hal yang perlu diperhatikan**
1. <hal 1>
2. <hal 2-3>

POLA PENULISAN ANGKA (wajib):
- Highlight & kalimat PERTAMA tiap paragraf: "[Pos] mengalami kenaikan/penurunan sebesar X% YoY menjadi [nilai] di {L}"
  (kuartal: "... sebesar X% QoQ menjadi [nilai] di {P.q_label}").
- Kalimat berikutnya ringkas, persentase di dalam kurung BERTANDA: "naik menjadi USD3,72 miliar (+8,0%)",
  "turun menjadi USD130,1 juta (-6,9%)", margin "(+430 bps)".
- Margin/rasio: "meningkat dari X% di {Lpy} menjadi Y% di {L}".
- JANGAN menulis angka periode pembanding di dalam kurung (contoh yang DILARANG: "({Lpy}: USD3,61 miliar)").
- Pertumbuhan >= 100%: tulis "lebih dari dua kali lipat", bukan persen.
- Setiap kenaikan/penurunan penting WAJIB disertai penyebabnya bila ada di BUKTI PENYEBAB atau rincian tabel.
  Penyebab dari luar laporan (harga komoditas, volume, kebijakan) hanya boleh bila ada sumber berita (dengan link).
  Bila penyebab tidak ada di data, jangan menebak; cukup sebut mekanismenya (mis. "beban naik lebih cepat dari pendapatan").
- Pos yang bersifat SEKALI TERJADI harus disebut demikian, dan dampaknya ke laba ke depan dijelaskan."""
    if style == "ringkas":
        return f"""GAYA: RINGKAS untuk nasabah awam yang punya waktu terbatas (total 120-200 kata, bisa dibaca 1 menit).
Bahasa sederhana, hindari istilah teknis (tulis "dibanding tahun lalu", "dari kuartal sebelumnya", "sejak awal
tahun", "biaya cadangan kerugian"); singkatan yang tetap dipakai (mis. CIR) dijelaskan sekali. Perubahan margin
ditulis "dari X% menjadi Y%" (tanpa bps). Pertumbuhan di atas 100% ditulis nominal, bukan persen.

# <judul singkat: tema utama, maks. 10 kata>

**Ringkasan {table['cols'][1]}**
• <baris-baris utama dari DATA TABEL: pendapatan, laba bersih, margin; bank: laba, pendapatan bunga bersih,
  biaya, CIR, biaya cadangan, kredit/pembiayaan, dana nasabah; tambahkan satu baris kuartal {P.q_label}>

**Intinya:** <1-2 kalimat: gambaran besar kinerja>

**Yang perlu diketahui**
• **<label singkat>:** <poin 1>
• **<label singkat>:** <poin 2-4, maks. 4 poin>

## Katalis Positif
- <katalis> (sumber, dd/mm/yyyy) https://...

**Yang perlu dipantau:** <1-2 hal ke depan, tanpa menebak penyebab>"""
    return f"""# <judul bertema, maks. 12 kata>

**Ringkasan {table['cols'][1]}**
• **Kinerja:** ...
• **Profitabilitas:** ...
• **Perlu dicermati:** ...

<3–6 paragraf analisis>

## Katalis Positif
- <katalis> (sumber, dd/mm/yyyy) https://...

<paragraf "Hal yang perlu dicermati pada {P.next().label}: (1) ...; (2) ...">"""


def build_prompt(ticker, company, P, table, facts, rule_title, rule_paras, catalyst_items, banned) -> str:
    extra_numbers(table, facts)
    evidence_txt = _evidence_md(table, facts)          # mendaftarkan angka bukti ke daftar resmi
    allowed = []
    for f in facts.items:
        if f["text"] not in [a.split(" ← ")[0] for a in allowed]:
            src = f"{f['src'][0]} kolom {f['src'][1]}" if f.get("src") else f["how"]
            allowed.append(f"{f['text']} ← {src}")
    bank = table["template"].startswith("bank")
    cats = "\n".join(f"- {c['title']} ({c['source']}, {c['date']:%d/%m/%Y}) {c['link']}" for c in catalyst_items) or "- (tidak ada)"
    return f"""# TUGAS NARASI: {ticker} {P.label} ({company})

Tulis narasi analisis laporan keuangan untuk investor & nasabah dalam Bahasa Indonesia baku, gaya riset ekuitas
profesional, luwes, tidak kaku, dan mudah dipahami dalam 5 menit.

## ATURAN WAJIB (jawaban yang melanggar akan ditolak otomatis)
1. Setiap angka (nominal, %, bps) HANYA boleh diambil dari DAFTAR ANGKA RESMI dan ditulis PERSIS sama.
   Jangan membulatkan ulang, menghitung angka baru, atau memakai minus untuk nominal (tulis "turun"/"berbalik").
2. Perubahan margin/rasio mengikuti GAYA di FORMAT JAWABAN. Rasio berubah < 25 bps disebut "relatif stabil".
3. Kata positif (solid, kuat) hanya untuk pendapatan/laba/aset produktif; untuk biaya pakai kata netral.
4. Jangan menulis kata: "searah", "n.m."{', "laba kotor", "GPM", "beban pokok"' if bank else ''}, serta: {", ".join(banned)}.
5. Jangan berspekulasi soal penyebab yang tidak ada di data. Penyebab diambil dari BUKTI PENYEBAB dan rincian tabel.
6. Label laba mengikuti tabel (hierarki: laba total → atribusi induk → operasi berkelanjutan).
7. Katalis positif: boleh mencari di web; MAKSIMAL 3 butir; setiap butir WAJIB ada link sumber (https://) dan tanggal.
   Hanya katalis yang benar-benar ada sumbernya. Angka di bagian katalis boleh dari sumber berita.

## FORMAT JAWABAN
Simpan sebagai file baru di Google Drive folder `_Sistem/{CM.get('answer_folder', 'dari_claude')}` dengan nama
`{ticker}_{P.label}_narasi.md`, isi:

{_format_block(table, P).replace('{KODE}', ticker)}

## DATA TABEL (★ = baris blok hijau: penggerak utama / perubahan signifikan)
{_view_md(table) or _table_md(table)}

## BUKTI PENYEBAB (dari catatan atas laporan keuangan & laporan arus kas; angka di sini boleh dipakai)
{_evidence_md(table, facts)}

## DAFTAR ANGKA RESMI (hanya ini yang boleh dipakai)
{chr(10).join("- " + a for a in allowed)}

## TEMUAN ANALISIS BOT (bahan, boleh disusun ulang dengan bahasa sendiri)
Judul usulan: {rule_title}

{chr(10).join(rule_paras)}

## KANDIDAT KATALIS DARI BERITA (boleh dipakai/ditambah dari pencarian web)
{cats}
"""


def parse_answer(text: str):
    """Kembalikan (judul, paragraf, blok_katalis)."""
    text = text.replace("\r\n", "\n").strip()
    m = re.search(r"^#\s+(.+)$", text, re.M)
    title = m.group(1).strip() if m else None
    body = text[m.end():].strip() if m else text
    cat_block = None
    cm = re.search(r"^##\s*Katalis Positif\s*$(.*?)(?=^[^\-\s]|\Z)", body, re.M | re.S | re.I)
    if cm:
        cat_block = cm.group(1).strip()
        body = (body[:cm.start()] + body[cm.end():]).strip()
    body = sanitize(body)
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    return title, paras, cat_block


def sanitize(body: str) -> str:
    """Rapikan variasi format yang aman diperbaiki otomatis (bukan isi/angka)."""
    body = re.sub(r"^\s*(#{1,4}\s*|\*\*)\s*Narasi\s*(\*\*)?:?\s*$", "", body, flags=re.M | re.I)
    body = re.sub(r"^\s*#{1,4}\s*(Highlight)\s*:?\s*$", r"**\1**", body, flags=re.M | re.I)
    body = re.sub(r"^\s*#{1,4}\s*(Hal yang perlu diperhatikan)\s*:?\s*$", r"**\1**", body, flags=re.M | re.I)
    body = re.sub(r"^\s*[-*]\s+(?=\S)", "• ", body, flags=re.M) if "**Highlight**" in body and "•" not in body else body
    body = re.sub(r"(\*\*Highlight\*\*)\s*\n\s*\n", r"\1\n", body)
    body = re.sub(r"(\*\*Hal yang perlu diperhatikan\*\*)\s*\n\s*\n", r"\1\n", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def check_answer(title, paras, cat_block, allowed: set[str], template: str) -> list[str]:
    from bot3_narrator.facts import BPS_RE, MONEY_RE, PCT_RE
    bad = []
    if not title:
        bad.append("judul tidak ada (baris pertama harus '# Judul')")
    text = "\n".join([title or ""] + paras)
    if re.search(r"(?:Rp|USD)\s?-\d", text, re.I):
        bad.append("nominal bertanda minus")
    allowed_abs = {a.lstrip("+-") for a in allowed}
    for rx in (MONEY_RE, PCT_RE, BPS_RE):
        for mt in rx.findall(text):
            if mt not in allowed and mt.lstrip("+-") not in allowed_abs:
                bad.append(f"angka di luar daftar resmi: {mt}")
    if re.search(r"\((?:\dQ|\dM|FY)\d{2}:\s*(?:Rp|USD)", text):
        bad.append("angka periode pembanding di dalam kurung (dilarang)")
    if re.search(r"\bsearah\b", text, re.I) or "n.m." in text:
        bad.append("kata terlarang (searah / n.m.)")
    if template.startswith("bank") and re.search(r"laba kotor|\bGPM\b|beban pokok", text, re.I):
        bad.append("istilah nonbank di narasi bank")
    if cat_block:
        items = [l for l in cat_block.splitlines() if l.strip().startswith("-")]
        if len(items) > 3:
            bad.append("katalis lebih dari 3 butir")
        for l in items:
            if not re.search(r"https?://\S+", l):
                bad.append(f"katalis tanpa link sumber: {l[:60]}")
    return sorted(set(bad))


def feedback_prompt(ticker, label, bad: list[str], answer_text: str) -> str:
    """File perbaikan untuk Claude bila jawaban ditolak (diproses lagi lewat 'proses antrean narasi')."""
    folder = CM.get("answer_folder", "dari_claude")
    return f"""# PERBAIKAN NARASI: {ticker} {label}

Jawaban sebelumnya DITOLAK pemeriksa otomatis. Perbaiki HANYA bagian yang melanggar, pertahankan isi lainnya,
lalu simpan ulang ke `_Sistem/{folder}/{ticker}_{label}_narasi.md` (ganti file lama bila ada).
Aturan lengkap & daftar angka resmi ada di file prompt `{ticker}_{label}.md` di folder yang sama dengan file ini.

## Pelanggaran
{chr(10).join("- " + b for b in bad)}

## Jawaban yang ditolak
{answer_text}
"""
