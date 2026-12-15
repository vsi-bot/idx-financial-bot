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
    import os
    if os.getenv("TANPA_CLAUDE", "").strip() in ("1", "true"):   # run manual: kirim narasi otomatis langsung
        return False
    try:                                         # Google Sheet "Pengaturan Bot" (kolom Narasi) bila ada
        from core.sysfiles import narration_mode
        mode = narration_mode(ticker)
        if mode:
            return mode == "Antrean Claude"
    except Exception:
        pass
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


def _register_full_rows(table: dict, facts) -> None:
    """Semua angka resmi hasil hitung bot (termasuk rasio analisis di sheet Analisis): nilai, selisih,
    pertumbuhan (YoY kumulatif, QoQ, YoY kuartalan), level rasio, selisih bps, kali (x) dan hari."""
    for r in table.get("rows", []):
        if r.get("kind") == "section":
            continue
        vals, fmt = r.get("vals") or [], r.get("fmt", "num")
        for v in vals:
            if v is None:
                continue
            try:
                {"pct": lambda x: facts.level(x), "x": lambda x: facts.mult(x), "days": lambda x: facts.days(x)}.get(
                    fmt, lambda x: facts.money(x, how="table"))(v)
            except Exception:
                pass
        pairs = [(0, 1), (3, 4), (2, 4)] if len(vals) >= 5 else [(0, 1)]
        for a, b in pairs:
            if len(vals) <= b or vals[a] is None or vals[b] is None:
                continue
            try:
                if fmt == "pct":
                    for d in (vals[b] - vals[a], (round(vals[b] * 100, 1) - round(vals[a] * 100, 1)) / 100):
                        facts.bps(d)
                        facts.bps(d, signed=False)
                elif fmt == "num" and vals[a] != vals[b]:
                    facts.money(vals[b] - vals[a], how="delta")
            except Exception:
                pass
        for g in r.get("growth") or []:
            if isinstance(g, (int, float)) and fmt == "num":
                try:
                    facts.pct(g, how="table")
                    facts.pct(g, how="table", signed=True)
                except Exception:
                    pass


def extra_numbers(table: dict, facts) -> None:
    """Daftarkan angka tabel tampilan (nilai, %, bps, bertanda & tanpa tanda) sebagai angka resmi tambahan."""
    _register_full_rows(table, facts)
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
        if r["kind"] == "comp" and r["fmt"] == "num" and r.get("parent"):   # kontribusi komponen (0-100%)
            par = next((x for x in view["rows"] if x.get("key") == r["parent"]), None)
            for ia, ib in ((0, 1), (2, 3)):
                try:
                    tot = par["vals"][ib] - par["vals"][ia]
                    d = r["vals"][ib] - (r["vals"][ia] or 0)
                    if tot and 0 < d / tot <= 1:
                        facts.pct(d / tot, how="contrib")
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
    if style == "poin":
        q = P.q_label
        return f"""GAYA: highlight poin untuk nasabah, bisa dibaca dalam 5 menit. Hanya penggerak utama dan perubahan besar
di emiten dan periode ini; satu poin satu pesan; urutan laba rugi lalu neraca. Tanpa sub-judul lain.

# <judul: "{{KODE}} {L}: <inti kinerja>, <penyebab utama>", maks. 12 kata>

• <poin 1>
• <poin 2> ... (5-6 poin, sesuaikan kondisi perusahaan)

**Perlu diperhatikan**
1. <hal 1>
2. <hal 2-3>

¹ <Sumber, dd/mm/yyyy: https://...>   (atau: Laporan Tahunan KODE 2025, hlm. 86 / Paparan Publik, slide 12)

POLA PENULISAN (wajib):
- Poin pertama: "[Pos] naik/turun sebesar X% YoY menjadi [nilai] di {L}". Poin berikutnya tanpa periode:
  "[Pos] naik sebesar X% YoY menjadi [nilai]". Kuartal: "Di {q}, laba bersih turun sebesar X% QoQ menjadi [nilai]".
- JANGAN menulis "dari [nilai lama]" dan jangan menulis angka periode pembanding dalam kurung.
- Komponen: "[komponen] yang naik sebesar X% YoY menjadi [nilai] (kontribusi Z%)". Kontribusi = porsi dari total
  perubahan pos induknya; hanya bila 0-100%. Bila lewat 100% atau berlawanan arah: "naik ..., tetapi diimbangi ...".
- Setiap komponen yang disebut wajib punya persen YoY. Komponen tanpa angka tahun lalu: tulis nilai + kontribusi
  saja, JANGAN menulis "segmen baru" atau menjelaskan kenapa tidak ada YoY.
- Pertumbuhan 100-200% tetap persen; di atas 200% tulis "N kali lipat". Jangan memakai kata "hanya".
- Margin: "Margin laba kotor membaik/menyempit menjadi Y% (+N bps), karena ...".
- Laba bersih memakai JEMBATAN LABA: sebut penopang utama, lalu berapa persen yang tergerus penekan utama
  (atau untuk penurunan: penekan utama dulu, lalu berapa persen yang tertahan penopang). Pos < 10% tidak disebut.
- Lapis kedua setiap poin adalah KENAPA (5W+1H bila ada): dari BUKTI PENYEBAB, DOKUMEN PERUSAHAAN, lalu berita.
  Penyebab dari luar laporan keuangan WAJIB diberi nomor pangkat (¹ ² ³) di akhir kalimatnya, dengan sumber di
  bagian paling bawah (judul/nama dokumen, tanggal, link atau halaman). Angka dari berita/dokumen HANYA boleh di
  kalimat bernomor pangkat. Tanpa sumber: jangan menebak, cukup sebut mekanismenya.
- Pos SEKALI TERJADI disebut demikian, dan dampaknya ke laba ke depan dijelaskan di Perlu diperhatikan."""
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


def build_prompt(ticker, company, P, table, facts, rule_title, rule_paras, catalyst_items, banned,
                 subsector=None, doc_facts=None) -> str:
    extra_numbers(table, facts)
    _evidence_md(table, facts)                          # mendaftarkan angka bukti ke daftar resmi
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

## PERTANYAAN "KENAPA" UNTUK SEKTOR INI (jawab yang ada sumbernya saja; lewati yang tidak)
{chr(10).join("- " + q for q in cfg.sector_questions(subsector)) or "- (umum)"}

## DOKUMEN PERUSAHAAN (pubex, presentasi, annual report; prioritas di atas berita, wajib dirujuk dengan nomor pangkat)
{_docs_md(doc_facts)}

## KANDIDAT BERITA (boleh dipakai/ditambah dari pencarian web; wajib nomor pangkat + link di catatan kaki)
{cats}
"""


def _docs_md(doc_facts) -> str:
    if not doc_facts:
        return "- (belum ada dokumen pendukung terindeks)"
    out = []
    for f in doc_facts[:40]:
        out.append(f"- [{f.get('topic', '-')}] {f.get('text', '').strip()} ← {f.get('source', '')}")
    return "\n".join(out)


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
    """Rapikan variasi format yang aman diperbaiki otomatis (bukan isi/angka), termasuk format lama v6."""
    body = re.sub(r"^\s*(\*\*|#{1,4}\s*)(Ringkasan|Highlight|Sorotan)[^\n*]*(\*\*)?:?\s*$", "**Highlight**", body,
                  flags=re.M | re.I)
    body = re.sub(r"^(\s*[•\-*]\s+)\*\*[^*\n]{1,30}:\*\*\s*(\S)", lambda m: m.group(1) + m.group(2).upper(), body,
                  flags=re.M)
    m = re.search(r"^\s*(?:\*\*)?Hal yang perlu (?:dicermati|diperhatikan|dipantau)[^:\n]*:(?:\*\*)?\s*(\(1\).+)$",
                  body, re.M | re.I)
    if m:
        pts = [p.strip(" ;.") for p in re.split(r"\(\d\)\s*", m.group(1)) if p.strip(" ;.")]
        repl = "\n\n**Hal yang perlu diperhatikan**\n" + "\n".join(f"{i}. {p[:1].upper() + p[1:]}." for i, p in enumerate(pts, 1))
        body = body[:m.start()] + repl + body[m.end():]
    body = re.sub(r"^\s*(?:\*\*)?(?:#{1,4}\s*)?Hal yang perlu (?:dicermati|dipantau)[^\n]*$", "**Hal yang perlu diperhatikan**",
                  body, flags=re.M | re.I)
    body = re.sub(r"^\s*(#{1,4}\s*|\*\*)\s*Narasi\s*(\*\*)?:?\s*$", "", body, flags=re.M | re.I)
    body = re.sub(r"^\s*#{1,4}\s*(Highlight)\s*:?\s*$", r"**\1**", body, flags=re.M | re.I)
    body = re.sub(r"^\s*#{1,4}\s*(Hal yang perlu diperhatikan)\s*:?\s*$", r"**\1**", body, flags=re.M | re.I)
    body = re.sub(r"^\s*[-*]\s+(?=\S)", "• ", body, flags=re.M) if "**Highlight**" in body and "•" not in body else body
    body = re.sub(r"(\*\*Highlight\*\*)\s*\n\s*\n", r"\1\n", body)
    body = re.sub(r"(\*\*Hal yang perlu diperhatikan\*\*)\s*\n\s*\n", r"\1\n", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def check_answer(title, paras, cat_block, allowed: set[str], template: str) -> list[str]:
    from bot3_narrator.facts import BPS_RE, MONEY_RE, PCT_RE, footnote_problems, unsourced
    bad = []
    if not title:
        bad.append("judul tidak ada (baris pertama harus '# Judul')")
    text = "\n".join([title or ""] + paras)
    if re.search(r"(?:Rp|USD)\s?-\d", text, re.I):
        bad.append("nominal bertanda minus")
    bad += footnote_problems(text)
    if cfg.SETTINGS.get("narrative", {}).get("style") == "poin" and re.search(r"\bhanya\b", text, re.I):
        bad.append("kata 'hanya' tidak dipakai di narasi")
    allowed_abs = {a.lstrip("+-") for a in allowed}
    for rx in (MONEY_RE, PCT_RE, BPS_RE):
        for mt in rx.findall(unsourced(text)):
            if mt not in allowed and mt.lstrip("+-") not in allowed_abs:
                bad.append(f"angka di luar daftar resmi: {mt}")
    if re.search(r"\((?:\dQ|\dM|FY)\d{2}:\s*(?:Rp|USD)", text):
        bad.append("angka periode pembanding di dalam kurung (dilarang)")
    if re.search(r"\bsearah\b", text, re.I) or "n.m." in text:
        bad.append("kata terlarang (searah / n.m.)")
    if template.startswith(("bank", "financing")) and re.search(r"laba kotor|\bGPM\b|beban pokok", text, re.I):
        bad.append("istilah nonbank di narasi bank")
    if cat_block:
        items = [l for l in cat_block.splitlines() if l.strip().startswith("-")]
        if len(items) > 3:
            bad.append("katalis lebih dari 3 butir")
        for l in items:
            if not re.search(r"https?://\S+", l):
                bad.append(f"katalis tanpa link sumber: {l[:60]}")
    return sorted(set(bad))


def feedback_prompt(ticker, label, bad: list[str], answer_text: str, allowed: set[str] | None = None) -> str:
    """File perbaikan untuk Claude bila jawaban ditolak (diproses lagi lewat 'proses antrean narasi')."""
    folder = CM.get("answer_folder", "dari_claude")
    if allowed:
        sug = []
        for b in bad:
            mt = re.match(r"angka di luar daftar resmi: (.+)$", b)
            if mt:
                alts = suggestions(mt.group(1), allowed)
                sug.append(f"- {mt.group(1)} -> pilih angka resmi terdekat ({', '.join(alts)}) atau hapus kalimatnya"
                           if alts else f"- {mt.group(1)} -> tidak ada padanan resmi; hapus kalimatnya")
        if sug:
            bad = [b for b in bad if not b.startswith("angka di luar")] + \
                  ["angka tidak ada di DAFTAR ANGKA RESMI (jangan menghitung sendiri):"] + sug
    return f"""# PERBAIKAN NARASI: {ticker} {label}

Jawaban sebelumnya DITOLAK pemeriksa otomatis. Perbaiki HANYA bagian yang melanggar, pertahankan isi lainnya,
lalu simpan ulang ke `_Sistem/{folder}/{ticker}_{label}_narasi.md` (ganti file lama bila ada).
Aturan lengkap & daftar angka resmi ada di file prompt `{ticker}_{label}.md` di folder yang sama dengan file ini.

## Pelanggaran
{chr(10).join(b if b.startswith("- ") else "- " + b for b in bad)}

Format WAJIB tetap: judul `# ...`, `**Highlight**` (poin •), 3 paragraf tanpa sub-judul,
`## Katalis Positif` (opsional), `**Hal yang perlu diperhatikan**` (poin bernomor).

## Jawaban yang ditolak
{answer_text}
"""


# ------------------------------------------------------------------ perbaikan otomatis jawaban Claude
_UNIT = {"juta": 1e6, "miliar": 1e9, "triliun": 1e12}


def _num(txt: str):
    """'Rp3,72 triliun' -> ('money','Rp',3.72e12) ; '+8,0%' -> ('pct',None,8.0) ; '-240 bps' -> ('bps',None,240)."""
    t = txt.strip()
    m = re.match(r"(?i)(Rp|USD)\s?-?(\d[\d.]*(?:,\d+)?)\s(juta|miliar|triliun)", t)
    if m:
        v = float(m.group(2).replace(".", "").replace(",", "."))
        return "money", m.group(1).upper().replace("RP", "Rp"), v * _UNIT[m.group(3).lower()]
    m = re.match(r"[+-]?(\d[\d.]*(?:,\d+)?)%", t)
    if m:
        return "pct", None, float(m.group(1).replace(".", "").replace(",", "."))
    m = re.match(r"[+-]?(\d[\d.]*)\sbps", t)
    if m:
        return "bps", None, float(m.group(1).replace(".", ""))
    return None, None, None


def _nearest(token: str, allowed: set[str]):
    kind, cur, v = _num(token)
    if kind is None:
        return None
    best, bd = None, None
    for a in allowed:
        k2, c2, v2 = _num(a)
        if k2 != kind or (kind == "money" and c2 != cur):
            continue
        d = abs(v2 - v)
        ok = (d <= max(0.006 * abs(v), 0.05 * (1e9 if cur == "Rp" else 1e6))) if kind == "money" else \
             (d <= 0.15) if kind == "pct" else (d <= 10)
        if ok and (bd is None or d < bd):
            best, bd = a, d
    if best is None:
        return None
    sign = token.strip()[0] if token.strip()[:1] in "+-" and kind != "money" else ""
    return sign + best.lstrip("+-")


def suggestions(token: str, allowed: set[str], n: int = 3) -> list[str]:
    kind, cur, v = _num(token)
    if kind is None:
        return []
    cands = []
    for a in allowed:
        k2, c2, v2 = _num(a)
        if k2 == kind and (kind != "money" or c2 == cur):
            cands.append((abs(v2 - v) / (abs(v) or 1), a))
    return [a for _, a in sorted(cands)[:n]]


def _bad_tokens(text: str, allowed: set[str]) -> list[str]:
    from bot3_narrator.facts import BPS_RE, MONEY_RE, PCT_RE, unsourced
    text = unsourced(text)                    # kalimat bercatatan kaki boleh memuat angka dari sumbernya
    abs_ = {a.lstrip("+-") for a in allowed}
    out = []
    for rx in (MONEY_RE, PCT_RE, BPS_RE):
        out += [t for t in rx.findall(text) if t not in allowed and t.lstrip("+-") not in abs_]
    return out


def _prune_clauses(u: str, allowed: set[str]) -> str:
    """Buang hanya bagian kecil yang berisi angka tak terverifikasi, bila kalimatnya tetap utuh tanpa bagian itu:
    '(-3,7% QoQ; +44,4% YoY)' -> '(-3,7% QoQ)', 'naik 6,0% QoQ dan 45,2% YoY' -> 'naik 6,0% QoQ'."""
    for tok in _bad_tokens(u, allowed):
        t = re.escape(tok)
        new = re.sub(r";\s*" + t + r"[^;)]*(?=\))", "", u)                       # bagian kedua dalam kurung
        if new == u:
            new = re.sub(r"\(\s*" + t + r"[^;)]*;\s*", "(", u)                     # bagian pertama dalam kurung
        if new == u:
            new = re.sub(r"\s*\(\s*" + t + r"[^()]*\)", "", u)                    # seluruh kurung berisi angka itu
        if new == u:
            new = re.sub(r"\s+dan\s+" + t + r"(\s+(YoY|QoQ|YtD))?(?=[,.;]|\s*$)", "", u)  # '... dan 45,2% YoY.'
        u = new
    return u


def repair_answer(title, paras, cats, allowed: set[str], template: str, fallback_title: str = None):
    """Perbaiki otomatis sebelum menolak. Urutan:
    1) angka yang hanya beda pembulatan -> diganti angka resmi terdekat;
    2) kalimat/butir berisi angka yang tetap tak terverifikasi -> dibuang (maks. max_dropped_sentences);
    3) kata terlarang yang aman -> diganti; judul bermasalah -> judul bot.
    Mengembalikan (title, paras, cats, catatan_perbaikan, pelanggaran_tersisa)."""
    notes, dropped = [], 0
    limit = int(CM.get("max_dropped_sentences", 3))

    def fix_text(txt):
        for tok in sorted(set(_bad_tokens(txt, allowed)), key=len, reverse=True):
            rep = _nearest(tok, allowed)
            if rep and rep != tok:
                txt = txt.replace(tok, rep)
                notes.append(f"{tok} -> {rep}")
        txt = re.sub(r"\bsearah dengan\b", "sejalan dengan", txt, flags=re.I)
        txt = re.sub(r"\bsearah\b", "sejalan", txt, flags=re.I)
        return txt

    if title:
        title = fix_text(title)
        if _bad_tokens(title, allowed) and fallback_title:
            notes.append("judul diganti judul bot (angka tak terverifikasi)")
            title = fallback_title
    elif fallback_title:
        title = fallback_title
        notes.append("judul kosong diganti judul bot")
    out = []
    bank_bad = re.compile(r"laba kotor|\bGPM\b|beban pokok", re.I) if template.startswith(("bank", "financing")) else None
    for p in paras:
        p = fix_text(p)
        lines = p.split("\n")
        keep_lines = []
        for ln in lines:
            is_item = bool(re.match(r"\s*(•|-|\d+\.)\s", ln))
            units = [ln] if is_item or ln.startswith("**") else re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", ln)
            kept = []
            for u in units:
                u = _prune_clauses(u, allowed)
                if _bad_tokens(u, allowed) or "n.m." in u or (bank_bad and bank_bad.search(u)):
                    dropped += 1
                    notes.append(f"dibuang: {u[:70]}...")
                    continue
                kept.append(u)
            if kept:
                keep_lines.append(" ".join(kept))
        if keep_lines and not all(l.startswith("**") for l in keep_lines):
            out.append("\n".join(keep_lines))
    bad = check_answer(title, out, cats, allowed, template)
    if dropped > limit:
        bad.append(f"terlalu banyak kalimat berangka tak terverifikasi ({dropped} > {limit})")
    hl = next((p for p in out if p.startswith("**Highlight**")), "")
    if hl and hl.count("•") < 2:
        bad.append("Highlight tersisa kurang dari 2 poin setelah perbaikan otomatis")
    if sum(1 for p in out if not p.startswith("**")) < 2:
        bad.append("paragraf narasi tersisa kurang dari 2 setelah perbaikan otomatis")
    return title, out, cats, notes, sorted(set(bad))
