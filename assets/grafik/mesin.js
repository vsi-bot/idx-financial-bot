/* Mesin gambar chart-bot. Satu kode untuk PDF, PNG/SVG, dan HTML interaktif. Tanpa pustaka luar.
   Mesin.svg(spec, W, H, opsi) -> {svg, meta}. Label angka hanya: tertinggi, terendah, terbaru. */
(function (akar) {
  'use strict';
  const T = { utama: '#C00000', seri: ['#C00000', '#7F7F7F', '#E08E8E', '#404040', '#F2C4C4', '#BFBFBF'],
    teks: '#1F1F1F', teks2: '#595959', sumbu: '#A6A6A6', kisi: '#EFEFEF', latar: '#FFFFFF', naik: '#2E7D32', turun: '#C00000' };
  const BLN = { id: ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'],
    en: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'] };
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let kanvas;
  function lebar(t, px, tebal) {
    kanvas = kanvas || document.createElement('canvas').getContext('2d');
    kanvas.font = (tebal ? '600 ' : '400 ') + px + 'px VSI, "Segoe UI", sans-serif';
    return kanvas.measureText(t).width;
  }
  function angka(v, des, bhs) {
    if (v == null) return '–';
    let r = Number(Math.abs(v).toFixed(des)), t = r.toLocaleString(bhs === 'en' ? 'en-US' : 'id-ID', { minimumFractionDigits: des, maximumFractionDigits: des });
    return (v < 0 && r !== 0 ? '-' : '') + t;
  }
  function desimal(nilai, satuan) {            // presisi mengikuti besar angka
    const m = Math.max(...nilai.filter(v => v != null).map(Math.abs), 0);
    if (/^%/.test(satuan || '')) return nilai.every(v => v == null || Math.abs(v * 10 - Math.round(v * 10)) < 1e-6) ? 1 : 2;
    return m >= 1000 ? 0 : m >= 20 ? 1 : 2;
  }
  function periode(k, f, bhs, panjang) {
    const b = BLN[bhs === 'en' ? 'en' : 'id'];
    if (f === 'H') return panjang ? +k.slice(8) + ' ' + b[k.slice(5, 7) - 1] + ' ' + k.slice(0, 4) : +k.slice(8) + ' ' + b[k.slice(5, 7) - 1] + ' ' + k.slice(2, 4);
    if (f === 'M') return b[k.slice(5, 7) - 1] + (panjang ? ' ' + k.slice(0, 4) : '-' + k.slice(2, 4));
    if (f === 'K') return k.slice(-1) + 'Q' + k.slice(2, 4);
    return String(k);
  }
  function langkah(a, b, n) {
    const r = (b - a) / n || 1, p = Math.pow(10, Math.floor(Math.log10(r))), x = r / p;
    return (x <= 1 ? 1 : x <= 2 ? 2 : x <= 2.5 ? 2.5 : x <= 5 ? 5 : 10) * p;
  }
  function skala(nilai, nol, tinggi, ruangAtas, ruangBawah) {
    let a = Math.min(...nilai), b = Math.max(...nilai);
    if (nol) { a = Math.min(a, 0); b = Math.max(b, 0); }
    if (a === b) { const d = Math.abs(a) * 0.05 || 1; a -= d; b += d; }
    const ra = (b - a) / Math.max(20, tinggi - ruangAtas - ruangBawah);
    let lo = a - ruangBawah * ra, hi = b + ruangAtas * ra;
    if (nol && a === 0) lo = 0;
    if (nol && b === 0) hi = 0;
    const s = langkah(lo, hi, Math.max(2, Math.min(5, Math.round(tinggi / 30))));
    const tik = [];
    for (let t = Math.ceil(lo / s - 1e-9) * s; t <= hi + 1e-9 * s; t += s) tik.push(+t.toPrecision(12));
    return { lo, hi, tik, s };
  }
  /* Tiga titik wajib. Nilai sama: bila titik terbaru juga ekstrem, digabung; selain itu dipakai kejadian terakhir. */
  function titikPenting(n) {
    let r = -1, hi = -1, lo = -1;
    n.forEach((v, i) => { if (v == null) return; r = i; if (hi < 0 || v >= n[hi]) hi = i; if (lo < 0 || v <= n[lo]) lo = i; });
    if (r < 0) return [];
    if (n[hi] === n[r]) hi = r;
    if (n[lo] === n[r]) lo = r;
    const o = [{ i: r, j: ['terbaru'] }];
    const tambah = (i, j) => { const s = o.find(x => x.i === i); s ? s.j.push(j) : o.push({ i, j: [j] }); };
    if (n[hi] !== n[lo]) { tambah(hi, 'tertinggi'); tambah(lo, 'terendah'); }
    return o;
  }
  /* Penempatan label: coba posisi berurutan, pilih yang paling sedikit menimpa garis, batang, dan label lain. */
  function tempatkan(lab, garis, kotak, batas) {
    const jadi = [], titik = lab.filter(q => q.titik).map(q => [q.x, q.y, q.seri]);
    const jarak = (x, y, w, h, px, py) => Math.hypot(Math.max(x - px, 0, px - x - w), Math.max(y - py, 0, py - y - h));
    const luar = q => q.titik && q.prio >= 10 ? [10, q.arah === 'bawah' ? -q.y : q.y] : [q.prio, 0];   // ekstrem paling luar ditempatkan dulu
    // label terbaru di ujung kanan ditumpuk menurut tinggi garisnya, jadi urutannya tidak pernah tertukar
    const kanan = lab.filter(q => q.arah === 'kanan').sort((a, b) => a.y - b.y);
    if (kanan.length > 1) {
      kanan.forEach(q => { q.ujung = q.y - q.h / 2; });
      for (let k = 0; k < 40; k++) for (let i = 1; i < kanan.length; i++) { const a = kanan[i - 1], b = kanan[i], t = a.ujung + a.h + 1 - b.ujung; if (t > 0) { a.ujung -= t / 2; b.ujung += t / 2; } }
      const turun = Math.max(0, batas.y0 - kanan[0].ujung), naik = Math.max(0, kanan[kanan.length - 1].ujung + kanan[kanan.length - 1].h - batas.y1);
      kanan.forEach(q => { q.ujung += turun - naik; });
    }
    lab.sort((a, b) => luar(a)[0] - luar(b)[0] || (a.arah === b.arah ? luar(a)[1] - luar(b)[1] : a.prio - b.prio)).forEach(L => {
      if (L.tetap) { Object.assign(L, { bx: L.x - L.w / 2, by: L.arah === 'bawah' ? L.y + L.jarak : L.y - L.jarak - L.h, skor: 0 }); jadi.push(L); return; }
      if (L.ujung != null) { Object.assign(L, { bx: Math.min(batas.x1 - L.w, L.x + L.jarak + 1), by: L.ujung, skor: 0 }); jadi.push(L); return; }
      const w = L.w, h = L.h, d = L.jarak, c = [];
      const atas = L.arah !== 'bawah', y0 = atas ? L.y - d - h : L.y + d, tanda = atas ? -1 : 1;
      if (L.arah === 'kanan') [0, -1, 1, -1.6, 1.6, -2.3, 2.3, -3, 3].forEach(k => c.push([L.x + d + 1, L.y - h / 2 + k * h * 0.62]));
      if (L.arah === 'samping') [[L.x + d + 1, L.y - h / 2], [L.x - d - 1 - w, L.y - h / 2]].forEach(q => c.push(q));
      for (let t = 0; t < 7; t++) [0, -0.35, 0.35, -0.55, 0.55, -0.9, 0.9, -1.4, 1.4].forEach(g => c.push([L.x - w / 2 + g * w, y0 + tanda * t * 6]));
      if (L.titik) [[L.x + d + 1, L.y - h / 2], [L.x - d - 1 - w, L.y - h / 2]].forEach(q => c.push(q));
      for (let t = 0; t < 4; t++) c.push([L.x - w / 2, atas ? L.y + d + t * 6 : L.y - d - h - t * 6]);
      let baik = null;
      c.forEach(([x, y], n) => {
        x = Math.max(batas.x0, Math.min(batas.x1 - w, x));
        let s = n * 0.35;
        if (y < batas.y0 || y + h > batas.y1) s += 400;
        jadi.forEach(q => { if (x < q.bx + q.w + 3 && x + w + 3 > q.bx && y < q.by + q.h + 1 && y + h + 1 > q.by) s += 900; });
        garis.forEach(p => { for (let i = 0; i < p.length; i++) if (p[i][0] > x - 2 && p[i][0] < x + w + 2 && p[i][1] > y - 1 && p[i][1] < y + h + 1) s += 9; });
        kotak.forEach(b => { if (x < b.x + b.w && x + w > b.x && y < b.y + b.h && y + h > b.y) s += 70; });
        if (L.titik) {                             // label harus paling dekat ke titiknya sendiri, bukan ke titik seri lain
          const mil = jarak(x, y, w, h, L.x, L.y);
          s += mil * 0.5;
          titik.forEach(q => { if (q[2] !== L.seri && jarak(x, y, w, h, q[0], q[1]) < mil + 2) s += 90; });
        }
        if (!baik || s < baik.s) baik = { s, x, y };
      });
      Object.assign(L, { bx: baik.x, by: baik.y, skor: baik.s });
      jadi.push(L);
    });
    return jadi;
  }
  function rapat(p) {                            // titik bantu di sepanjang garis untuk uji tabrakan
    const o = [];
    for (let i = 0; i < p.length; i++) {
      o.push(p[i]);
      if (i && p[i] && p[i - 1]) { const n = Math.ceil(Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]) / 4); for (let k = 1; k < n; k++) o.push([p[i - 1][0] + (p[i][0] - p[i - 1][0]) * k / n, p[i - 1][1] + (p[i][1] - p[i - 1][1]) * k / n]); }
    }
    return o.filter(Boolean);
  }
  function batang(x, y, w, h, bawah) {           // ujung data membulat, sisi garis nol rata
    const r = Math.min(2.5, w * 0.28, h);
    if (h < 0.3) return `M${x} ${y}h${w}v0.6h${-w}z`;
    return bawah ? `M${x} ${y}h${w}v${h - r}q0 ${r} ${-r} ${r}h${-(w - 2 * r)}q${-r} 0 ${-r} ${-r}z`
      : `M${x} ${y + h}v${-(h - r)}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`;
  }
  function pudar(c, k) {                         // campur warna dengan putih: periode lama dibuat lebih muda
    const v = [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
    return '#' + v.map(q => Math.round(q + (255 - q) * k).toString(16).padStart(2, '0')).join('');
  }
  let noGradien = 0;
  const teks = (x, y, t, o = {}) => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" font-size="${o.px || 9}" fill="${o.w || T.teks2}"${o.b ? ' font-weight="600"' : ''}${o.a ? ` text-anchor="${o.a}"` : ''}>${esc(t)}</text>`;
  const bungkus = (W, H, isi, judul) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" font-family="VSI, 'Segoe UI', sans-serif" role="img" aria-label="${esc(judul)}">${isi}</svg>`;

  function legenda(item, W, x0, y) {
    let x = x0, o = '', brs = 0;
    item.forEach(s => {
      const w = lebar(s.nama, 9) + 24;
      if (x + w > W && x > x0) { x = x0; brs++; }
      const yy = y + brs * 13;
      o += s.bentuk === 'garis' ? `<path d="M${x} ${yy - 3}h13" stroke="${s.warna}" stroke-width="2" stroke-linecap="round"/>` : `<rect x="${x + 1}" y="${yy - 7.5}" width="9" height="9" rx="2" fill="${s.warna}"/>`;
      o += teks(x + 17, yy, s.nama, { w: T.teks });
      x += w + 6;
    });
    return { o, tinggi: item.length ? (brs + 1) * 13 + 3 : 0 };
  }

  /* ---------- grafik berdasar waktu: garis, tangga, area, batang, tumpuk, gabungan ---------- */
  function waktu(sp, W, H) {
    const bhs = sp.bahasa, f = sp.freq, n = sp.x.length, cerita = sp.gaya === 'cerita';
    const seri = sp.seri.map((s, i) => ({ ...s, warna: s.warna || T.seri[i % T.seri.length], jenis: s.jenis || sp.jenis, satuan: s.satuan || '', des: s.desimal ?? desimal(s.nilai, s.satuan) }));
    const tumpuk = sp.jenis === 'tumpuk', units = [...new Set(seri.map(s => s.satuan))];
    const adaBatang = s => s.jenis === 'batang' || s.jenis === 'tumpuk';
    // Batang berkelompok yang terlalu rapat dipecah satu panel per seri supaya label angkanya terbaca.
    const rinci = !tumpuk && f && units.length === 1 && seri.length > 1 && seri.length <= 3 && n > 8 && seri.every(adaBatang);
    // Satuan berbeda tidak pernah memakai dua sumbu di satu bidang: dipecah menjadi panel bertumpuk, sumbu waktu sama.
    const panel = rinci ? seri.map(s => ({ u: s.satuan, s: [s] })) : units.map(u => ({ u, s: seri.filter(s => s.satuan === u) })).sort((a, b) => a.s.some(adaBatang) - b.s.some(adaBatang));
    let y = 0, o = '';
    const judulPanel = cerita && rinci;            // nama seri jadi judul panel, legenda tidak perlu
    const lg = legenda(seri.length > 1 && !judulPanel ? seri.map(s => ({ nama: s.nama + (units.length > 1 && s.satuan && !s.nama.includes('(') ? ` (${s.satuan})` : ''), warna: s.warna, bentuk: adaBatang(s) ? 'kotak' : 'garis' })) : [], W, 0, 9);
    o += lg.o; y = lg.tinggi + 5;
    if (cerita && !judulPanel) { const inf = seri.filter(s => s.info), pakai = seri.length > 1 ? seri.reduce((a, s) => a + lebar(s.nama, 9) + 30, 0) : 0; if (inf.length && pakai + lebar(inf[0].info, 9.5, 1) > W) { /* legenda butuh tempatnya */ } else if (inf.length === 1 || (inf.length && seri.length === 1)) { o += teks(W, 9, inf[0].info, { px: 9.5, b: 1, w: inf[0].warna, a: 'end' }); y = Math.max(y, 18); } }
    const bawah = f ? 16 : 27, celah = 12, tot = H - y - bawah - celah * (panel.length - 1);
    const bobot = p => p.s.some(adaBatang) ? 0.58 : 0.42, jb = panel.reduce((a, p) => a + bobot(p), 0);
    panel.forEach(p => { p.h = tot * bobot(p) / jb; });
    let kiri = 0, kanan = 12;
    panel.forEach(p => {
      if (judulPanel) { p.yj = y + 7; p.h -= 15; y += 15; }
      p.y0 = y; y += p.h + celah;
      p.tumpuk = tumpuk && p.s.length > 1;
      p.des = Math.max(...p.s.map(s => s.desimal ?? desimal(s.nilai, s.satuan)));
      p.total = p.tumpuk ? sp.x.map((_, i) => p.s.some(s => s.nilai[i] != null) ? p.s.reduce((a, s) => a + (s.nilai[i] || 0), 0) : null) : null;
      const v = p.s.flatMap(s => s.nilai).concat(p.total || [], (sp.acuan || []).filter(a => (a.satuan || units[0]) === p.u).map(a => a.nilai)).filter(q => q != null);
      p.nol = p.s.some(s => adaBatang(s) || s.jenis === 'area');
      const teksB = p.s.length > 1 && !p.tumpuk && p.s.some(adaBatang);
      const adaGaris = p.s.some(s => !adaBatang(s));
      p.sk = skala(v, p.nol, p.h, adaGaris ? 27 : 20, p.nol && Math.min(...v) >= 0 ? 0 : adaGaris ? 27 : 18);
      p.sk.tik = p.sk.tik.filter(t => (p.sk.hi - t) / (p.sk.hi - p.sk.lo) * p.h > 1);
      p.desTik = p.sk.s >= 1 && p.sk.tik.every(t => Number.isInteger(t)) ? 0 : p.sk.s >= 0.1 && p.sk.tik.every(t => Math.abs(t * 10 - Math.round(t * 10)) < 1e-6) ? 1 : 2;
      kiri = Math.max(kiri, ...p.sk.tik.map(t => lebar(angka(t, p.desTik, bhs), 9)));
      if (!p.nol || p.s.some(s => !adaBatang(s))) p.s.filter(s => !adaBatang(s)).forEach(s => { const t = titikPenting(s.nilai)[0]; if (t) kanan = Math.max(kanan, Math.max(lebar(angka(s.nilai[t.i], s.des, bhs), 10.5, 1), lebar(periode(sp.x[t.i], f, bhs), 8)) + 10); });
    });
    const x0 = kiri + 7, x1 = W - kanan, bw = (x1 - x0) / n;
    let px;
    if (f === 'H') { const t = sp.x.map(k => Date.parse(k)), a = t[0], b = t[n - 1] || a + 1; px = i => x0 + 2 + (x1 - x0 - 2) * (t[i] - a) / (b - a || 1); }
    else px = i => x0 + bw * (i + 0.5);
    let dibuang = 0;
    const label = [];
    panel.forEach(p => {
      const py = v => p.y0 + p.h - (v - p.sk.lo) / (p.sk.hi - p.sk.lo) * p.h;
      p.py = py;
      p.sk.tik.forEach(t => { const yy = py(t); if (sp.kisi !== false || (Math.abs(t) < 1e-9 && p.nol)) o += `<path d="M${x0} ${yy.toFixed(1)}H${x1.toFixed(1)}" stroke="${Math.abs(t) < 1e-9 && p.nol ? T.sumbu : T.kisi}" stroke-width="${Math.abs(t) < 1e-9 && p.nol ? 0.9 : 0.7}"/>`; o += teks(x0 - 6, yy + 3, angka(t, p.desTik, bhs), { a: 'end' }); });
      const kotak = [], garis = [], lab = [];
      const bt = p.s.filter(adaBatang), sisa = p.s.filter(s => !adaBatang(s));
      const titikLabel = (nilai, arahB, s) => {
        const semua = nilai.map((v, i) => ({ i, j: ['nilai'] })).filter(t => nilai[t.i] != null);
        if (!f) return semua;
        const penting = titikPenting(nilai), lb = arahB && cerita ? Math.max(...semua.map(t => lebar(angka(nilai[t.i], s.des ?? p.des, bhs), 9.5, 1))) : 1e9;
        const tambah = (l, j) => l.forEach(i => { if (nilai[i] != null && !penting.some(q => q.i === i)) penting.push({ i, j: [j] }); });
        const kecilkan = Math.min(1, (arahB?.w - 2) / lb);
        if (kecilkan >= 0.76) { s.px = 9.5 * kecilkan; tambah(semua.map(t => t.i), 'nilai'); }
        else if (cerita && s.tambahan) tambah(s.tambahan, 'tambahan');
        return penting;
      };
      const tambahLab = (s, nilai, arahB, prio) => titikLabel(nilai, arahB, s).forEach(t => {
        const v = nilai[t.i], v1 = angka(v, s.des ?? p.des, bhs), baru = t.j[0] === 'terbaru', pakaiP = !arahB;
        const L = { x: arahB ? arahB.x(t.i) : px(t.i), y: arahB ? arahB.y(v) : py(v), t: v1, t2: pakaiP ? periode(sp.x[t.i], f, bhs) : '', b: baru, warna: s.warna, jenis: t.j, i: t.i, seri: s.nama, titik: !arahB, kecil: t.j[0] === 'tambahan' || t.j[0] === 'nilai',
          prio: (baru ? 0 : t.j[0] === 'tambahan' || t.j[0] === 'nilai' ? 20 : 10) + prio, jarak: arahB ? 2.5 : 5, arah: arahB ? (v < 0 ? 'bawah' : 'atas') : baru ? 'kanan' : t.j.includes('tertinggi') ? 'atas' : 'bawah' };
        if (L.kecil && !arahB) { const a = nilai[t.i - 1], b = nilai[t.i + 1]; L.arah = a != null && b != null && v < (a + b) / 2 ? 'bawah' : 'atas'; }
        L.px = s.px || (baru ? 10.5 : 9.5); L.tetap = !!s.px;
        L.w = Math.max(lebar(v1, L.px, 1), L.t2 ? lebar(L.t2, 8) : 0); L.h = (baru ? 11 : 10) + (L.t2 ? 8.5 : 0);
        lab.push(L);
      });
      if (bt.length) {
        const k = p.tumpuk ? 1 : bt.length, isi = Math.min(24 * k, bw * (k > 1 ? 0.78 : 0.68)), w1 = Math.max(0.8, isi / k - (k > 1 ? 0.8 : 0));
        if (p.tumpuk) {
          sp.x.forEach((_, i) => { let a = 0, b = 0; const ada = bt.filter(s => s.nilai[i]); ada.forEach((s, q) => { const v = s.nilai[i], d = v > 0 ? a : b, y1 = py(d + v), y2 = py(d), t = Math.min(y1, y2), h = Math.abs(y2 - y1), akhir = q === ada.length - 1; if (v > 0) a += v; else b += v;
            const g = Math.min(1.2, h / 3); o += akhir ? `<path d="${batang(px(i) - w1 / 2, t, w1, Math.max(0.3, h - g), v < 0)}" fill="${s.warna}"/>` : `<rect x="${(px(i) - w1 / 2).toFixed(1)}" y="${t.toFixed(1)}" width="${w1.toFixed(1)}" height="${Math.max(0.3, h - (q ? g : 0)).toFixed(1)}" fill="${s.warna}"/>`; kotak.push({ x: px(i) - w1 / 2, y: t, w: w1, h }); }); });
          tambahLab({ nama: 'Total', warna: T.teks, tambahan: sp.seri[0].tambahan }, p.total, { x: px, y: py, w: bw }, 0);
        } else bt.forEach((s, q) => {
          const bx = i => px(i) - isi / 2 + q * (isi / k) + (isi / k - w1) / 2;
          s.nilai.forEach((v, i) => { if (v == null) return; const a = py(v), b = py(0), t = Math.min(a, b), h = Math.abs(a - b); o += `<path d="${batang(+bx(i).toFixed(2), +t.toFixed(2), +w1.toFixed(2), +h.toFixed(2), v < 0)}" fill="${cerita && f && sp.x[i].slice(0, 4) !== sp.x[n - 1].slice(0, 4) ? pudar(s.warna, 0.6) : s.warna}"/>`; kotak.push({ x: bx(i), y: t, w: w1, h }); });
          tambahLab(s, s.nilai, { x: i => bx(i) + w1 / 2, y: py, w: isi / k + (k > 1 ? 0 : bw - isi) }, q);
        });
      }
      const acuan = (sp.acuan || []).filter(a => (a.satuan || units[0]) === p.u);
      acuan.forEach(a => { const yy = py(a.nilai); o += `<path d="M${x0} ${yy.toFixed(1)}H${x1.toFixed(1)}" stroke="${T.teks2}" stroke-width="1.1" stroke-dasharray="5 3"/>`; });
      if (judulPanel) { const q = p.s[0]; o += `<rect x="0" y="${p.yj - 7.5}" width="3" height="10" rx="1" fill="${q.warna}"/>` + teks(8, p.yj, q.nama, { px: 10.5, b: 1, w: T.teks }) + (q.info ? teks(W, p.yj, q.info, { px: 9.5, b: 1, w: q.warna, a: 'end' }) : ''); }
      sisa.slice().reverse().forEach(s => {
        const pts = s.nilai.map((v, i) => v == null ? null : [px(i), py(v)]);
        let d = '', buka = false, seg = [], semua = [];
        pts.forEach((q, i) => {
          if (!q) { if (f !== 'H') { buka = false; if (seg.length) { semua.push(seg); seg = []; } } return; }   // harian: libur bursa bukan data kosong
          if (s.jenis === 'tangga' && buka) { d += `H${q[0].toFixed(1)}V${q[1].toFixed(1)}`; seg.push([q[0], seg[seg.length - 1][1]]); } else d += `${buka ? 'L' : 'M'}${q[0].toFixed(1)} ${q[1].toFixed(1)}`;
          seg.push(q); buka = true;
        });
        if (seg.length) semua.push(seg);
        if (s.jenis === 'area') semua.forEach(g => { o += `<path d="M${g[0][0].toFixed(1)} ${py(0).toFixed(1)}L${g.map(q => q.map(z => z.toFixed(1)).join(' ')).join('L')}L${g[g.length - 1][0].toFixed(1)} ${py(0).toFixed(1)}z" fill="${s.warna}" fill-opacity="0.12"/>`; });
        if (cerita && sisa.length === 1 && s.jenis === 'garis') semua.filter(g => g.length > 1).forEach(g => {   // gradasi tipis di bawah garis tunggal
          const id = 'g' + (++noGradien), dasar = (p.y0 + p.h).toFixed(1);
          o += `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.warna}" stop-opacity=".30"/><stop offset="1" stop-color="${s.warna}" stop-opacity=".02"/></linearGradient></defs><path d="M${g[0][0].toFixed(1)} ${dasar}L${g.map(q => q.map(z => z.toFixed(1)).join(' ')).join('L')}L${g[g.length - 1][0].toFixed(1)} ${dasar}z" fill="url(#${id})"/>`; });
        o += `<path d="${d}" fill="none" stroke="#fff" stroke-width="${f === 'H' ? 0 : 3.2}" stroke-linejoin="round"/><path d="${d}" fill="none" stroke="${s.warna}" stroke-width="${f === 'H' ? (cerita ? 1.7 : 1.4) : cerita ? 2.4 : 2}" stroke-linejoin="round" stroke-linecap="round"/>`;
        semua.filter(g => g.length === 1).forEach(g => { o += `<circle cx="${g[0][0]}" cy="${g[0][1]}" r="2" fill="${s.warna}"/>`; });
        semua.forEach(g => garis.push(rapat(g)));
      });
      sisa.forEach((s, q) => tambahLab(s, s.nilai, null, q));
      tempatkan(lab, garis, kotak, { x0: x0 - 4, x1: W, y0: p.y0 - 3, y1: p.y0 + p.h + 1 });
      acuan.forEach(a => {                       // nama garis acuan ditaruh di tempat paling sepi
        const yy = py(a.nilai), t = `${a.nama} ${angka(a.nilai, p.des, bhs)}`, w = lebar(t, 8.5); let b = null;
        for (let x = x0 + 2; x < x1 - w; x += 6) [yy - 12, yy + 2].forEach(y => { let s = 0; garis.forEach(g => g.forEach(q => { if (q[0] > x - 2 && q[0] < x + w + 2 && q[1] > y - 1 && q[1] < y + 11) s++; })); lab.forEach(L => { if (x < L.bx + L.w && x + w > L.bx && y < L.by + L.h && y + 10 > L.by) s += 50; }); if (!b || s < b.s) b = { s, x, y }; });
        if (b) o += `<text x="${b.x.toFixed(1)}" y="${(b.y + 8.5).toFixed(1)}" font-size="8.5" fill="${T.teks2}" stroke="#fff" stroke-width="2.6" paint-order="stroke">${esc(t)}</text>`;
      });
      lab.forEach(L => {
        if (L.kecil && L.titik && L.skor > 60) return;
        if (L.skor >= 900) { if (L.kecil) return; dibuang++; label.push({ ...ringkas(L), dibuang: true }); return; }
        const cx = L.bx + L.w / 2, dekatY = L.by > L.y ? L.by : L.by + L.h < L.y ? L.by + L.h : L.y, dekatX = Math.max(L.bx, Math.min(L.bx + L.w, L.x));
        if (Math.hypot(dekatX - L.x, dekatY - L.y) > 11) o += `<path d="M${L.x.toFixed(1)} ${L.y.toFixed(1)}L${dekatX.toFixed(1)} ${dekatY.toFixed(1)}" stroke="${T.sumbu}" stroke-width="0.7"/>`;
        if (L.titik) o += `<circle cx="${L.x.toFixed(1)}" cy="${L.y.toFixed(1)}" r="${L.b ? 3.6 : L.kecil ? 2.2 : 2.8}" fill="${L.warna}" stroke="#fff" stroke-width="1.3"/>`;
        const rata = L.arah === 'kanan' && L.bx >= L.x ? { x: L.bx, a: 'start' } : { x: cx, a: 'middle' };
        const halo = 'stroke="#fff" stroke-width="2.6" paint-order="stroke" stroke-linejoin="round"';
        o += `<text x="${rata.x.toFixed(1)}" y="${(L.by + (L.b ? 9.5 : 8.5)).toFixed(1)}" font-size="${L.px.toFixed(1)}" font-weight="600" fill="${T.teks}" text-anchor="${rata.a}" ${halo}>${esc(L.t)}</text>`;
        if (L.t2) o += `<text x="${rata.x.toFixed(1)}" y="${(L.by + L.h - 1).toFixed(1)}" font-size="8" fill="${T.teks2}" text-anchor="${rata.a}" ${halo}>${esc(L.t2)}</text>`;
        label.push(ringkas(L));
      });
    });
    // sumbu waktu
    const yb = panel[panel.length - 1].y0 + panel[panel.length - 1].h;
    const tik = [];
    if (f === 'H') { let k0 = ''; const bl = []; sp.x.forEach((k, i) => { if (k.slice(0, 7) !== k0) { k0 = k.slice(0, 7); bl.push(i); } });
      const lk = [1, 2, 3, 6, 12, 24].find(l => (x1 - x0) / (bl.length / l) > 38) || 24; bl.forEach(i => { if ((sp.x[i].slice(5, 7) - 1) % (lk > 12 ? 12 : lk) === 0 && (lk <= 12 || sp.x[i].slice(0, 4) % (lk / 12) === 0)) tik.push([px(i), periode(sp.x[i].slice(0, 7), 'M', bhs)]); });
      if (tik.length < 2 && n > 1) { tik.length = 0; [0, n - 1].forEach(i => tik.push([px(i), periode(sp.x[i], 'H', bhs)])); }
    } else {
      const lt = Math.max(...sp.x.map(k => lebar(periode(k, f, bhs), 9))) + 7, pil = f === 'M' ? [1, 2, 3, 6, 12, 24] : f === 'K' ? [1, 2, 4, 8] : [1, 2, 5];
      const lk = pil.find(l => bw * l >= lt) || pil[pil.length - 1], per = k => f === 'M' ? k.slice(0, 4) * 12 + (k.slice(5) - 1) : f === 'K' ? k.slice(0, 4) * 4 + (k.slice(-1) - 1) : +k;
      sp.x.forEach((k, i) => { if (per(k) % lk === 0) tik.push([px(i), periode(k, f, bhs)]); });
      if (!tik.length) tik.push([px(0), periode(sp.x[0], f, bhs)]);
    }
    if (!f) {                                      // kategori: nama dipecah paling banyak dua baris
      sp.x.forEach((k, i) => { const br = ['']; String(k).split(' ').forEach(z => { const c = br[br.length - 1]; if (c && lebar(c + ' ' + z, 9) > bw - 6 && br.length < 2) br.push(z); else br[br.length - 1] = c ? c + ' ' + z : z; }); br.forEach((z, q) => { o += teks(px(i), yb + 13 + q * 11, potong(z, bw - 4, 9), { a: 'middle' }); }); });
      tik.length = 0;
    }
    let ujung = -99;
    tik.forEach(([x, t]) => { const w = lebar(t, 9), c = Math.max(w / 2, Math.min(W - w / 2, x)); if (c - w / 2 < ujung + 4) return; ujung = c + w / 2; o += `<path d="M${x.toFixed(1)} ${yb.toFixed(1)}v3" stroke="${T.sumbu}" stroke-width="0.8"/>` + teks(c, yb + 13, t, { a: 'middle' }); });
    if (!panel[panel.length - 1].nol) o += `<path d="M${x0} ${yb.toFixed(1)}H${x1.toFixed(1)}" stroke="${T.sumbu}" stroke-width="0.8"/>`;
    return { svg: bungkus(W, H, o, sp.judul), meta: { tipe: 'waktu', x: sp.x.map((_, i) => px(i)), x0, x1, y0: panel[0].y0, y1: yb, label, dibuang, panel: panel.map(p => ({ satuan: p.u, des: p.des, tik: p.sk.tik })),
      baca: i => ({ kepala: periode(sp.x[i], f, bhs, true), isi: seri.map(s => ({ nama: s.nama, warna: s.warna, v: angka(s.nilai[i], s.desimal ?? desimal(s.nilai, s.satuan), bhs), y: s.nilai[i] == null || tumpuk || adaBatang(s) ? null : panel.find(p => p.s.includes(s)).py(s.nilai[i]), satuan: s.satuan })).concat(tumpuk ? [{ nama: bhs === 'en' ? 'Total' : 'Jumlah', v: angka(panel[0].total[i], panel[0].des, bhs), satuan: panel[0].u }] : []) }) } };
  }
  const ringkas = L => ({ seri: L.seri, jenis: L.jenis, i: L.i, teks: L.t, kotak: [L.bx, L.by, L.w, L.h].map(v => +v.toFixed(1)) });

  /* ---------- peringkat (batang mendatar) ---------- */
  function peringkat(sp, W, H) {
    const s = sp.seri[0], des = s.desimal ?? desimal(s.nilai, s.satuan);
    let d = sp.kategori.map((k, i) => ({ k, v: s.nilai[i] })).filter(q => q.v != null);
    if (sp.urut !== false) d.sort((a, b) => b.v - a.v);
    const lk = Math.min(W * 0.42, Math.max(...d.map(q => lebar(q.k, 9.5)))), neg = d.some(q => q.v < 0), pos = d.some(q => q.v > 0), la = Math.max(...d.map(q => lebar((sp.tanda && q.v > 0 ? '+' : '') + angka(q.v, des, sp.bahasa), 9.5, 1))) + 7;
    const x0 = lk + 10 + (neg ? la : 0), x1 = W - (pos ? la : 4), a = Math.min(0, ...d.map(q => q.v)), b = Math.max(0, ...d.map(q => q.v)), px = v => x0 + (v - a) / (b - a || 1) * (x1 - x0), t = H / d.length, tb = Math.min(18, t * 0.66);
    let o = '';
    const baris = d.map((q, i) => { const y = t * i + t / 2, m = px(Math.min(0, q.v)), w = Math.max(0.6, Math.abs(px(q.v) - px(0))), r = Math.min(2.5, w), yy = y - tb / 2;
      o += teks(lk, y + 3.3, potong(q.k, lk, 9.5), { px: 9.5, w: T.teks, a: 'end' });
      o += `<path d="${q.v >= 0 ? `M${m} ${yy}h${w - r}q${r} 0 ${r} ${r}v${tb - 2 * r}q0 ${r} ${-r} ${r}h${-(w - r)}z` : `M${m + w} ${yy}h${-(w - r)}q${-r} 0 ${-r} ${r}v${tb - 2 * r}q0 ${r} ${r} ${r}h${w - r}z`}" fill="${q.v >= 0 ? T.utama : T.seri[1]}"/>`;
      o += teks(q.v >= 0 ? px(q.v) + 4 : px(q.v) - 4, y + 3.3, (sp.tanda && q.v > 0 ? '+' : '') + angka(q.v, des, sp.bahasa), { px: 9.5, w: T.teks, b: 1, a: q.v >= 0 ? 'start' : 'end' });
      return { y0: t * i, y1: t * (i + 1), kepala: q.k, isi: [{ nama: s.nama, warna: q.v >= 0 ? T.utama : T.seri[1], v: angka(q.v, des, sp.bahasa), satuan: s.satuan }] }; });
    o += `<path d="M${px(0)} 0V${H}" stroke="${T.sumbu}" stroke-width="0.9"/>`;
    return { svg: bungkus(W, H, o, sp.judul), meta: { tipe: 'baris', baris, dibuang: 0, label: [] } };
  }
  function potong(t, w, px) { if (lebar(t, px) <= w) return t; while (t.length > 2 && lebar(t + '…', px) > w) t = t.slice(0, -1); return t + '…'; }

  /* ---------- donat ---------- */
  function donat(sp, W, H) {
    const s = sp.seri[0], des = s.desimal ?? desimal(s.nilai, s.satuan), tot = s.nilai.reduce((a, b) => a + (b || 0), 0);
    let d = sp.kategori.map((k, i) => ({ k, v: s.nilai[i] || 0 })).sort((a, b) => b.v - a.v);
    if (d.length > 6) { const l = d.slice(5); d = d.slice(0, 5).concat({ k: sp.bahasa === 'en' ? 'Others' : 'Lainnya', v: l.reduce((a, b) => a + b.v, 0) }); }
    const R = Math.min(H / 2 - 4, W * 0.24), r = R * 0.62, cx = R + 6, cy = H / 2, juring = [];
    let a = -Math.PI / 2, o = '';
    d.forEach((q, i) => { const z = q.v / tot * 2 * Math.PI, b = a + z, g = d.length > 1 ? 0.75 / R : 0, A = a + g, B = b - g, bs = B - A > Math.PI ? 1 : 0, P = (R, t) => `${(cx + R * Math.cos(t)).toFixed(2)} ${(cy + R * Math.sin(t)).toFixed(2)}`;
      o += `<path d="M${P(R, A)}A${R} ${R} 0 ${bs} 1 ${P(R, B)}L${P(r, B)}A${r} ${r} 0 ${bs} 0 ${P(r, A)}z" fill="${T.seri[i]}"/>`;
      juring.push({ a, b, kepala: q.k, isi: [{ nama: s.nama, warna: T.seri[i], v: angka(q.v, des, sp.bahasa) + ` (${angka(q.v / tot * 100, 1, sp.bahasa)}%)`, satuan: s.satuan }] }); a = b; });
    const lx = cx + R + 18, tb = Math.min(20, H / d.length), y0 = cy - tb * d.length / 2, lw = Math.max(...d.map(q => lebar(angka(q.v / tot * 100, 1, sp.bahasa) + '%', 10, 1)));
    d.forEach((q, i) => { const y = y0 + tb * (i + 0.5) + 3.5; o += `<rect x="${lx}" y="${y - 8}" width="9" height="9" rx="2" fill="${T.seri[i]}"/>` + teks(lx + 15 + lw, y, angka(q.v / tot * 100, 1, sp.bahasa) + '%', { px: 10, w: T.teks, b: 1, a: 'end' }) + teks(lx + 22 + lw, y, potong(q.k, W - lx - 24 - lw, 9.5), { px: 9.5, w: T.teks }); });
    o += teks(cx, cy + 1, angka(tot, des, sp.bahasa), { px: 13, b: 1, w: T.teks, a: 'middle' }) + teks(cx, cy + 13, s.satuan, { px: 8.5, a: 'middle' });
    return { svg: bungkus(W, H, o, sp.judul), meta: { tipe: 'donat', cx, cy, R, r, juring, dibuang: 0, label: [] } };
  }

  /* ---------- waterfall: seri[0].nilai, sp.jumlah = indeks batang total ---------- */
  function waterfall(sp, W, H) {
    const s = sp.seri[0], des = s.desimal ?? desimal(s.nilai, s.satuan), n = sp.kategori.length, jml = new Set(sp.jumlah || [0, n - 1]);
    let k = 0; const b = s.nilai.map((v, i) => { if (jml.has(i)) { k = v; return [0, v]; } const a = k; k += v; return [a, k]; });
    const sk = skala(b.flat(), true, H - 26, 14, Math.min(...b.flat()) < 0 ? 14 : 0), yb = H - 26, py = v => yb - (v - sk.lo) / (sk.hi - sk.lo) * (yb - 2), bw = W / n, w = Math.min(38, bw * 0.62), kolom = [];
    let o = `<path d="M0 ${py(0)}H${W}" stroke="${T.sumbu}" stroke-width="0.9"/>`;
    b.forEach(([p, q], i) => { const x = bw * i + (bw - w) / 2, t = Math.min(py(p), py(q)), h = Math.max(0.6, Math.abs(py(p) - py(q))), wr = jml.has(i) ? T.utama : s.nilai[i] < 0 ? T.seri[2] : T.seri[1];
      o += `<rect x="${x}" y="${t}" width="${w}" height="${h}" rx="1.5" fill="${wr}"/>` + (i < n - 1 ? `<path d="M${x + w} ${py(q)}H${x + bw}" stroke="${T.sumbu}" stroke-width="0.7"/>` : '');
      const v = angka(s.nilai[i], des, sp.bahasa); o += teks(x + w / 2, t - 4, jml.has(i) ? v : s.nilai[i] < 0 ? `(${v.slice(1)})` : '+' + v, { px: 9.5, b: 1, w: T.teks, a: 'middle' });
      const kata = sp.kategori[i].split(' '), br = ['']; kata.forEach(z => { const c = br[br.length - 1]; if (c && lebar(c + ' ' + z, 8.5) > bw - 3 && br.length < 2) br.push(z); else br[br.length - 1] = c ? c + ' ' + z : z; });
      const ps = Math.max(6.8, Math.min(8.5, 8.5 * (bw - 2) / Math.max(...br.map(z => lebar(z, 8.5))))); br.forEach((z, q) => { o += teks(x + w / 2, yb + 11 + q * 10, potong(z, bw - 1, ps), { px: +ps.toFixed(1), a: 'middle' }); });
      kolom.push({ x0: bw * i, x1: bw * (i + 1), kepala: sp.kategori[i], isi: [{ nama: s.nama, warna: wr, v, satuan: s.satuan }] }); });
    return { svg: bungkus(W, H, o, sp.judul), meta: { tipe: 'kolom', kolom, dibuang: 0, label: [] } };
  }

  /* ---------- sebar (dua ukuran), dengan garis tren dan R² ---------- */
  function sebar(sp, W, H) {
    const [A, B] = sp.seri, bhs = sp.bahasa, t = sp.titik.map((k, i) => ({ k, x: A.nilai[i], y: B.nilai[i], i })).filter(q => q.x != null && q.y != null), da = A.desimal ?? desimal(A.nilai, A.satuan), db = B.desimal ?? desimal(B.nilai, B.satuan);
    const sx = skala(t.map(q => q.x), false, (W - 50) / 2, 10, 10), sy = skala(t.map(q => q.y), false, H - 44, 14, 12), dt = s => s.s >= 1 ? 0 : s.s >= 0.1 ? 1 : 2, x0 = Math.max(...sy.tik.map(v => lebar(angka(v, dt(sy), bhs), 9))) + 8, y0 = 14, yb = H - 28, px = v => x0 + (v - sx.lo) / (sx.hi - sx.lo) * (W - x0 - 6), py = v => yb - (v - sy.lo) / (sy.hi - sy.lo) * (yb - y0);
    let o = teks(0, 8, `${B.nama}${B.satuan ? ` (${B.satuan})` : ''}`) + teks(W - 6, H - 2, `${A.nama}${A.satuan ? ` (${A.satuan})` : ''}`, { a: 'end' });
    sy.tik.forEach(v => { o += `<path d="M${x0} ${py(v)}H${W - 6}" stroke="${T.kisi}" stroke-width=".7"/>` + teks(x0 - 6, py(v) + 3, angka(v, dt(sy), bhs), { a: 'end' }); });
    sx.tik.forEach(v => { o += teks(px(v), yb + 12, angka(v, dt(sx), bhs), { a: 'middle' }); });
    o += `<path d="M${x0} ${yb}H${W - 6}" stroke="${T.sumbu}" stroke-width=".9"/>`;
    const n = t.length, mx = t.reduce((a, q) => a + q.x, 0) / n, my = t.reduce((a, q) => a + q.y, 0) / n, xx = t.reduce((a, q) => a + (q.x - mx) ** 2, 0), yy = t.reduce((a, q) => a + (q.y - my) ** 2, 0), xy = t.reduce((a, q) => a + (q.x - mx) * (q.y - my), 0), r2 = xy * xy / (xx * yy);
    if (n > 2 && xx) { const m = xy / xx, a = Math.min(...t.map(q => q.x)), b = Math.max(...t.map(q => q.x)); o += `<path d="M${px(a)} ${py(my + m * (a - mx))}L${px(b)} ${py(my + m * (b - mx))}" stroke="${T.teks2}" stroke-width="1.2" stroke-dasharray="5 3"/>` + teks(W - 6, 8, `R² ${angka(r2, 2, bhs)}, n = ${n}`, { a: 'end', b: 1 }); }
    const akhir = t[n - 1], hi = t.reduce((a, q) => q.y > a.y ? q : a), lo = t.reduce((a, q) => q.y < a.y ? q : a);
    t.forEach(q => { const u = q === akhir; o += `<circle cx="${px(q.x)}" cy="${py(q.y)}" r="${u ? 5 : 4}" fill="${u ? T.utama : T.seri[1]}" stroke="#fff" stroke-width="1.4"/>`; });
    const lab = [...new Set([akhir, hi, lo])].map((q, i) => { const p = sp.freq ? periode(q.k, sp.freq, bhs) : q.k; return { x: px(q.x), y: py(q.y), t: p, w: lebar(p, 9.5, 1), h: 10, prio: i, jarak: 6, arah: 'samping', jenis: [], seri: '', i: q.i }; });
    tempatkan(lab, [], t.map(q => ({ x: px(q.x) - 4, y: py(q.y) - 4, w: 8, h: 8 })), { x0, x1: W, y0: 0, y1: yb });
    lab.forEach(L => { const X = Math.max(L.bx, Math.min(L.bx + L.w, L.x)), Y = L.by > L.y ? L.by : Math.min(L.y, L.by + L.h); if (Math.hypot(X - L.x, Y - L.y) > 9) o += `<path d="M${L.x} ${L.y}L${X} ${Y}" stroke="${T.sumbu}" stroke-width=".7"/>`; o += teks(L.bx, L.by + 8.5, L.t, { px: 9.5, b: 1, w: T.teks }); });
    return { svg: bungkus(W, H, o, sp.judul), meta: { tipe: 'titik', r2, dibuang: 0, label: [], titik: t.map(q => ({ x: px(q.x), y: py(q.y), kepala: sp.freq ? periode(q.k, sp.freq, bhs, true) : q.k, isi: [{ nama: A.nama, v: angka(q.x, da, bhs), satuan: A.satuan }, { nama: B.nama, v: angka(q.y, db, bhs), satuan: B.satuan }] })) } };
  }
  function svg(sp, W, H) { return ({ peringkat, donat, waterfall, sebar }[sp.jenis] || waktu)(sp, W, H); }
  akar.Mesin = { svg, angka, desimal, periode, titikPenting, lebar, T, esc };
})(typeof window !== 'undefined' ? window : globalThis);
