"""Narasi format v8 "poin" (disepakati Des 2026): judul -> 5-6 poin highlight -> Perlu diperhatikan -> catatan kaki.

Prinsip: bisa dibaca dalam 5 menit, satu poin satu pesan, hanya penggerak utama.
- Pola kalimat: "[Pos] naik/turun sebesar X% YoY menjadi [nilai]" (periode disebut sekali di poin pertama).
- Komponen: "... yang naik sebesar X% YoY menjadi [nilai] (kontribusi Z%)"; kontribusi = porsi dari total perubahan,
  hanya ditulis bila 0-100%. Komponen tanpa angka tahun lalu: nilai + kontribusi saja.
- Pertumbuhan > 200% ditulis "N kali lipat"; 100-200% tetap persen. Tanpa kata "hanya".
- Laba bersih memakai jembatan laba: penopang utama, lalu berapa persen yang tergerus penekan (atau sebaliknya).
- Alasan dari luar laporan keuangan (dokumen perusahaan, berita) wajib bernomor pangkat dengan sumber di catatan kaki.
Semua angka lewat Facts sehingga lolos pemeriksa angka.
"""
from bot3_narrator.facts import NM, idn
from bot3_narrator.narrative_v7 import FLAT, V7, _say, dbps, short_label, soft_lower

SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"
MIN_SHARE = 0.10          # pos jembatan laba < 10% dari total penopang/penekan tidak disebut


def sup(n: int) -> str:
    return "".join(SUP[int(d)] for d in str(n))


# kunci jembatan laba: (label, tanda dampak ke laba, jenis)
BRIDGE_GENERAL = [("gross_profit", "laba kotor", 1, "inc"), ("opex", "beban usaha", -1, "cost"),
                  ("non_operating", "pos non-operasional", 1, "inc"), ("tax", "beban pajak", -1, "cost"),
                  ("np_nci", "bagian kepentingan nonpengendali", -1, "cost")]
BRIDGE_FIN = [("revenue", "pendapatan", 1, "inc"), ("core_cost", "beban bunga dan keuangan", -1, "cost"),
              ("opex", "beban operasional", -1, "cost"), ("provision", "beban CKPN", -1, "cost"),
              ("tax", "beban pajak", -1, "cost"), ("np_nci", "bagian kepentingan nonpengendali", -1, "cost")]
BRIDGE_BANK = [("nii", None, 1, "inc"), ("noncore_income", "pendapatan operasional lain", 1, "inc"),
               ("opex", "beban operasional", -1, "cost"), ("provision", "beban pencadangan", -1, "cost"),
               ("tax", "beban pajak", -1, "cost")]


class V8(V7):
    def __init__(self, c, wl=None, refs=None):
        super().__init__(c, wl)
        self.refs = []                     # catatan kaki: [(teks sumber)]
        self.doc_facts = refs or []        # fakta dokumen pendukung (Fase 3): dict topic/text/source

    # -------------------------------------------------------------- pembentuk frasa
    def grow(self, g, suffix="YoY"):
        """'naik sebesar 9,7% YoY' / 'naik 8,2 kali lipat' / 'turun sebesar 6,0% QoQ'."""
        F = self.F
        if g is None:
            raise NM()
        if g > 2:
            return F._reg(f"naik {idn(1 + g, 1)} kali lipat", 1 + g, None, "mult", 0.05)
        return f"{'naik' if g > 0 else 'turun'} sebesar {F.pct(g)} {suffix}"

    def line(self, label, key, gi=0, i=1, per=None, suffix="YoY"):
        F = self.F
        v, g = self.v(key, i), self.g(key, gi)
        if v is None:
            raise NM()
        tail = f" di {per}" if per else ""
        if v < 0:
            return f"{label} mencatat rugi {F.money(v, (key, i))}{tail}"
        if g is None:
            return f"{label} tercatat {F.money(v, (key, i))}{tail}"
        if abs(g) < FLAT:
            return f"{label} relatif stabil di {F.money(v, (key, i))}{tail}"
        return f"{label} {self.grow(g, suffix)} menjadi {F.money(v, (key, i))}{tail}"

    def contrib(self, d, total):
        if not total or d is None:
            return ""
        c = d / total
        return f" (kontribusi {self.F.pct(c, how='contrib')})" if 0 < c <= 1 else ""

    def comp(self, r, total=None, rel=True, gi=0):
        """Komponen dari model tampilan (YoY: kolom 0-1, QoQ: kolom 2-3)."""
        F = self.F
        a, b = (r["vals"][0], r["vals"][1]) if gi == 0 else (r["vals"][2], r["vals"][3])
        g = r["growth"][gi]
        name = self.name(r)
        if b is None:
            raise NM()
        if g == "new" or not a:
            return f"{name} sebesar {F.money(b, how='component')}" + self.contrib(b, total)
        if not isinstance(g, (int, float)):
            raise NM()
        return (f"{name}{' yang' if rel else ''} {self.grow(g, 'YoY' if gi == 0 else 'QoQ')} menjadi "
                f"{F.money(b, how='component')}" + self.contrib(b - a, total))

    def ev_item(self, d, total=None):
        """Rincian dari catatan laporan keuangan."""
        F = self.F
        name = soft_lower(short_label(d["label_id"] or d["label_en"]))
        cur, pr = d["cur"], d.get("prior")
        if not pr or pr <= 0 or cur <= 0:
            return f"{name} sebesar {F.money(cur, how='note')}" + self.contrib(cur - (pr or 0), total)
        return (f"{name} yang {self.grow(cur / pr - 1)} menjadi {F.money(cur, how='note')}"
                + self.contrib(cur - pr, total))

    def doc_why(self, *topics):
        """Alasan dari dokumen pendukung (Fase 3) untuk topik tertentu, dengan nomor catatan kaki."""
        for f in self.doc_facts:
            if f.get("topic") in topics and f.get("text") and f.get("source") and not f.get("_used"):
                f["_used"] = True
                if f["source"] not in self.refs:
                    self.refs.append(f["source"])
                return f["text"].rstrip(".") + sup(self.refs.index(f["source"]) + 1)
        return None

    # -------------------------------------------------------------- jembatan laba
    def bridge(self, gi=0):
        i0, i1 = (0, 1) if gi == 0 else (3, 4)
        items = []
        for key, label, sign, kind in (BRIDGE_BANK if self.bank else BRIDGE_FIN if self.fin else BRIDGE_GENERAL):
            a, b = self.v(key, i0), self.v(key, i1)
            if a is None or b is None:
                continue
            if key == "nii":
                label = "pendapatan margin dan bagi hasil bersih" if self.sharia else "pendapatan bunga bersih"
            items.append({"key": key, "label": label, "impact": sign * (b - a), "kind": kind, "gi": gi, "i": i1})
        return items

    def b_phrase(self, it, lead=False):
        F, sfx = self.F, "YoY" if it["gi"] == 0 else "QoQ"
        key, imp = it["key"], it["impact"]
        if it["kind"] == "inc" and lead:
            return f"{it['label']} {'bertambah' if imp > 0 else 'berkurang'} {F.money(abs(imp), how='delta')}"
        if key == "provision" and imp > 0:
            return f"{it['label']} yang lebih rendah {F.money(abs(imp), how='delta')}"
        if key == "np_nci":
            return f"bagian kepentingan nonpengendali yang {'lebih kecil' if imp > 0 else 'lebih besar'}"
        g = self.g(key, it["gi"])
        if it["kind"] == "inc" and (g is None or abs(g) > 2):
            return f"{it['label']} yang {'bertambah' if imp > 0 else 'berkurang'} {F.money(abs(imp), how='delta')}"
        base = f"{it['label']} yang {self.grow(g, sfx)} menjadi {F.money(self.v(key, it['i']), (key, it['i']))}" \
            if g is not None and abs(g) >= FLAT else f"{it['label']} {F.money(abs(imp), how='delta')}"
        if key == "tax":
            one = [x for x in (self.ev.get("tax") or {}).get("drivers", []) if x["one_off"] and x["cur"] > 0]
            if one and it["gi"] == 0:
                base += f", terutama {soft_lower(short_label(one[0]['label_id']))} sebesar " \
                        f"{F.money(one[0]['cur'], how='note')} yang bersifat sekali terjadi"
            why = self.doc_why("pajak")
            if why:
                base += f" ({why})"
        return base

    def bridge_sentence(self, gi=0):
        items = self.bridge(gi)
        up = sorted([x for x in items if x["impact"] > 0], key=lambda x: -x["impact"])
        dn = sorted([x for x in items if x["impact"] < 0], key=lambda x: x["impact"])
        S, D = sum(x["impact"] for x in up), -sum(x["impact"] for x in dn)
        up = [x for x in up if x["impact"] >= MIN_SHARE * S][:2]
        dn = [x for x in dn if -x["impact"] >= MIN_SHARE * D][:2]
        D_l = -sum(x["impact"] for x in dn)          # persentase dihitung dari pos yang DISEBUT saja
        S_l = sum(x["impact"] for x in up)
        dnp = self.v("net_profit", 4 if gi else 1) - self.v("net_profit", 3 if gi else 0)
        F = self.F
        if dnp >= 0 and up:
            s = (f"Penopang utamanya {self.b_phrase(up[0])}" if len(up) > 1 or up[0]["kind"] != "inc"
                 else self.b_phrase(up[0], lead=True)[:1].upper() + self.b_phrase(up[0], lead=True)[1:])
            if len(up) > 1:
                s += f" dan {self.b_phrase(up[1])}"
            if dn and S:
                s += (f", tetapi {F.pct(min(D_l / S, 1), how='bridge')} di antaranya tergerus "
                      + " dan ".join(self.b_phrase(x) for x in dn))
            return s + "."
        if dnp < 0 and dn:
            s = "Penekan utamanya " + " dan ".join(self.b_phrase(x) for x in dn)
            if up and D:
                s += (f". Sebesar {F.pct(min(S_l / D, 1), how='bridge')} dari tekanan itu tertahan oleh "
                      + " dan ".join(self.b_phrase(x) for x in up))
            return s + "."
        return None

    # -------------------------------------------------------------- poin umum (non-bank)
    def p_revenue(self):
        r_tot = (self.v("revenue", 1) or 0) - (self.v("revenue", 0) or 0)
        s = self.line("Pendapatan", "revenue", per=self.L)
        comps = [r for r in self.vrows("rev_comp" if self.fin else "rev_seg") if self.name(r) != "pos lain-lain"
                 and r["vals"][1] is not None]
        delta = lambda r: (r["vals"][1] or 0) - (r["vals"][0] or 0)
        same = sorted([r for r in comps if delta(r) * r_tot > 0], key=lambda r: -abs(delta(r)))
        opp = sorted([r for r in comps if delta(r) * r_tot < 0 and abs(delta(r)) >= 0.1 * abs(r_tot)],
                     key=lambda r: -abs(delta(r)))
        drv = [r for r in same if r_tot and abs(delta(r)) >= 0.1 * abs(r_tot)][:2]
        if drv and abs(self.g("revenue") or 0) >= FLAT:
            ph = [x for x in (_say(lambda r=r: self.comp(r, r_tot)) for r in drv) if x]
            if ph:
                s += (", ditopang " if r_tot > 0 else ", terutama karena ") + ph[0]
                why = self.doc_why("harga", "volume", "pendapatan")
                if why:
                    s += f" seiring {why[:1].lower() + why[1:]}"
                if len(ph) > 1:
                    s += ", serta " + ph[1]
        if opp:
            ph = _say(lambda: self.comp(opp[0], None))
            if ph:
                s += f", tetapi diimbangi {ph}"
        if not drv and abs(self.g("revenue") or 0) >= FLAT:        # tanpa rincian segmen: alasan dari dokumen
            why = self.doc_why("pendapatan", "volume", "harga", "bisnis")
            if why:
                s += f", seiring {why[:1].lower() + why[1:]}"
        return s + "."

    def p_operating(self):
        """Laba operasional (dipakai bila tidak ada laba kotor, mis. telekomunikasi/jasa)."""
        if self.v("r_gross_profit") is not None and self.v("r_gross_profit", 0) is not None:
            return None
        F = self.F
        s = _say(lambda: self.line("Laba operasional", "operating_profit"))
        if not s:
            return None
        a, b = self.v("r_operating_profit", 0), self.v("r_operating_profit")
        if a is not None and b is not None and abs(dbps(a, b)) >= 0.005:
            s += (f", sehingga margin laba operasional {'membaik' if b > a else 'menyempit'} menjadi "
                  f"{F.level(b, ('r_operating_profit', 1))} ({F.bps(dbps(a, b))})")
        go, gr = self.g("opex"), self.g("revenue")
        if go is not None and gr is not None and abs(go - gr) >= 0.01:
            s += (f", karena beban usaha naik lebih cepat ({F.pct(go, signed=True)}) daripada pendapatan"
                  if go > gr else f", karena beban usaha naik lebih lambat ({F.pct(go, signed=True)}) daripada pendapatan")
        why = self.doc_why("biaya", "margin", "operasional")
        return s + (f". {why[:1].upper() + why[1:]}" if why else "") + "."

    def p_fin_cost(self):
        """Multifinance: biaya dana, beban operasional (CIR) dan CKPN dalam satu poin."""
        F = self.F
        s = _say(lambda: self.line("Beban bunga dan keuangan", "core_cost"))
        if not s:
            return None
        op = _say(lambda: self.line("beban operasional", "opex"))
        if op:
            s += f"; {op}"
        a, b = self.v("r_cir", 0), self.v("r_cir")
        if a is not None and b is not None and abs(dbps(a, b)) >= 0.005:
            s += (f", sementara rasio biaya terhadap pendapatan bersih (CIR) {'membaik' if b < a else 'memburuk'} "
                  f"menjadi {F.level(b, ('r_cir', 1))} ({F.bps(dbps(a, b))})")
        pv = _say(lambda: self.line("beban CKPN", "provision"))
        if pv:
            s += f". Selain itu, {pv}"
        why = self.doc_why("biaya_dana", "kualitas_aset", "biaya")
        return s + (f". {why[:1].upper() + why[1:]}" if why else "") + "."

    def p_cash(self):
        g = self.g("cf_cfo")
        if g is None or abs(g) < 0.05:
            return None
        return _say(lambda: self.line("Arus kas operasi", "cf_cfo")) and self.line("Arus kas operasi", "cf_cfo") + "."

    def p_business(self):
        """Satu poin perkembangan bisnis/aksi korporasi dari dokumen perusahaan (bila ada)."""
        why = self.doc_why("aksi_korporasi", "proyek", "strategi", "bisnis")
        return (why[:1].upper() + why[1:] + ".") if why else None

    def p_margin(self):
        F = self.F
        a, b = self.v("r_gross_profit", 0), self.v("r_gross_profit")
        if a is None or b is None or abs(dbps(a, b)) < 0.01:
            return None
        gc, gr = self.g("cogs"), self.g("revenue")
        s = (f"Margin laba kotor {'membaik' if b > a else 'menyempit'} menjadi {F.level(b, ('r_gross_profit', 1))} "
             f"({F.bps(dbps(a, b))})")
        if gc is not None and gr is not None:
            if gc < gr:
                s += f", karena beban pokok naik lebih lambat ({F.pct(gc, signed=True)}) daripada pendapatan" \
                    if gc > 0 else f", karena beban pokok turun ({F.pct(gc, signed=True)})"
            else:
                c_tot = (self.v("cogs", 1) or 0) - (self.v("cogs", 0) or 0)
                up = sorted([r for r in self.vrows("cogs_comp") if isinstance(r["growth"][0], float)
                             and r["growth"][0] > 0 and self.name(r) != "pos lain-lain"],
                            key=lambda r: -((r["vals"][1] or 0) - (r["vals"][0] or 0)))
                s += f", karena beban pokok naik lebih cepat ({F.pct(gc, signed=True)}) daripada pendapatan"
                if up:
                    ph = _say(lambda: self.comp(up[0], c_tot))
                    if ph:
                        s += f", terutama {ph}"
        return s + "."

    def p_profit(self):
        s = self.line("Laba bersih", "net_profit") + "."
        br = _say(lambda: self.bridge_sentence(0))
        tax = self.ev.get("tax") or {}
        if tax.get("etr_ex_oneoff") is not None:
            self.watch.append((0, "Pajak sekali terjadi tidak berulang, sehingga laba berikutnya berpotensi tidak lagi "
                                  "tertekan pajak setinggi ini."))
        return s + (" " + br if br else "")

    def p_quarter(self):
        if not self.q_ok or self.seasonal:
            return None
        s = self.line(f"Di {self.q}, laba bersih", "net_profit", gi=1, i=4, suffix="QoQ")
        br = _say(lambda: self.bridge_sentence(1))
        if not self.bank:
            rv = self.g("revenue", 1)
            if rv is not None and abs(rv) >= 0.03:
                comps = [r for r in self.vrows("rev_comp" if self.fin else "rev_seg") if isinstance(r["growth"][1], float)
                         and (r["growth"][1] > 0) == (rv > 0) and self.name(r) != "pos lain-lain"]
                comps.sort(key=lambda r: -abs((r["vals"][3] or 0) - (r["vals"][2] or 0)))
                part = _say(lambda: self.line("Pendapatan", "revenue", gi=1, i=4, suffix="QoQ"))
                if part:
                    why = self.doc_why("volume", "operasional")
                    s += f". {part}" + (f", terutama {self.comp(comps[0], (self.v('revenue', 4) or 0) - (self.v('revenue', 3) or 0), gi=1)}"
                                        if comps else "") + (f", karena {why[:1].lower() + why[1:]}" if why else "")
        return s + (". " + br if br else ".")

    def p_balance(self):
        F = self.F
        inv = (self.ev.get("cf_investing") or {}).get("drivers") or []
        if inv and inv[0]["one_off"] and inv[0]["cur"] and inv[0]["cur"] > 0:
            d = inv[0]
            end = self.vrow("cf_end_cash")
            s = f"Perusahaan menerima {F.money(d['cur'], how='note')} dari {soft_lower(short_label(d['label_id']))}"
            if end and end["vals"][1] is not None:
                s += f", sehingga kas akhir periode mencapai {F.money(end['vals'][1], how='cash')}"
            self.watch.append((1, f"Rencana penggunaan kas dari {soft_lower(short_label(d['label_id']))}."))
            return s + "."
        hl = [r for r in self.vrows() if r.get("why") == "bs" and isinstance(r["growth"][0], float)] or \
            [r for r in self.vrows() if str(r.get("key", "")).startswith("bs_") and r["fmt"] == "num"
             and isinstance(r["growth"][0], float) and abs(r["growth"][0]) >= 0.05]
        if hl:
            r = max(hl, key=lambda r: abs(r["growth"][0]))
            src = (r["key"], 1) if (self.c.m.get(r["key"]) or {}).get("vals", [None, None])[1] == r["vals"][1] else None
            return (f"{self.bs_id(r['key'])} {self.grow(r['growth'][0], 'YtD')} menjadi "
                    f"{F.money(r['vals'][1], src, how='bs')}.")
        return None

    # -------------------------------------------------------------- poin bank
    def p_bank_other(self):
        g = self.g("noncore_income")
        if g is None or abs(g) < 0.10:
            return None
        tot = (self.v("noncore_income", 1) or 0) - (self.v("noncore_income", 0) or 0)
        s = self.line("Pendapatan operasional lain", "noncore_income", per=self.L)
        oi = [d for d in (self.ev.get("other_income") or {}).get("drivers", [])
              if (d["cur"] - (d.get("prior") or 0)) * tot > 0][:2]
        ph = [x for x in (_say(lambda d=d: self.ev_item(d, tot)) for d in oi) if x]
        if not ph:
            comps = [r for r in self.vrows("noncore_comp") if r.get("hl")]
            ph = [x for x in (_say(lambda r=r: self.comp(r, tot, rel=True)) for r in comps[:2]) if x]
        if ph:
            s += ", terutama dari " + " dan ".join(ph)
        why = self.doc_why("pendapatan", "bisnis")
        return s + (f". {why}" if why else "") + "."

    def p_bank_nii(self):
        lbl = "Pendapatan margin dan bagi hasil bersih" if self.sharia else "Pendapatan bunga bersih"
        s = self.line(lbl, "nii", per=None if self.p_bank_other_used else self.L)
        gc, gi = self.g("core_cost"), self.g("core_income")
        cc = "bagian hasil untuk pihak ketiga" if self.sharia else "beban bunga"
        if gc is not None and gi is not None and gc < gi:
            s += f", karena {cc} {self.grow(gc)}"
        elif gc is not None and gi is not None and gc > gi:
            s += f", tertekan {cc} yang {self.grow(gc)}"
        why = self.doc_why("biaya_dana", "nim")
        return s + (f" ({why})" if why else "") + "."

    def p_bank_cost(self):
        F = self.F
        s = _say(lambda: self.line("Beban operasional", "opex"))
        if not s:
            return None
        ga = (self.ev.get("ga") or {}).get("drivers") or []
        if ga:
            s += ", terutama " + " dan ".join(soft_lower(short_label(d["label_id"])) for d in ga[:2])
        a, b = self.v("r_cir", 0), self.v("r_cir")
        if a is not None and b is not None and abs(dbps(a, b)) >= 0.005:
            s += f", sehingga CIR {'naik' if b > a else 'turun'} menjadi {F.level(b, ('r_cir', 1))} ({F.bps(dbps(a, b))})"
        pv = _say(lambda: self.line("beban pencadangan", "provision"))
        if pv:
            s += f". {'Sebaliknya' if (self.g('provision') or 0) < 0 < (self.g('opex') or 0) else 'Selain itu'}, {pv}"
        return s + "."

    def p_bank_loans(self):
        F = self.F
        loans, dep = self.vrow("bs_loans"), self.vrow("bs_deposits")
        if not loans or not isinstance(loans["growth"][0], float):
            return None
        lname = "Pembiayaan" if self.sharia else "Kredit"
        s = f"{lname} {self.grow(loans['growth'][0], 'YtD')} menjadi {F.money(loans['vals'][1], ('bs_loans', 1))}"
        if dep and isinstance(dep["growth"][0], float):
            rel = "lebih cepat daripada" if loans["growth"][0] > dep["growth"][0] + 0.005 else \
                "lebih lambat daripada" if loans["growth"][0] < dep["growth"][0] - 0.005 else "sejalan dengan"
            s += f", {rel} dana pihak ketiga ({F.pct(dep['growth'][0], signed=True)} YtD)"
        ldr = self.vrow("bs_ldr")
        if ldr and ldr["vals"][0] is not None and ldr["vals"][1] is not None and ldr["vals"][1] != ldr["vals"][0]:
            s += (f", sehingga {'FDR' if self.sharia else 'LDR'} {'naik' if ldr['vals'][1] > ldr['vals'][0] else 'turun'} "
                  f"menjadi {F.level(ldr['vals'][1])}")
        return s + "."

    # -------------------------------------------------------------- rakit
    def footnotes(self):
        if not self.refs:
            return None
        return "\n".join(f"{sup(i)} {src}" for i, src in enumerate(self.refs, 1))

    def build(self):
        if self.bank:
            other = _say(self.p_bank_other)
            self.p_bank_other_used = bool(other)
            pts = [other, _say(self.p_bank_nii), _say(self.p_bank_cost), _say(self.p_profit),
                   _say(self.p_quarter), _say(self.p_bank_loans)]
        else:
            pts = [_say(self.p_revenue), _say(self.p_fin_cost), _say(self.p_profit), _say(self.p_quarter),
                   _say(self.p_balance), _say(self.p_cash), _say(self.p_business)] if self.fin else \
                  [_say(self.p_revenue), _say(self.p_margin), _say(self.p_operating), _say(self.p_profit),
                   _say(self.p_quarter), _say(self.p_balance), _say(self.p_cash), _say(self.p_business)]
        pts = [p for p in pts if p][:6]
        tgt = self.doc_why("target")                 # target perusahaan dari dokumen pendukung
        if tgt:
            self.watch.append((1, f"{tgt[:1].upper() + tgt[1:]}."))
        body = "\n".join("• " + p for p in pts)
        paras = [body] if body else []
        w = self.watch_items().replace("**Hal yang perlu diperhatikan**", "**Perlu diperhatikan**")
        paras.append(w)
        fn = self.footnotes()
        if fn:
            paras.append(fn)
        return self.title(), paras


def build(c, wl=None, refs=None):
    return V8(c, wl, refs).build()
