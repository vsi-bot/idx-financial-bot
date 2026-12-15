/* Bookmarklet "Ambil Dokumen IDX" (Victoria Sekuritas).
 *
 * Dijalankan oleh ANDA di browser Anda sendiri, di halaman www.idx.co.id (lolos Cloudflare karena Anda yang membuka).
 * Tugas terpisah agar tidak bentrok (satu tugas berjalan pada satu waktu, catatan bersama):
 * - "Update rutin": emiten terdaftar; pengumuman 10 hari terakhir + laporan keuangan 2 periode terakhir.
 * - "Emiten baru": emiten yang baru masuk daftar (rebalancing); per emiten semua dokumen 5 tahun, terbaru -> terlama,
 *   baru pindah ke emiten berikutnya. Setelah lengkap, emiten pindah ke "Update rutin".
 * - "Isi mundur": sama, untuk semua emiten. Maks. 100 file per klik. Lampiran tak penting dilewati (opini auditor tetap).
 * Aturan tahun (bergeser): laporan keuangan 5 tahun; annual report & pubex 2 tahun buku terakhir; presentasi & siaran pers
 * 2 tahun terbit terakhir (tahun ini & tahun lalu). Sama dengan core/aturan_dokumen.py di bot.
 * - "Isi mundur": dokumen 5 tahun ke belakang, dari yang terbaru, maks. 50 file per klik.
 * File diunduh ke folder Download dengan nama yang dikenali Bot 1; seret ke Google Drive > Inbox.
 *
 * Keamanan: hanya mengambil dari idx.co.id, tidak menyimpan/mengirim kunci atau data pribadi, tidak mengirim apa pun
 * ke server lain. Catatan file yang sudah diambil disimpan di browser ini (localStorage idx.co.id).
 * Dibangun menjadi bookmark oleh tools/bookmarklet/build.py (watchlist disisipkan di __WATCHLIST__).
 */
(async () => {
  const DEFAULT_WL = "__WATCHLIST__".split(" ").filter(Boolean);
  const DEFAULT_NEW = "__BARU__".split(" ").filter(Boolean);    // emiten yang baru masuk watchlist (narasi_mulai terisi)
  // aturan tahun (bergeser): annual report & pubex tahun buku >= tahun ini - 2; presentasi & siaran pers terbit >= tahun ini - 1
  const THIS_YEAR = new Date().getFullYear(), MIN_FY = THIS_YEAR - 2, MIN_PUB = THIS_YEAR - 1;
  const BACKFILL_YEARS = 5, NEW_DAYS = 10, MAX_FILES = 100, MAX_CALLS = 150, ARCHIVE_DAYS = 180;
  const KINDS = [
    ["annual_report", /laporan tahunan|annual report/i, "Annual Report"],
    ["pubex", /public expose|paparan publik|pubex/i, "Public Expose"],
    ["presentasi", /presentasi|presentation|investor (update|day|meeting|summit)|analyst (meeting|briefing)|earnings call|company update/i, "Presentation"],
    ["siaran_pers", /siaran pers|press release/i, "Press Release"],
  ];
  const SKIP = /rencana|pemberitahuan rencana|jadwal|undangan|ralat jadwal/i;
  // laporan keberlanjutan (sustainability report) & lampirannya tidak diambil
  const SR = /keberlanjutan|berkelanjutan|sustainab|\bESG\b|\bSR[ _-]?20\d\d/i;
  const AR_TITLE = /laporan tahunan|annual report/i;
  // lampiran yang tidak perlu (surat pengantar, checklist, pernyataan, versi publikasi ringkas, dsb.)
  const JUNK = /surat|cover|pengantar|check ?list|tanda terima|bukti|ralat|pernyataan|\bSPD\b|publikasi|DIR\.|^\d+[._]\d|undangan|kuasa|formulir/i;
  // lampiran penting yang tetap diambil walau bukan file utama: opini/laporan auditor independen
  const AUDIT = /auditor|opini|pendapat|independen|independent/i;
  const STORE = "vsiIdxBookmarklet_v1";

  if (!/(^|\.)idx\.co\.id$/.test(location.hostname)) {
    alert("Buka https://www.idx.co.id dulu, lalu klik bookmark ini lagi.");
    return;
  }
  if (document.getElementById("vsi-idx")) return;

  // ------------------------------------------------------------------ catatan (di browser ini saja)
  const load = () => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch (e) { return {}; } };
  const db = Object.assign({ files: {}, tasks: {}, names: {} }, load());
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(db)); } catch (e) { log("⚠️ Catatan tidak tersimpan: " + e.message); } };
  // daftar emiten: bisa diganti dari panel (tempel kolom kode saham dari Excel); disimpan di browser ini
  let WL = Array.isArray(db.wl) && db.wl.length ? db.wl : DEFAULT_WL;
  if (!Array.isArray(db.baru)) db.baru = DEFAULT_NEW.filter(t => WL.includes(t));   // antrean "Emiten baru"
  // perbaikan v6: versi lama menandai laporan keuangan "selesai" sebelum Excel-nya benar-benar terunduh
  let repaired = 0;
  if (!db.repairExcel) {
    const roman = { tw1: "I", tw2: "II", tw3: "III", audit: "(IV|Tahunan|Annual|FY|Audit)" };
    const got = Object.keys(db.names).concat(Object.keys(db.files).map(u => { try { return decodeURIComponent(u); } catch (e) { return u; } }));
    for (const k of Object.keys(db.tasks)) {
      const m = k.match(/^fs\|([A-Z]{4})\|(\d{4})-(tw[123]|audit)$/);
      if (!m || (db.syncKeys || {})[k]) continue;
      const re = new RegExp("FinancialStatement-" + m[2] + "-" + roman[m[3]] + "-" + m[1] + "\\.xlsx", "i");
      if (!got.some(x => re.test(x))) { delete db.tasks[k]; repaired++; }
    }
    db.repairExcel = Date.now(); save();
  }
  const routine = () => WL.filter(t => !db.baru.includes(t));
  const HEADERS = ["KODE", "CODE", "NAMA", "NAME", "EFEK", "LIST", "DATA"];   // judul kolom Excel, bukan kode saham
  const parseCodes = text => [...new Set(String(text).toUpperCase().split(/[^A-Z0-9]+/).filter(t => /^[A-Z]{4}$/.test(t) && !HEADERS.includes(t)))];

  // ------------------------------------------------------------------ tampilan
  const box = document.createElement("div");
  box.id = "vsi-idx";
  box.style.cssText = "position:fixed;top:12px;right:12px;z-index:2147483647;width:380px;max-height:80vh;display:flex;" +
    "flex-direction:column;background:#fff;color:#111;border:1px solid #c00000;border-radius:8px;" +
    "box-shadow:0 6px 24px rgba(0,0,0,.25);font:13px/1.45 system-ui,sans-serif";
  box.innerHTML =
    '<div style="background:#c00000;color:#fff;padding:8px 10px;border-radius:7px 7px 0 0;display:flex;justify-content:space-between">' +
    '<b>Ambil Dokumen IDX</b><span id="vsi-x" style="cursor:pointer">✕</span></div>' +
    '<div style="padding:8px 10px;display:flex;gap:6px;flex-wrap:wrap">' +
    '<button id="vsi-new">Update rutin (' + NEW_DAYS + ' hari)</button><button id="vsi-baru">Emiten baru</button>' +
    '<button id="vsi-back">Isi mundur (' + MAX_FILES + ' file)</button>' +
    '<button id="vsi-stat">Status</button><button id="vsi-wl">Daftar emiten</button><button id="vsi-sync">Sinkron riwayat</button></div>' +
    '<div id="vsi-ed" style="display:none;padding:0 10px 8px">' +
    '<div id="vsi-hint" style="font-size:12px;margin-bottom:4px"></div>' +
    '<textarea id="vsi-ta" rows="8" style="width:100%;box-sizing:border-box;font:12px monospace"></textarea>' +
    '<div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap"><button id="vsi-save">Simpan</button>' +
    '<button id="vsi-def">Kembalikan ke bawaan</button><button id="vsi-cancel">Batal</button></div></div>' +
    '<div id="vsi-log" style="padding:0 10px 10px;overflow:auto;white-space:pre-wrap;font-size:12px"></div>';
  document.body.appendChild(box);
  box.querySelectorAll("button").forEach(b => b.style.cssText = "padding:5px 9px;border:1px solid #c00000;background:#fff;color:#c00000;border-radius:5px;cursor:pointer");
  const logEl = box.querySelector("#vsi-log");
  function log(t) { logEl.textContent += t + "\n"; logEl.scrollTop = logEl.scrollHeight; }
  let busy = false;
  box.querySelector("#vsi-x").onclick = () => { if (!busy || confirm("Hentikan?")) { busy = false; box.remove(); } };

  // ------------------------------------------------------------------ bantuan
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const g = (o, ...names) => {
    if (!o || typeof o !== "object") return undefined;
    const low = {}; for (const k in o) low[k.toLowerCase()] = o[k];
    for (const n of names) { const v = low[n.toLowerCase()]; if (v !== undefined && v !== null && v !== "") return v; }
  };
  const ymd = d => d.toISOString().slice(0, 10).replace(/-/g, "");
  const safeName = (s, ext) => {
    let stem = decodeURIComponent(String(s || "").replace(/\\/g, "/").split("/").pop().split("?")[0] || "");
    stem = stem.replace(/\.(pdf|xlsx)$/i, "").replace(/[^A-Za-z0-9 ._()\-]+/g, "_").replace(/^[ ._]+|[ ._]+$/g, "") || "dokumen";
    return stem.slice(0, 140) + "." + ext;
  };
  const extOf = s => { const m = String(s || "").split("?")[0].match(/\.(pdf|xlsx)$/i); return m ? m[1].toLowerCase() : null; };
  function idxUrl(u) {
    const url = new URL(String(u).replace(/\\/g, "/"), location.origin);
    if (!/(^|\.)idx\.co\.id$/.test(url.hostname)) throw new Error("alamat di luar idx.co.id ditolak");
    url.protocol = "https:"; url.host = location.host;          // asal yang sama dengan halaman (lolos Cloudflare)
    return url.href;
  }

  async function api(path, params) {
    if (!busy) throw new Error("dihentikan");
    const r = await fetch(path + "?" + new URLSearchParams(params), { credentials: "include", headers: { Accept: "application/json" } });
    const t = await r.text();
    if (r.status !== 200 || t.trim().startsWith("<"))
      throw new Error("IDX meminta verifikasi (HTTP " + r.status + "). Muat ulang halaman (F5), klik verifikasinya, lalu klik bookmark lagi.");
    await sleep(400 + Math.random() * 400);                    // jeda sopan
    return JSON.parse(t);
  }

  // periode: 1Q (tw1) 2Q (tw2) 3Q (tw3) FY (audit)
  const CODES = ["tw1", "tw2", "tw3", "audit"], PRE = { tw1: "1Q", tw2: "2Q", tw3: "3Q", audit: "FY" };
  const END = { tw1: [2, 31], tw2: [5, 30], tw3: [8, 30], audit: [11, 31] };
  function periodsSince(y0) {
    const out = [], today = new Date();
    for (let y = y0; y <= today.getFullYear(); y++)
      for (const c of CODES) {
        const e = new Date(y, END[c][0], END[c][1]);
        if (e < today) out.push({ year: y, code: c, key: y + "-" + c, label: PRE[c] + String(y).slice(2), end: e });
      }
    return out;
  }

  // ------------------------------------------------------------------ pencarian
  async function financialFiles(tk, p, reportType = "rdf") {
    const d = await api("/primary/ListedCompany/GetFinancialReport", {
      indexFrom: 1, pageSize: 12, year: p.year, reportType, EmitenType: "s",
      periode: reportType === "rdf" ? p.code : "audit", kodeEmiten: tk, SortColumn: "KodeEmiten", SortOrder: "asc" });
    const res = (g(d, "Results") || []).filter(r => String(g(r, "KodeEmiten") || "").trim().toUpperCase() === tk);
    return res.length ? (g(res[0], "Attachments") || []) : [];
  }

  // tahun buku: dari judul ("tahun buku 2024", "FY2024", "Laporan Tahunan 2024"), selain itu tahun terbit - 1
  function bookYear(kind, title, published) {
    if (kind !== "annual_report" && kind !== "pubex") return null;
    const m = title.match(/tahun\s*buku\s*(20\d\d)/i) || title.match(/FY\s?(20\d\d)/i) ||
      (kind === "annual_report" ? title.match(/(?:laporan tahunan|annual report)\D{0,20}(20\d\d)/i) : null);
    if (m) return +m[1];
    const y = +(String(published).slice(0, 4)) || THIS_YEAR;
    return y - 1;
  }
  function keepDoc(kind, fy, published) {
    if (kind === "annual_report" || kind === "pubex") return fy >= MIN_FY;
    return (+(String(published).slice(0, 4)) || THIS_YEAR) >= MIN_PUB;
  }

  async function announcements(tk, from, to, list = WL) {
    const out = [], seen = new Set(), size = 100;
    for (let page = 0; page < 10; page++) {
      const d = await api("/primary/ListedCompany/GetAnnouncement", { kodeEmiten: tk, emitenType: "*", indexFrom: page * size,
        pageSize: size, dateFrom: from, dateTo: to, lang: "id", keyword: "" });
      const reps = g(d, "Replies") || [];
      let fresh = 0;
      for (const rep of reps) {
        const p = g(rep, "pengumuman") || {};
        const id = g(p, "Id2", "NoPengumuman") || JSON.stringify(p).slice(0, 120);
        if (seen.has(id)) continue;
        seen.add(id); fresh++;
        const code = String(g(p, "Kode_Emiten") || "").trim().toUpperCase();
        const title = String(g(p, "JudulPengumuman") || "");
        if (!list.includes(code) || SKIP.test(title) || (SR.test(title) && !AR_TITLE.test(title))) continue;
        const kind = KINDS.find(k => k[1].test(title));
        if (!kind) continue;
        let atts = (g(rep, "attachments") || []).map(a => ({ url: g(a, "FullSavePath"), orig: g(a, "OriginalFilename", "PDFFilename") || g(a, "FullSavePath"),
          lamp: String(g(a, "IsAttachment")) === "true" }))
          .filter(a => a.url && extOf(a.orig || a.url) === "pdf" && !SR.test(a.orig) && !SR.test(a.url) && (!JUNK.test(a.orig) || AUDIT.test(a.orig)));
        if (atts.some(a => a.lamp)) atts = atts.filter(a => a.lamp || AUDIT.test(a.orig));   // ada lampiran isi: surat utama dilewati
        const published = g(p, "TglPengumuman") || "";
        const fy = bookYear(kind[0], title, published);
        if (!keepDoc(kind[0], fy, published)) continue;                     // di luar aturan tahun
        for (const a of atts)
          out.push({ url: a.url, tk: code, kind: kind[0], label: kind[2], orig: a.orig, published, fy });
      }
      if (reps.length < size || !fresh || seen.size >= (g(d, "ResultCount") || 0)) break;
    }
    return out;
  }

  function fsItems(tk, p, atts) {
    const xlsx = atts.filter(a => /\.xlsx$/i.test(a.File_Name || "") && /financialstatement/i.test(a.File_Name || ""));
    const pdfs = atts.filter(a => /\.pdf$/i.test(a.File_Name || "") && !SR.test(a.File_Name || "") && !JUNK.test(a.File_Name || "")).sort((a, b) => (b.File_Size || 0) - (a.File_Size || 0));
    const main = pdfs.filter(a => !JUNK.test(a.File_Name || ""))[0] || pdfs[0];          // laporan keuangan lengkap
    const audit = pdfs.filter(a => a !== main && AUDIT.test(a.File_Name || "")).slice(0, 2); // opini auditor terpisah
    return xlsx.slice(0, 1).concat(main ? [main] : [], audit).map(a => {
      const ext = extOf(a.File_Name);
      const name = ext === "xlsx" && /FinancialStatement-\d{4}-/i.test(a.File_Name) ? safeName(a.File_Name, ext)
        : safeName(tk + "_" + p.label + "_" + a.File_Name, ext);
      return { url: a.File_Path, name, tk, what: "LK " + p.label, task: ext === "xlsx" ? "fs|" + tk + "|" + p.key : null };
    });
  }

  function docName(it, archive) {
    const day = it.year ? "FY" + it.year : (String(it.published).slice(0, 10).replace(/-/g, "") || ymd(new Date()));
    const tb = !it.year && it.fy ? "TB" + it.fy + " " : "";                   // tahun buku pubex/annual report
    return (archive ? "ARSIP " : "") + safeName(it.tk + " " + it.label + " " + tb + day + " - " + it.orig, "pdf");
  }

  // ------------------------------------------------------------------ unduh
  let saved = 0, limitNoted = false;
  async function grab(url, name) {
    const href = idxUrl(url);
    if (db.files[href] || db.names[name]) return false;          // sudah pernah diunduh / sudah ada di Drive
    const r = await fetch(href, { credentials: "include" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const blob = await r.blob();
    const head = new Uint8Array(await blob.slice(0, 1024).arrayBuffer());
    const txt = String.fromCharCode(...head);
    const ext = extOf(name);
    if (ext === "pdf" && !txt.includes("%PDF-")) throw new Error("bukan PDF asli");
    if (ext === "xlsx" && !(head[0] === 0x50 && head[1] === 0x4b)) throw new Error("bukan XLSX asli");
    if (blob.size < 1024) throw new Error("file terlalu kecil");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    db.files[href] = Date.now(); db.names[name] = 1; save(); saved++;
    log("  ⬇ " + name + " (" + Math.round(blob.size / 1024) + " KB)");
    await sleep(900);
    return true;
  }

  async function grabAll(items) {
    let fail = 0;
    for (const it of items) {
      if (!busy) break;
      if (saved >= MAX_FILES) { if (!limitNoted) log("Batas " + MAX_FILES + " file per klik tercapai; klik lagi untuk melanjutkan."); limitNoted = true; break; }
      try {
        await grab(it.url, it.name);
        if (it.task) { db.tasks[it.task] = Date.now(); save(); }       // laporan keuangan selesai SETELAH Excel terunduh
      } catch (e) { fail++; log("  ✗ " + it.name + ": " + e.message); }
    }
    return fail;
  }

  // ------------------------------------------------------------------ mode
  async function recentFs(list, ps, items) {
    let n = 0;
    for (const p of ps)
      for (const tk of list) {
        if (!busy) return false;
        const key = "fs|" + tk + "|" + p.key;
        if (db.tasks[key]) continue;                                        // sudah ada / tercatat
        items.push(...fsItems(tk, p, await financialFiles(tk, p)));
        if (++n % 10 === 0) log("  ... " + n + " pengecekan");
      }
    save();
    return true;
  }
  const fresh = items => items.filter(it => { try { return it.url && !db.files[idxUrl(it.url)] && !db.names[it.name]; } catch (e) { return false; } });
  // urutan unduh: Excel laporan keuangan dulu (wajib untuk Bot 2), lalu PDF laporan, lalu dokumen lain
  const rank = it => it.task ? 0 : it.what ? 1 : 2;
  const byPriority = items => items.slice().sort((a, b) => rank(a) - rank(b));

  async function modeNew() {
    const list = routine(), today = new Date(), from = new Date(today - NEW_DAYS * 864e5);
    if (db.baru.length) log("(" + db.baru.length + " emiten baru diurus tombol 'Emiten baru', tidak di sini.)");
    log("Update rutin " + list.length + " emiten: pengumuman " + NEW_DAYS + " hari terakhir...");
    const docs = await announcements("", ymd(from), ymd(today), list);
    const items = docs.map(d => ({ url: d.url, name: docName(d, false), tk: d.tk }));
    const ps = periodsSince(today.getFullYear() - 1).slice(-2);
    log("Mengecek laporan keuangan " + ps.map(p => p.label).join(" & ") + "...");
    if (!await recentFs(list, ps, items)) return 0;
    const todo = byPriority(fresh(items));
    log("Ditemukan " + todo.length + " file baru.");
    return await grabAll(todo);
  }

  // ------------------------------------------------------------------ per emiten: terbaru -> terlama, baru emiten berikutnya
  function tasksFor(tk) {
    const today = new Date(), y0 = today.getFullYear() - BACKFILL_YEARS, out = [];
    for (const p of periodsSince(y0)) out.push({ key: "fs|" + tk + "|" + p.key, when: p.end, p, tk, t: "fs" });
    for (let y = MIN_FY; y < today.getFullYear(); y++)                       // annual report: 2 tahun buku terakhir
      out.push({ key: "ar|" + tk + "|" + y, when: new Date(Math.min(new Date(y + 1, 3, 30), today)), y, tk, t: "ar" });
    for (let y = Math.min(MIN_PUB, MIN_FY + 1); y <= today.getFullYear(); y++) // pengumuman: hanya tahun yang bisa lolos aturan
      out.push({ key: "ann|" + tk + "|" + y, when: new Date(Math.min(new Date(y, 11, 31), today)), y, tk, t: "ann" });
    return out.filter(t => !db.tasks[t.key]).sort((a, b) => b.when - a.when);
  }

  let calls = 0;
  async function doTask(t) {
    const today = new Date();
    calls++;
    let items = [];
    if (t.t === "fs") items = fsItems(t.tk, t.p, await financialFiles(t.tk, t.p));
    else if (t.t === "ar") {
      const atts = (await financialFiles(t.tk, { year: t.y }, "rda"))
        .filter(a => /\.pdf$/i.test(a.File_Name || "") && !SR.test(a.File_Name || "") && !JUNK.test(a.File_Name || ""))
        .sort((a, b) => (b.File_Size || 0) - (a.File_Size || 0)).slice(0, 5);
      items = atts.map(a => ({ url: a.File_Path, tk: t.tk,                    // dalam aturan: tidak diarsipkan
        name: docName({ tk: t.tk, label: "Annual Report", year: t.y, orig: a.File_Name }, false) }));
    } else {
      const end = new Date(Math.min(new Date(t.y, 11, 31), today));
      const docs = await announcements(t.tk, t.y + "0101", ymd(end), [t.tk]);
      items = docs.map(d => ({ url: d.url, tk: d.tk,
        name: docName(d, d.kind !== "annual_report" && (today - new Date(d.published || today)) / 864e5 > ARCHIVE_DAYS) }));
    }
    const fail = await grabAll(byPriority(fresh(items)));
    const remaining = fresh(items).length;
    db.att = db.att || {};
    if (!remaining || saved < MAX_FILES && (db.att[t.key] = (db.att[t.key] || 0) + 1) >= 3)
      db.tasks[t.key] = Date.now();            // selesai, atau sudah 3x gagal (dilewati agar tidak macet)
    save();
    return fail;
  }

  async function perEmiten(list, label, onDone) {
    let fail = 0;
    calls = 0;
    for (const tk of list) {
      let todo = tasksFor(tk);
      if (!todo.length) { onDone && onDone(tk); continue; }
      log(tk + ": " + todo.length + " tugas (terbaru → terlama)...");
      for (const t of todo) {
        if (!busy || saved >= MAX_FILES || calls >= MAX_CALLS) break;
        try { fail += await doTask(t); }
        catch (e) { if (/verifikasi|dihentikan/.test(e.message)) throw e; fail++; log("  ✗ " + t.key + ": " + e.message); }
      }
      if (!tasksFor(tk).length) { log("  ✓ " + tk + " lengkap " + BACKFILL_YEARS + " tahun."); onDone && onDone(tk); }
      if (!busy || saved >= MAX_FILES || calls >= MAX_CALLS) break;
    }
    const left = list.reduce((n, tk) => n + tasksFor(tk).length, 0);
    log(left ? label + ": sisa " + left + " tugas. Klik lagi untuk melanjutkan (lanjut dari emiten terakhir)." : "✅ " + label + " selesai.");
    return fail;
  }

  async function modeBaru() {
    const list = db.baru.filter(t => WL.includes(t));
    if (!list.length) { log("Tidak ada emiten baru. Emiten baru muncul di sini setelah ditambahkan lewat 'Daftar emiten'."); return 0; }
    log("Emiten baru (" + list.length + "): satu per satu, semua dokumen " + BACKFILL_YEARS + " tahun dari terbaru ke terlama.");
    const fail = await perEmiten(list, "Emiten baru", tk => { db.baru = db.baru.filter(t => t !== tk); save(); });
    updateBaruLabel();
    return fail;
  }

  async function modeBackfill() {
    log("Isi mundur " + BACKFILL_YEARS + " tahun, per emiten (terbaru → terlama), maks. " + MAX_FILES + " file per klik.");
    return await perEmiten(routine().concat(db.baru.filter(t => WL.includes(t))), "Isi mundur");
  }

  async function run(fn) {
    if (busy) return;
    busy = true; saved = 0; limitNoted = false;
    try {
      const fail = await fn();
      log("Selesai: " + saved + " file diunduh" + (fail ? ", " + fail + " gagal" : "") + ".");
      if (saved) log("➡ Seret file dari folder Download ke Google Drive › Inbox.");
    } catch (e) { log("⛔ " + e.message); }
    busy = false;
  }

  const ed = box.querySelector("#vsi-ed"), ta = box.querySelector("#vsi-ta"), hint = box.querySelector("#vsi-hint");
  const def = box.querySelector("#vsi-def");
  let edMode = "wl";
  box.querySelector("#vsi-wl").onclick = () => {
    if (busy) return log("Tunggu proses selesai dulu.");
    edMode = "wl"; def.style.display = "";
    hint.innerHTML = "Tempel <b>kolom kode saham</b> dari Excel (satu kode per baris; jangan ikut kolom nama perusahaan).";
    ta.value = WL.join("\n"); ed.style.display = "block";
  };
  box.querySelector("#vsi-sync").onclick = () => {
    if (busy) return log("Tunggu proses selesai dulu.");
    edMode = "sync"; def.style.display = "none"; ta.value = "";
    hint.innerHTML = "Buka spreadsheet <b>_Sistem › Riwayat Dokumen</b> di Drive, sheet <b>Per Emiten</b> (atau kolom " +
      "<b>Kunci</b>), tekan Ctrl+A lalu Ctrl+C, tempel di sini, klik Simpan. Dokumen yang sudah ada tidak akan diunduh lagi.";
    ed.style.display = "block";
  };
  // baca isi tempelan: baris "fs|KODE|2026-tw3", "ar|KODE|2024", "file|nama.pdf", atau tabel Per Emiten (judul kolom 1Q21.. / AR2021..)
  function parseHistory(text) {
    const out = { fs: [], ar: [], file: [] };
    const lines = String(text).split(/\r?\n/);
    let cols = null;
    const none = /^(|-|–|0|x|tidak|belum)$/i;
    for (const line of lines) {
      const k = line.trim();
      let m;
      if ((m = k.match(/^fs\|([A-Z]{4})\|(\d{4}-(tw[123]|audit))$/))) { out.fs.push("fs|" + m[1] + "|" + m[2]); continue; }
      if ((m = k.match(/^ar\|([A-Z]{4})\|(\d{4})$/))) { out.ar.push(k); continue; }
      if ((m = k.match(/^file\|(.+)$/))) { out.file.push(m[1].trim()); continue; }
      const cells = line.split("\t").map(c => c.trim());
      if (cells.some(c => /^(1Q|2Q|3Q|FY)\d{2}$/i.test(c) || /^AR20\d{2}$/i.test(c))) { cols = cells.map(c => c.toUpperCase()); continue; }
      if (!cols || !/^[A-Z]{4}$/.test((cells[0] || "").toUpperCase())) continue;
      const tk = cells[0].toUpperCase();
      cells.forEach((c, i) => {
        const h = cols[i] || "";
        if (i === 0 || none.test(c)) return;
        let p;
        if ((p = h.match(/^(1Q|2Q|3Q|FY)(\d{2})$/))) out.fs.push("fs|" + tk + "|20" + p[2] + "-" + { "1Q": "tw1", "2Q": "tw2", "3Q": "tw3", FY: "audit" }[p[1]]);
        else if ((p = h.match(/^AR(20\d{2})$/))) out.ar.push("ar|" + tk + "|" + p[1]);
      });
    }
    return out;
  }
  box.querySelector("#vsi-cancel").onclick = () => { ed.style.display = "none"; };
  box.querySelector("#vsi-save").onclick = () => {
    if (edMode === "sync") {
      const h = parseHistory(ta.value);
      if (!h.fs.length && !h.ar.length && !h.file.length)
        return log("⚠️ Tidak ada yang terbaca. Salin seluruh sheet 'Per Emiten' (dengan baris judul) atau kolom 'Kunci'.");
      const now = Date.now();
      db.syncKeys = db.syncKeys || {};
      h.fs.concat(h.ar).forEach(k => { db.tasks[k] = now; db.syncKeys[k] = 1; });
      h.file.forEach(n => { db.names[n] = 1; });
      save(); ed.style.display = "none";
      return log("✅ Riwayat disinkron: " + h.fs.length + " laporan keuangan, " + h.ar.length + " annual report, " +
                 h.file.length + " dokumen pendukung ditandai sudah ada. Semuanya tidak akan diunduh lagi.");
    }
    const codes = parseCodes(ta.value);
    if (!codes.length) return log("⚠️ Tidak ada kode saham 4 huruf yang terbaca. Salin kolom kode saham saja dari Excel.");
    if (codes.length > 300 && !confirm(codes.length + " emiten: klik pertama bisa makan beberapa menit. Lanjut?")) return;
    const added = codes.filter(c => !WL.includes(c));
    db.baru = [...new Set(db.baru.filter(t => codes.includes(t)).concat(added))];
    WL = codes; db.wl = codes; save(); ed.style.display = "none"; updateBaruLabel();
    if (added.length) log("Emiten baru (" + added.length + "): " + added.slice(0, 15).join(", ") + (added.length > 15 ? ", ..." : "") + " → klik 'Emiten baru'.");
    log("✅ Daftar emiten disimpan: " + codes.length + " emiten (" + codes.slice(0, 12).join(", ") + (codes.length > 12 ? ", ..." : "") + ").");
  };
  box.querySelector("#vsi-def").onclick = () => {
    WL = DEFAULT_WL; delete db.wl; db.baru = db.baru.filter(t => WL.includes(t)); save(); ta.value = WL.join("\n"); updateBaruLabel();
    log("Daftar emiten kembali ke bawaan (" + WL.length + " emiten).");
  };
  function updateBaruLabel() { box.querySelector("#vsi-baru").textContent = "Emiten baru (" + db.baru.length + ")"; }
  updateBaruLabel();
  box.querySelector("#vsi-new").onclick = () => run(modeNew);
  box.querySelector("#vsi-baru").onclick = () => run(modeBaru);
  box.querySelector("#vsi-back").onclick = () => run(modeBackfill);
  box.querySelector("#vsi-stat").onclick = () => {
    const t = Object.keys(db.tasks);
    log("Status: " + Object.keys(db.files).length + " file pernah diunduh di browser ini; " +
        t.filter(k => k.startsWith("fs|")).length + " laporan keuangan, " + t.filter(k => !k.startsWith("fs|")).length +
        " tugas dokumen lain tercatat selesai. Emiten baru menunggu: " + db.baru.length + ". Daftar emiten: " + WL.length + (db.wl ? " (diatur sendiri)" : " (bawaan)") + ".");
  };
  if (repaired) log("🔧 Perbaikan: " + repaired + " laporan keuangan yang Excel-nya belum terunduh akan diambil ulang lewat Update rutin / Emiten baru / Isi mundur.");
  log("Siap. Daftar emiten: " + WL.length + (db.wl ? " (diatur sendiri)" : " (bawaan)") + ". Pilih tombol di atas.\nChrome mungkin bertanya 'izinkan unduh banyak file': pilih Izinkan.");
})();
