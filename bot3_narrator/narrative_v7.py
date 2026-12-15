"""Narasi format v7 (disepakati Des 2026): Highlight -> paragraf narasi tanpa sub-judul -> [katalis] ->
Hal yang perlu diperhatikan.

Aturan penulisan angka:
- Highlight & kalimat pertama tiap paragraf: "[Pos] mengalami kenaikan/penurunan sebesar X% YoY menjadi [nilai] di [periode]".
- Kalimat berikutnya ringkas, persentase dalam kurung bertanda: (+8,0%) / (-6,9%) / (+430 bps).
- Margin: "dari X% di 9M25 menjadi Y% di 9M26". Tanpa angka periode pembanding dalam kurung.
- Setiap naik/turun dijelaskan penyebabnya bila buktinya ada (komponen tabel atau catatan laporan keuangan).
  Penyebab dari luar laporan (harga, volume) TIDAK ditebak.
Semua angka lewat Facts (fact registry) sehingga lolos pemeriksa angka.
"""
from bot3_narrator.facts import NM

FLAT = 0.01


def _say(fn):
    try:
        return fn()
    except (NM, TypeError, ZeroDivisionError, KeyError):
        return None


def soft_lower(label: str) -> str:
    words = [w for w in label.split() if w[:1].isalpha() and len(w) > 3]
    if len(words) > 1 and all(w[:1].isupper() for w in words):
        return label
    return label[:1].lower() + label[1:]


def short_label(label: str) -> str:
    """Label catatan yang terlalu panjang dipotong di kata sambung pertama."""
    import re
    label = re.sub(r"^(penerimaan|pembayaran|pencairan)\s+(dari|hasil|atas)?\s*", "", label, flags=re.I)
    if len(label) > 40:
        k = label.find(" dan ", 12)
        if k > 0:
            label = label[:k]
    return label


def dbps(a, b):
    """Selisih margin dari angka yang DITAMPILKAN (1 desimal), agar sama dengan tabel."""
    return (round(b * 100, 1) - round(a * 100, 1)) / 100


class V7:
    def __init__(self, c, wl=None):
        self.c, self.F, self.m, self.t = c, c.F, c.m, c.t
        self.p = c.p
        self.bank = self.t["template"].startswith("bank")
        self.fin = self.t["template"] == "financing"            # multifinance (G2)
        self.sharia = self.t["template"] == "bank_sharia"
        self.L, self.Lpy = c.L, c.Lpy
        self.q, self.qprev = self.p.q_label, self.p.prev().q_label
        self.view = self.t.get("view") or {"rows": []}
        self.ev = self.t.get("evidence") or {}
        self.seasonal = bool((wl or {}).get("musiman"))
        self.q_ok = bool(self.view.get("q_available")) and self.p.idx > 0
        self.watch = []

    # -------------------------------------------------------------- helper angka
    def v(self, k, i=1):
        return self.c.v(k, i)

    def g(self, k, i=0):
        return self.c.g(k, i)

    def paren(self, g):
        if g is None:
            return ""
        if g >= 1:
            return " (lebih dari dua kali lipat)"
        return f" ({self.F.pct(g, signed=True)})"

    def full(self, label, key, gi=0, i=1, per=None, suffix="YoY"):
        """'[label] mengalami kenaikan sebesar X% YoY menjadi [nilai] di [periode]'."""
        F, per = self.F, per or self.L
        v, g = self.v(key, i), self.g(key, gi)
        if v is None:
            raise NM()
        if v < 0:
            return f"{label} mencatat rugi {F.money(v, (key, i))} di {per}"
        if g is None:
            return f"{label} tercatat {F.money(v, (key, i))} di {per}"
        if abs(g) < FLAT:
            return f"{label} relatif stabil di {F.money(v, (key, i))} di {per}"
        if g >= 1:
            return f"{label} mengalami kenaikan lebih dari dua kali lipat {suffix} menjadi {F.money(v, (key, i))} di {per}"
        word = "kenaikan" if g > 0 else "penurunan"
        return f"{label} mengalami {word} sebesar {F.pct(g)} {suffix} menjadi {F.money(v, (key, i))} di {per}"

    def short(self, label, key, gi=0, i=1):
        """'[label] naik menjadi [nilai] (+x%)'."""
        F = self.F
        v, g = self.v(key, i), self.g(key, gi)
        if v is None or g is None:
            raise NM()
        verb = "relatif stabil di" if abs(g) < FLAT else ("naik menjadi" if g > 0 else "turun menjadi")
        return f"{label} {verb} {F.money(v, (key, i))}{self.paren(g)}"

    def margin(self, label, key, i0=0, i1=1, l0=None, l1=None):
        F = self.F
        a, b = self.v(key, i0), self.v(key, i1)
        if a is None or b is None:
            raise NM()
        l0, l1 = l0 or self.Lpy, l1 or self.L
        verb = "meningkat" if b > a else "menurun" if b < a else "tetap"
        return f"{label} {verb} dari {F.level(a, (key, i0))} di {l0} menjadi {F.level(b, (key, i1))} di {l1}"

    def vrows(self, prefix=None, parent=None):
        return [r for r in self.view["rows"] if r["kind"] != "sec" and (prefix is None or r.get("prefix") == prefix)
                and (parent is None or r.get("parent") == parent)]

    def vrow(self, key):
        return next((r for r in self.view["rows"] if r.get("key") == key), None)

    def comp_phrase(self, r, rel=False):
        """Komponen dari model tampilan: 'penjualan batubara (yang) naik menjadi USDx (+8,0%)'."""
        F = self.F
        b, g = r["vals"][1], r["growth"][0]
        name = self.name(r) + (" yang" if rel else "")
        if g == "new":
            return f"{name} mulai menyumbang {F.money(b, how='component')}"
        if b is None or not isinstance(g, (int, float)):
            raise NM()
        verb = "naik menjadi" if g > 0 else "turun menjadi"
        return f"{name} {verb} {F.money(b, how='component')}{self.paren(g)}"

    def name(self, r):
        lb = r.get("label") or r["label_en"]
        if lb.lower().startswith(("lainnya", "others")):
            return "pos lain-lain"
        return soft_lower(lb)

    def ev_phrase(self, d, unit_sign=1):
        """Penyebab dari catatan laporan keuangan."""
        F = self.F
        name = soft_lower(short_label(d["label_id"] or d["label_en"]))
        if not d.get("prior"):
            return f"{name} sebesar {F.money(d['cur'], how='note')}"
        g = d["cur"] / d["prior"] - 1 if d["prior"] else None
        if g is not None and d["prior"] > 0 and d["cur"] > 0:
            if g >= 1:
                return f"{name} ({F.money(d['cur'], how='note')}, dari {F.money(d['prior'], how='note')})"
            return f"{name}{self.paren(g)}"
        return f"{name} ({F.money(d['cur'], how='note')})"

    # -------------------------------------------------------------- judul
    def title(self):
        tk = self.c.s["ticker"]
        g, n1, n0 = self.g("net_profit"), self.v("net_profit"), self.v("net_profit", 0)
        F = self.F
        if n1 is not None and n0 is not None and (n1 < 0) != (n0 < 0):
            a = f"Berbalik {'Laba' if n1 > 0 else 'Rugi'}"
        elif g is None:
            a = "Kinerja Periode Berjalan"
        elif abs(g) < FLAT:
            a = "Laba Bersih Relatif Stabil"
        else:
            a = f"Laba Bersih {'Naik' if g > 0 else 'Turun'} {F.pct(g)}"
        b = None
        tax = self.ev.get("tax") or {}
        if not self.bank:
            gm, gm0 = self.v("r_gross_profit"), self.v("r_gross_profit", 0)
            if tax.get("oneoff_tax") and (self.g("tax") or 0) > 0.15:
                b = "Margin Melebar meski Ada Pajak Sekali Terjadi" if gm and gm0 and gm - gm0 >= 0.01 else \
                    "Tertahan Pajak Sekali Terjadi"
            elif gm is not None and gm0 is not None and abs(gm - gm0) >= 0.01:
                b = "Margin Melebar" if gm > gm0 else "Margin Menyempit"
        else:
            if (self.g("provision") or 0) < -0.05 and (self.g("noncore_income") or 0) > 0.15:
                b = "Ditopang Pendapatan Lain dan Beban Pencadangan yang Lebih Rendah"
            elif (self.g("provision") or 0) < -0.05:
                b = "Ditopang Beban Pencadangan yang Lebih Rendah"
            elif (self.g("noncore_income") or 0) > 0.15:
                b = "Ditopang Pendapatan di Luar Bisnis Inti"
            elif (self.g("opex") or 0) > (self.g("total_op_income") or 0) + 0.05:
                b = "Tertekan Kenaikan Biaya Operasional"
        return f"{tk} {self.L}: {a}" + (f", {b}" if b else "")

    # -------------------------------------------------------------- highlight
    def highlights(self):
        F, out = self.F, []
        np_lbl = "Laba bersih"
        if not self.bank:
            drivers = [r for r in self.vrows("rev_seg") if r.get("hl") and self.name(r) != "pos lain-lain"]
            why = ""
            if drivers:
                parts = [("mulai masuknya pendapatan dari " if r["growth"][0] == "new" else "") + self.name(r)
                         for r in drivers[:2]]
                why = ", didorong " + " dan ".join(parts)
            out.append(_say(lambda: self.full("Pendapatan", "revenue") + why + "."))
            gm_why = ""
            gc, gr = self.g("cogs"), self.g("revenue")
            if gc is not None and gr is not None:
                if gc < gr - 0.02:
                    gm_why = " karena beban pokok tumbuh jauh lebih lambat daripada pendapatan" if gc < gr - 0.05 else \
                        " karena beban pokok tumbuh lebih lambat daripada pendapatan"
                elif gc > gr + 0.02:
                    gm_why = " karena beban pokok tumbuh lebih cepat daripada pendapatan"
            out.append(_say(lambda: self.margin("Margin laba kotor", "r_gross_profit") + gm_why + "."))
            sp = self.spike_line()
            if sp:
                out.append(sp)
        else:
            out.append(_say(lambda: self.full(np_lbl, "net_profit") + "."))
            nii_lbl = "Pendapatan margin dan bagi hasil bersih" if self.sharia else "Pendapatan bunga bersih"
            out.append(_say(lambda: self.full(nii_lbl, "nii") + "."))
            oi = self.ev.get("other_income", {}).get("drivers") or []
            why = (", didorong " + " dan ".join(soft_lower(short_label(d["label_id"])) for d in oi[:2])) if oi else ""
            out.append(_say(lambda: self.full("Pendapatan operasional lain", "noncore_income") + why + "."))
            out.append(_say(lambda: self.full("Beban pencadangan", "provision") + "."))
            cir_why = ""
            go, gi = self.g("opex"), self.g("total_op_income")
            if go is not None and gi is not None and go > gi + 0.02:
                ga = self.ev.get("ga", {}).get("drivers") or []
                cir_why = (" karena beban " + " dan ".join(soft_lower(short_label(d["label_id"])).replace("beban ", "") for d in ga[:2]) + " naik") if ga \
                    else " karena biaya operasional tumbuh lebih cepat daripada pendapatan"
            out.append(_say(lambda: self.margin("Rasio biaya terhadap pendapatan (CIR)", "r_cir") + cir_why + "."))
        if not self.bank:
            out.append(_say(lambda: self.full(np_lbl, "net_profit") + "."))
        if self.q_ok and not self.seasonal:
            out.append(_say(lambda: self.full("Laba bersih kuartalan", "net_profit", gi=1, i=4, per=self.q,
                                              suffix="QoQ") + "."))
        out = [x for x in out if x][:5]
        return "**Highlight**\n" + "\n".join("• " + x for x in out) if out else None

    def spike_line(self):
        """Pos beban/non-operasi yang melonjak (blok hijau) + penyebab dari catatan bila ada."""
        F = self.F
        tax = self.ev.get("tax") or {}
        r = self.vrow("tax")
        if r and r.get("hl") and isinstance(r["growth"][0], float):
            why = ""
            d = [x for x in tax.get("drivers", []) if x["one_off"]]
            if d:
                why = f", terutama karena {soft_lower(d[0]['label_id'])} sebesar {F.money(d[0]['cur'], how='note')}"
            etr = _say(lambda: f", sehingga tarif pajak efektif "
                               f"{'naik' if self.v('r_etr') > self.v('r_etr', 0) else 'turun'} dari "
                               f"{F.level(self.v('r_etr', 0), ('r_etr', 0))} menjadi {F.level(self.v('r_etr'), ('r_etr', 1))}") or ""
            return _say(lambda: self.full("Beban pajak", "tax") + (why or etr) + ".")
        for key, lbl in (("opex", "Beban usaha"), ("non_operating", "Pos non-operasi")):
            r = self.vrow(key)
            if r and r.get("hl"):
                return _say(lambda: self.full(lbl, key) + ".")
        return None

    # -------------------------------------------------------------- paragraf
    def para_revenue(self):
        F, s = self.F, []
        if self.bank:
            lbl = "Pendapatan margin dan bagi hasil" if self.sharia else "Pendapatan bunga"
            first = _say(lambda: self.full(f"{lbl} {self.c.s['ticker']}", "core_income") + ".")
            comps = self.vrows("core_inc_comp")
        else:
            first = _say(lambda: self.full(f"Pendapatan {self.c.s['ticker']}", "revenue") + ".")
            comps = self.vrows("rev_seg")
        if not first:
            return None
        s.append(first)
        gt = self.g("core_income" if self.bank else "revenue") or 0
        moves = [r for r in comps if (r["growth"][0] == "new" or (isinstance(r["growth"][0], float)
                 and abs(r["growth"][0]) >= 0.03)) and not r["label_en"].lower().startswith("other")]
        if abs(gt) < FLAT:
            up = [r for r in moves if r["growth"][0] == "new" or r["growth"][0] > 0]
            dn = [r for r in moves if r not in up]
            a = [_say(lambda r=r: self.comp_phrase(r)) for r in up[:2]]
            b = [_say(lambda r=r: self.comp_phrase(r)) for r in dn[:2]]
            a, b = [x for x in a if x], [x for x in b if x]
            if a and b:
                s.append("Di dalamnya, " + " dan ".join(b) + ", tetapi sebagian besar tertutup oleh "
                         + " dan ".join(self.name(r) + " yang " + _say(lambda r=r: self.comp_phrase(r)).split(" ", len(self.name(r).split()))[-1]
                                        for r in up[:2]) + ".")
            elif a or b:
                s.append("Di dalamnya, " + " dan ".join(a or b) + ".")
        else:
            drv = [r for r in comps if r.get("hl")]
            ph = [x for x in (_say(lambda r=r: self.comp_phrase(r, rel=True)) for r in drv) if x]
            if ph:
                lead = "Kenaikan ini terutama berasal dari " if gt > 0 else "Penurunan ini terutama berasal dari "
                s.append(lead + ph[0] + (", ditambah " + " dan ".join(ph[1:]) if len(ph) > 1 else "") + ".")
            opp = [r for r in moves if r not in drv and isinstance(r["growth"][0], float) and (r["growth"][0] > 0) != (gt > 0)]
            ph = [x for x in (_say(lambda r=r: self.comp_phrase(r)) for r in opp[:2]) if x]
            if ph:
                s.append("Sebaliknya, " + " dan ".join(ph) + ".")
        if self.bank:
            s += self.bank_funding()
        return " ".join(s)

    def bank_funding(self):
        F, s = self.F, []
        lbl = "Bagian hasil untuk pihak ketiga" if self.sharia else "Beban bunga"
        cc = _say(lambda: self.short(lbl, "core_cost"))
        if cc:
            big = sorted([r for r in self.vrows("core_cost_comp") if isinstance(r["growth"][0], float)],
                         key=lambda r: -abs((r["vals"][1] or 0) - (r["vals"][0] or 0)))
            tail = ""
            if big and (big[0]["growth"][0] > 0) == ((self.g("core_cost") or 0) > 0):
                tail = f", terutama dari {self.name(big[0])}{self.paren(big[0]['growth'][0])}"
            s.append(cc + tail + ".")
        nii_lbl = "pendapatan margin dan bagi hasil bersih" if self.sharia else "pendapatan bunga bersih"
        n = _say(lambda: self.short(nii_lbl, "nii"))
        if n:
            s.append("Hasilnya, " + n + ".")
        return s

    def para_profit(self):
        F, s = self.F, []
        if self.bank:
            return self.para_profit_bank()
        gc, gr = self.g("cogs"), self.g("revenue")
        first = _say(lambda: self.full("Beban pokok pendapatan", "cogs") + (
            ", jauh lebih lambat daripada pendapatan" if gc is not None and gr is not None and gc < gr - 0.05 else
            ", lebih cepat daripada pendapatan" if gc is not None and gr is not None and gc > gr + 0.02 else "") + ".")
        if first:
            s.append(first)
        comps = [r for r in self.vrows("cogs_comp") if isinstance(r["growth"][0], float)]
        up = sorted([r for r in comps if r["growth"][0] > 0.03], key=lambda r: -((r["vals"][1] or 0) - (r["vals"][0] or 0)))
        dn = sorted([r for r in comps if r["growth"][0] < -0.03], key=lambda r: (r["vals"][1] or 0) - (r["vals"][0] or 0))
        if up and dn:
            s.append(f"{self.comp_phrase(up[0])[:1].upper()}{self.comp_phrase(up[0])[1:]}, tetapi sebagian besar tertutup oleh "
                     + " dan ".join(self.comp_phrase(r, rel=True) for r in dn[:2]) + ".")
        elif up:
            s.append("Kenaikan terutama dari " + " dan ".join(self.comp_phrase(r, rel=True) for r in up[:2]) + ".")
        elif dn:
            s.append("Penurunan terutama dari " + " dan ".join(self.comp_phrase(r, rel=True) for r in dn[:2]) + ".")
        gm = _say(lambda: f"margin laba kotor {'melebar' if self.v('r_gross_profit') > self.v('r_gross_profit', 0) else 'menyempit'} "
                          f"menjadi {F.level(self.v('r_gross_profit'), ('r_gross_profit', 1))} "
                          f"({F.bps(dbps(self.v('r_gross_profit', 0), self.v('r_gross_profit')))})")
        op = _say(lambda: self.short("laba operasional", "operating_profit"))
        if gm or op:
            s.append("Akibatnya, " + " dan ".join(x for x in (gm, op) if x) + ".")
        r = self.vrow("opex")
        if r and r.get("hl"):
            ev = (self.ev.get("ga") or self.ev.get("selling") or {}).get("drivers") or []
            why = (", terutama dari " + " dan ".join(self.ev_phrase(d) for d in ev[:2])) if ev else ""
            s.append(_say(lambda: self.short("Beban usaha", "opex") + why + ".") or "")
        s += self.tax_sentences()
        npl = _say(lambda: self.short("laba bersih", "net_profit"))
        if npl and not any("laba bersih" in x for x in s[-1:]):
            s.append("Pada akhirnya, " + npl + ".")
        return " ".join(x for x in s if x)

    def tax_sentences(self):
        F, s = self.F, []
        r, tax = self.vrow("tax"), self.ev.get("tax") or {}
        if not r or not r.get("hl"):
            return s
        gop, gnp = self.g("operating_profit"), self.g("net_profit")
        lead = "Kenaikan ini tidak seluruhnya sampai ke laba bersih karena " if (gop or 0) > (gnp or 0) + 0.03 else ""
        base = _say(lambda: self.short("beban pajak", "tax"))
        if not base:
            return s
        s.append((lead + base) if lead else (base[:1].upper() + base[1:]) + ".")
        if lead:
            s[-1] += "."
        d = tax.get("drivers") or []
        if d:
            ph = [f"{soft_lower(x['label_id'])} ({F.money(x['cur'], how='note')})" for x in d[:2]]
            s.append("Penyebab utamanya adalah " + " dan ".join(ph) + ".")
        if tax.get("etr_ex_oneoff") is not None and self.v("r_etr", 0) is not None:
            ex, e0 = tax["etr_ex_oneoff"], self.v("r_etr", 0)
            close = abs(ex - e0) <= 0.02
            s.append(f"Tanpa pos sekali terjadi tersebut, tarif pajak efektif sekitar {F.level(ex)}"
                     + (f", tidak jauh dari {F.level(e0, ('r_etr', 0))} tahun lalu" if close else "") + ".")
            self.watch.append((0, f"Beban pajak sekali terjadi tidak berulang; tanpa pos tersebut tarif pajak efektif "
                                  f"sekitar {F.level(ex)}, sehingga laba periode berikutnya berpotensi tidak lagi "
                                  f"tertekan pajak setinggi ini."))
        elif self.v("r_etr") is not None and self.v("r_etr", 0) is not None and \
                abs(self.v("r_etr") - self.v("r_etr", 0)) >= 0.02:
            self.watch.append((1, "Arah tarif pajak efektif ke depan, yang "
                                  f"{'naik' if self.v('r_etr') > self.v('r_etr', 0) else 'turun'} dari "
                                  f"{F.level(self.v('r_etr', 0), ('r_etr', 0))} menjadi {F.level(self.v('r_etr'), ('r_etr', 1))}."))
        return s

    def para_profit_bank(self):
        F, s = self.F, []
        oi = self.ev.get("other_income", {}).get("drivers") or []
        first = _say(lambda: self.full("Pendapatan operasional lain", "noncore_income"))
        if first:
            comps = [r for r in self.vrows("noncore_comp") if r.get("hl") and isinstance(r["growth"][0], float)
                     and r["growth"][0] > 0]
            if comps:
                first += ", didorong " + " dan ".join(self.comp_phrase(r, rel=True) for r in comps[:2])
            s.append(first + ".")
        if oi:
            ph = [self.ev_phrase(d) for d in oi[:3]]
            s.append("Rinciannya, kenaikan datang dari " + (", ".join(ph[:-1]) + ", dan " + ph[-1] if len(ph) > 2
                                                             else " dan ".join(ph)) + ".")
        pv = _say(lambda: self.short("beban pencadangan", "provision"))
        if pv:
            pe = self.ev.get("provision", {}).get("drivers") or []
            why = (", terutama dari pencadangan " + " dan ".join(soft_lower(d["label_id"]) for d in pe[:2])) if pe else ""
            s.append(pv[:1].upper() + pv[1:] + why + ".")
        ox = _say(lambda: self.short("beban operasional", "opex"))
        if ox:
            ga = self.ev.get("ga", {}).get("drivers") or []
            why = (", terutama dari " + " dan ".join(self.ev_phrase(d) for d in ga[:2])) if ga else ""
            cir = _say(lambda: f", sehingga CIR {'naik' if self.v('r_cir') > self.v('r_cir', 0) else 'turun'} menjadi "
                               f"{F.level(self.v('r_cir'), ('r_cir', 1))} ({F.bps(dbps(self.v('r_cir', 0), self.v('r_cir')))})") or ""
            s.append("Di sisi lain, " + ox + why + cir + ".")
        npl = _say(lambda: self.short("laba bersih", "net_profit"))
        if npl:
            s.append(npl[:1].upper() + npl[1:] + ".")
        return " ".join(s)

    def para_latest(self):
        F, s = self.F, []
        if self.q_ok:
            first = _say(lambda: self.full("Laba bersih kuartalan", "net_profit", gi=1, i=4, per=self.q, suffix="QoQ") + ".")
            if first:
                s.append(first)
                if not self.bank:
                    rv = _say(lambda: self.short("Pendapatan kuartalan", "revenue", gi=1, i=4))
                    gm = _say(lambda: self.margin("Margin laba kotor kuartalan", "r_gross_profit", 3, 4, self.qprev, self.q))
                    s += [x + "." for x in (rv, gm) if x]
                else:
                    for key, lbl in (("noncore_income", "Pendapatan operasional lain"), ("provision", "beban pencadangan"),
                                     ("opex", "beban operasional")):
                        r = self.vrow(key)
                        g1 = r["growth"][1] if r else None
                        if isinstance(g1, float) and abs(g1) >= 0.05:
                            s.append(_say(lambda k=key, lb=lbl: self.short(lb[:1].upper() + lb[1:], k, gi=1, i=4) + " QoQ.") or "")
                            if key == "provision" and g1 > 0.10 and (self.g("provision") or 0) < 0:
                                self.watch.append((1, f"Beban pencadangan yang mulai naik lagi di {self.q} "
                                                      f"({F.pct(g1, signed=True)} QoQ) setelah turun secara tahunan."))
                if self.seasonal:
                    s.append("Pergerakan kuartalan perlu dibaca bersama pola musiman perusahaan.")
        s += self.bank_balance() if self.bank else self.general_balance()
        return " ".join(x for x in s if x) or None

    def general_balance(self):
        F, s = self.F, []
        inv = (self.ev.get("cf_investing") or {}).get("drivers") or []
        hl_bs = [r for r in self.vrows() if r.get("why") == "bs"]
        cfi = self.vrow("cf_cfi")
        if inv and inv[0]["one_off"] and inv[0]["cur"] and inv[0]["cur"] > 0:
            d = inv[0]
            s.append(f"Perusahaan menerima {F.money(d['cur'], how='note')} dari {soft_lower(short_label(d['label_id']))}"
                     + (", sehingga arus kas investasi berbalik positif" if cfi and cfi["growth"][0] == "nm" and
                        (cfi["vals"][1] or 0) > 0 else "") + ".")
            self.watch.append((1, f"Rencana penggunaan kas dari {soft_lower(short_label(d['label_id']))} "
                                  f"({F.money(d['cur'], how='note')}), apakah untuk dividen, investasi baru, atau pelunasan utang."))
        end = self.vrow("cf_end_cash")
        if end and end["vals"][1] is not None:
            s.append(f"Kas akhir periode mencapai {F.money(end['vals'][1], how='cash')}.")
        bits = [f"{soft_lower(self.bs_id(r['key']))} {'naik' if r['growth'][0] > 0 else 'turun'} {F.pct(r['growth'][0])}"
                for r in hl_bs[:2] if isinstance(r["growth"][0], float)]
        if bits:
            s.append("Sejak akhir tahun lalu, " + " dan ".join(bits) + ".")
        cfo = self.v("r_cfo_np")
        if cfo is not None and cfo > 0:
            s.append(f"Arus kas operasi setara {F.share(cfo)} dari laba bersih.")
        return s

    def bs_id(self, key):
        return {"bs_cur_assets": "Aset lancar", "bs_noncur_assets": "Aset tidak lancar", "bs_cur_liab": "Liabilitas jangka pendek",
                "bs_noncur_liab": "Liabilitas jangka panjang", "bs_total_liab": "Total liabilitas",
                "bs_total_assets": "Total aset", "bs_equity": "Ekuitas"}.get(key, key)

    def bank_balance(self):
        F, s = self.F, []
        loans, dep = self.vrow("bs_loans"), self.vrow("bs_deposits")
        lname = "pembiayaan" if self.sharia else "kredit"
        if loans and isinstance(loans["growth"][0], float):
            t = f"Sejak akhir tahun lalu, {lname} tumbuh {F.pct(loans['growth'][0])} menjadi {F.money(loans['vals'][1], how='bs')}"
            if dep and isinstance(dep["growth"][0], float):
                rel = "lebih cepat daripada" if loans["growth"][0] > dep["growth"][0] + 0.005 else \
                    "lebih lambat daripada" if loans["growth"][0] < dep["growth"][0] - 0.005 else "sejalan dengan"
                t += f", {rel} dana pihak ketiga yang naik {F.pct(dep['growth'][0])}"
            s.append(t + ".")
        ldr, casa = self.vrow("bs_ldr"), self.vrow("bs_casa")
        bits = []
        if ldr and ldr["vals"][0] is not None and ldr["vals"][1] is not None:
            bits.append(f"{'FDR' if self.sharia else 'LDR'} {'naik' if ldr['vals'][1] > ldr['vals'][0] else 'turun'} menjadi "
                        f"{F.level(ldr['vals'][1])} ({F.bps(dbps(ldr['vals'][0], ldr['vals'][1]))})")
        if casa and casa["vals"][0] is not None and casa["vals"][1] is not None:
            bits.append(f"rasio CASA {'naik' if casa['vals'][1] > casa['vals'][0] else 'turun'} menjadi "
                        f"{F.level(casa['vals'][1])} ({F.bps(dbps(casa['vals'][0], casa['vals'][1]))})")
        if bits:
            s.append("Akibatnya, " + " dan ".join(bits) + ".")
        return s

    # -------------------------------------------------------------- hal yang perlu diperhatikan
    def watch_items(self):
        F = self.F
        if not self.bank:
            for r in self.vrows("rev_seg"):
                if r["growth"][0] == "new":
                    self.watch.append((2, f"Kontribusi segmen {self.name(r)} yang baru berjalan."))
            losers = [r for r in self.c.comps("seg_profit") if (r["vals"][1] or 0) < 0
                      and not r["label"].lower().startswith("lainnya")]
            for r in losers[:1]:
                self.watch.append((2, f"Segmen {soft_lower(r['label'])} yang masih merugi "
                                      f"{F.money(r['vals'][1], (r['key'], 1))}."))
        else:
            oi = self.ev.get("other_income", {}).get("drivers") or []
            if oi:
                top = oi[0]
                if top["one_off"]:
                    self.watch.append((0, f"Keberlanjutan {soft_lower(top['label_id'])}, yang bersifat tidak rutin."))
                else:
                    self.watch.append((1, f"Kontribusi {soft_lower(top['label_id'])} yang kini menjadi penopang utama "
                                          f"pendapatan di luar bisnis inti."))
            go, gi = self.g("opex"), self.g("total_op_income")
            if go is not None and gi is not None and go > gi + 0.05:
                self.watch.append((1, f"Beban operasional ({F.pct(go, signed=True)}) yang tumbuh jauh lebih cepat daripada "
                                      f"pendapatan operasional ({F.pct(gi, signed=True)})."))
        if not self.watch:
            gn = self.g("net_profit")
            if gn is not None:
                self.watch.append((3, "Apakah tren laba bersih berlanjut pada kuartal berikutnya."))
        items = [t for _, t in sorted(self.watch, key=lambda x: x[0])]
        items = list(dict.fromkeys(items))[:3]
        return "**Hal yang perlu diperhatikan**\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))

    def build(self):
        paras = [self.highlights(), self.para_revenue(), self.para_profit(), self.para_latest()]
        paras.append(self.watch_items())
        return self.title(), [p for p in paras if p]


def build(c, wl=None):
    return V7(c, wl).build()
