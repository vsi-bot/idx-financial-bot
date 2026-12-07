"""Pembaca catatan atas laporan keuangan (PDF) untuk menjelaskan PENYEBAB perubahan angka.

Tanpa AI. Cara kerja:
1. Cari halaman catatan berdasarkan judul (pajak, pendapatan lain, beban umum, beban usaha, dst.).
2. Baca tabel dua kolom angka (periode berjalan vs pembanding) per baris; label bahasa Indonesia di kiri,
   bahasa Inggris di kanan. Label yang terpotong ke baris berikutnya digabung.
3. Validasi: tabel hanya dipakai jika salah satu barisnya SAMA dengan angka laporan laba rugi dari Excel
   (toleransi 0,5%). Tabel yang tidak cocok dibuang, jadi bot tidak pernah memakai angka yang salah tabel.
4. Hasil: daftar pos penyebab (nilai kini, pembanding, selisih), ditandai "sekali terjadi" bila labelnya
   mengandung kata kunci one-off (pelepasan, pemeriksaan pajak, tahun sebelumnya, dsb.).
"""
import logging
import re

log = logging.getLogger(__name__)

NUM_RE = re.compile(r"^\(?-?\d{1,3}(,\d{3})*(\.\d+)?\)?$|^-$")
NOTE_REF = re.compile(r"^(\d{1,2}[a-z]{0,3}[,.]?)+$")          # nomor catatan (mis. 17, 35b) di antara label dan angka

TOPICS = {
    "tax": {"title": ("PERPAJAKAN", "TAXATION", "PAJAK PENGHASILAN", "INCOME TAX"),
            "must": ("tarif pajak", "tax rate", "applicable tax")},
    "other_income": {"title": ("PENDAPATAN USAHA LAINNYA", "OTHER OPERATING INCOME", "PENDAPATAN LAIN-LAIN",
                               "OTHER INCOME", "PENDAPATAN OPERASIONAL LAINNYA"), "must": ()},
    "ga": {"title": ("BEBAN UMUM DAN ADMINISTRASI", "GENERAL AND ADMINISTRATIVE EXPENSES"), "must": ()},
    "selling": {"title": ("BEBAN PENJUALAN", "SELLING EXPENSES"), "must": ()},
    "opex": {"title": ("BEBAN USAHA", "OPERATING EXPENSES", "BEBAN OPERASIONAL LAINNYA",
                       "OTHER OPERATING EXPENSES"), "must": ()},
    "personnel": {"title": ("BEBAN TENAGA KERJA", "PERSONNEL EXPENSES", "SALARIES AND EMPLOYEE BENEFITS"), "must": ()},
    "cogs": {"title": ("BEBAN POKOK PENDAPATAN", "BEBAN POKOK PENJUALAN", "COST OF REVENUE", "COST OF GOODS SOLD"),
             "must": ()},
    "finance": {"title": ("BEBAN KEUANGAN", "FINANCE COSTS"), "must": ()},
    "provision": {"title": ("BEBAN CADANGAN KERUGIAN", "PROVISION FOR IMPAIRMENT", "ALLOWANCE FOR IMPAIRMENT LOSSES"),
                  "must": ()},
}
TARGET_KW = {
    "tax": ("tax benefit", "tax expense", "income tax expense"), "other_income": ("other operating income", "other income", "fee", "other revenue"),
    "ga": ("general and administrative", "general & administrative"), "selling": ("selling", "distribution"),
    "opex": ("operating expenses (total)", "other operating expense"), "personnel": ("personnel", "salar", "employee"),
    "cogs": ("cost of",), "finance": ("finance cost", "finance expense", "interest and finance", "interest expense"),
    "provision": ("provision (total)",),
}
STATEMENT_PAGE = ("LAPORAN LABA RUGI", "STATEMENTS OF PROFIT", "STATEMENT OF PROFIT", "LAPORAN POSISI KEUANGAN",
                  "STATEMENTS OF FINANCIAL POSITION", "LAPORAN ARUS KAS", "STATEMENTS OF CASH FLOWS",
                  "LAPORAN PERUBAHAN EKUITAS")
TOTAL_RE = re.compile(r"^(total|jumlah|sub-?total)\b", re.I)
ONE_OFF = ("pelepasan", "disposal", "penjualan entitas", "penjualan investasi", "pemeriksaan pajak",
           "tax audit", "tax assessment", "ketetapan pajak", "tahun sebelumnya", "prior year", "amnesti",
           "penghapusan", "write-off", "write off", "impairment of goodwill", "penurunan nilai goodwill",
           "restrukturisasi", "restructuring", "selisih kurs", "foreign exchange", "keuntungan atas penjualan",
           "gain on sale", "kerugian atas penjualan", "loss on sale", "litigasi", "litigation", "denda", "penalt")
SKIP_LABEL = re.compile(r"^(catatan|notes?|\d{4}|30 juni|30 september|31 maret|31 desember|june|september|march|"
                        r"december|dinyatakan|expressed|kecuali|unless|lampiran|schedule|the original)", re.I)


def _to_num(t: str) -> float:
    if t == "-":
        return 0.0
    neg = t.startswith("(")
    v = float(t.strip("()").replace(",", ""))
    return -v if neg else v


def _lines(words, tol=2.5):
    lines = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        if lines and abs(lines[-1]["top"] - w["top"]) <= tol:
            lines[-1]["words"].append(w)
        else:
            lines.append({"top": w["top"], "words": [w]})
    for ln in lines:
        ln["words"].sort(key=lambda w: w["x0"])
    return lines


HEAD_RE = re.compile(r"^\d{1,2}[a-z]?\.\s+[A-Z][A-Z ,&/()-]{5,}")


def _rows(page, min_top=0.0):
    """Baris tabel: (label_id, label_en, cur, prior, is_header). Label terpotong digabung ke baris angka.
    Hanya baris di bawah judul catatan (min_top) dan berhenti di judul catatan berikutnya."""
    width = page.width
    out, carry_id, carry_en = [], [], []
    for ln in _lines(page.extract_words(x_tolerance=1.2, keep_blank_chars=False, use_text_flow=False)):
        if ln["top"] <= min_top + 1:
            continue
        ws = ln["words"]
        if HEAD_RE.match(" ".join(w["text"] for w in ws)):
            break
        nums = [w for w in ws if NUM_RE.match(w["text"]) and width * 0.30 < w["x0"] < width * 0.80]
        if len(nums) >= 2:
            x_first, x_last = nums[0]["x0"], nums[-1]["x1"]
            left = [w["text"] for w in ws if w["x1"] <= x_first and not NOTE_REF.match(w["text"])]
            right = [w["text"] for w in ws if w["x0"] >= x_last]
            if carry_id and left and left[0][:1].isupper() and carry_id[0][:1].isupper():
                # baris tanpa angka yang diikuti label baru berhuruf kapital = judul kelompok, bukan potongan label
                out.append({"id": " ".join(carry_id).rstrip(":"), "en": " ".join(carry_en).rstrip(":"),
                            "cur": None, "prior": None, "header": True})
                carry_id, carry_en = [], []
            lab_id = " ".join(carry_id + left).strip()
            lab_en = " ".join(carry_en + right).strip()
            carry_id, carry_en = [], []
            out.append({"id": lab_id, "en": lab_en, "cur": _to_num(nums[-2]["text"]),
                        "prior": _to_num(nums[-1]["text"]), "header": False})
        else:
            left = [w["text"] for w in ws if w["x1"] <= width * 0.5]
            right = [w["text"] for w in ws if w["x0"] >= width * 0.5]
            txt = " ".join(left)
            if not txt or SKIP_LABEL.match(txt) or txt.isupper():
                carry_id, carry_en = [], []
                continue
            if txt.endswith(":") or (carry_id and len(carry_id) > 8):
                out.append({"id": txt.rstrip(":"), "en": " ".join(right).rstrip(":"), "cur": None, "prior": None,
                            "header": True})
                carry_id, carry_en = [], []
            else:
                carry_id += left
                carry_en += right
    return out


def _match(v, targets, tol=0.005):
    for name, t in targets.items():
        if t and v is not None and abs(abs(v) - abs(t)) <= tol * abs(t):
            return name
    return None


def _groups(rows):
    """Deteksi subtotal: baris yang nilainya = jumlah baris-baris sebelumnya sejak subtotal terakhir."""
    groups, start, header = [], 0, None
    for i, r in enumerate(rows):
        if r["header"]:
            if i == start:
                header = r
                start = i + 1
            continue
        items = [x for x in rows[start:i] if not x["header"]]
        if len(items) >= 2:
            s = sum(x["cur"] for x in items)
            if abs(s - r["cur"]) <= max(1.0, 0.002 * abs(r["cur"])):
                hid = header["id"] if header else (r["id"] or items[0]["id"])
                hen = header["en"] if header else (r["en"] or items[0]["en"])
                groups.append({"id": hid, "en": hen, "cur": r["cur"], "prior": r["prior"], "items": items})
                start, header = i + 1, None
    return groups


def read_notes(pdf_path, targets: dict, factor: float, max_pages: int = 220) -> list[dict]:
    """targets: {nama_pos: nilai Excel dalam satuan laporan (sebelum dikali faktor)}.
    Mengembalikan daftar catatan tervalidasi: {topic, matched, items[], groups[]} dengan nilai sudah dikali faktor."""
    import pdfplumber
    found, seen = [], set()
    try:
        pdf = pdfplumber.open(str(pdf_path))
    except Exception as e:  # pragma: no cover
        log.warning("PDF catatan tidak bisa dibuka: %s", e)
        return []
    with pdf:
        for i, page in enumerate(pdf.pages[:max_pages]):
            try:
                text = page.extract_text() or ""
            except Exception:
                continue
            up = text.upper()
            if any(h in up[:400] for h in STATEMENT_PAGE) and "CATATAN" not in up[:600] and "NOTES TO" not in up[:600]:
                continue
            for topic, spec in TOPICS.items():
                if topic in seen:
                    continue
                if not any(re.search(r"(^|\n)\s*\d{1,2}[a-z]?\.\s*" + re.escape(t) + r"\b", up) for t in spec["title"]):
                    continue
                if spec["must"] and not any(m in text.lower() for m in spec["must"]):
                    continue
                tg = {k: v for k, v in targets.items() if any(w in k.lower() for w in TARGET_KW[topic])}
                if not tg:
                    continue
                top = 0.0
                for t in spec["title"]:
                    hits = page.search(r"\d{1,2}[a-z]?\.\s*" + re.escape(t), regex=True, case=False)
                    if hits:
                        top = hits[0]["top"]
                        break
                rows = _rows(page, top)
                if i + 1 < len(pdf.pages):                         # tabel bisa berlanjut ke halaman berikutnya
                    try:
                        rows += _rows(pdf.pages[i + 1], 60)
                    except Exception:
                        pass
                cands = [k for k, r in enumerate(rows) if not r["header"] and _match(r["cur"], tg)]
                best = None
                for k in cands:
                    st = k - 1
                    while st >= 0 and not (not rows[st]["header"] and TOTAL_RE.match(rows[st]["id"] or "")
                                           and st != k):
                        st -= 1
                    block = rows[st + 1:k]
                    items = [dict(r, cur=r["cur"] * factor, prior=r["prior"] * factor) for r in block
                             if not r["header"] and r["id"]]
                    if topic == "tax":
                        items = _tax_items(items, targets)
                    if items and (best is None or len(items) > len(best[1])):
                        best = (k, items, block)
                if not best:
                    continue
                k, items, block = best
                total = rows[k]
                groups = [dict(g, cur=g["cur"] * factor, prior=g["prior"] * factor,
                               items=[dict(x, cur=x["cur"] * factor, prior=x["prior"] * factor) for x in g["items"]])
                          for g in _groups(block + [total])]
                found.append({"topic": topic, "matched": _match(total["cur"], tg), "page": i + 1,
                              "total": {"cur": total["cur"] * factor, "prior": total["prior"] * factor},
                              "items": items, "groups": groups})
                seen.add(topic)
    return found


def _tax_items(items, targets):
    """Rekonsiliasi pajak: ambil baris setelah 'pajak dihitung dengan tarif berlaku' (pos penjelas)."""
    start = None
    for k, r in enumerate(items):
        low = (r["id"] + " " + r["en"]).lower()
        if ("tarif" in low or "tax rate" in low or "statutory" in low) and ("dihitung" in low or "calculated" in low
                                                                             or "theoretical" in low or "beban pajak" in low):
            start = k
    if start is None:
        return []
    base = items[start]
    out = [dict(base, role="theoretical")] + [dict(r, role="reconciling") for r in items[start + 1:]]
    return out


NOT_ONE_OFF = ("surat berharga", "marketable securities", "securities", "aset keuangan", "financial assets",
               "piutang", "receivable", "pembiayaan", "financing", "kredit", "loans")


def is_one_off(label: str) -> bool:
    low = label.lower()
    return any(w in low for w in ONE_OFF) and not any(w in low for w in NOT_ONE_OFF)


def drivers(note: dict, top: int = 4, min_share: float = 0.12) -> list[dict]:
    """Pos dengan perubahan terbesar dalam satu catatan (yang menjelaskan >= min_share dari perubahan total)."""
    items = [x for x in note["items"] if x.get("role") != "theoretical"]
    # hindari subtotal: buang item yang sama dengan subtotal grup
    sub = {round(g["cur"]) for g in note.get("groups", [])}
    items = [x for x in items if round(x["cur"]) not in sub or x.get("role") == "reconciling"]
    tot_delta = note["total"]["cur"] - note["total"]["prior"]
    gross = sum(abs(x["cur"] - x["prior"]) for x in items) or 1
    ranked = sorted(items, key=lambda x: -abs(x["cur"] - x["prior"]))
    out = []
    for x in ranked[:top]:
        d = x["cur"] - x["prior"]
        if abs(d) / gross < min_share and out:
            break
        out.append({"label_id": _clean(x["id"]), "label_en": _clean(x["en"]), "cur": x["cur"], "prior": x["prior"],
                    "delta": d, "one_off": is_one_off(x["id"] + " " + x["en"]),
                    "share_of_change": None if not tot_delta else d / tot_delta})
    return out


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip(" -:")
    s = re.sub(r"\s*\((Catatan|Note|Notes)\s*[\d\w,\s]*\)?\s*$", "", s)
    s = re.sub(r"\s*\((Catatan|Note|Notes)\s*[\d\w]+\)", "", s)
    return s


def cash_flow_drivers(cf_lines: list[dict], section_total_cur: float, top: int = 2) -> list[dict]:
    """Baris arus kas investasi/pendanaan dengan nilai besar (mis. hasil penjualan entitas)."""
    if not cf_lines:
        return []
    ranked = sorted(cf_lines, key=lambda r: -abs((r["cur"] or 0) - (r["prior"] or 0)))
    out = []
    for r in ranked[:top]:
        d = (r["cur"] or 0) - (r["prior"] or 0)
        if not d or (section_total_cur and abs(d) < 0.25 * abs(section_total_cur)):
            continue
        out.append({"label_id": _clean(r["id"]), "label_en": _clean(r["en"]), "cur": r["cur"], "prior": r["prior"],
                    "delta": d, "one_off": is_one_off(r["id"] + " " + r["en"])})
    return out
