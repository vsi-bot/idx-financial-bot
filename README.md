# Bot Laporan Keuangan IDX (Bot 1 → Bot 2 → Bot 3)

Sistem otomatis gratis (tanpa AI/token) yang:

1. **Bot 1** mengumpulkan laporan keuangan (Excel + PDF) dari **IDX** dan dari folder **Inbox** di Google Drive, lalu menyortirnya ke folder per emiten.
2. **Bot 2** membaca angka (termasuk rincian segmen & komponen biaya), menghitung kuartal murni, QoQ, YoY, rasio, lalu menulis **Excel per emiten**.
3. **Bot 3** membuat **gambar tabel + narasi analisis** dan mengirimnya ke **Discord**.

```
📁 Folder Induk (Google Drive)
├── 📁 Inbox                  ← upload file manual di sini
│   ├── 📁 _Tidak Dikenali    ← file yang gagal dikenali
│   └── 📁 _Duplikat
├── 📁 Emiten
│   └── 📁 AADI
│       ├── 📊 AADI - Financial Data.xlsx
│       └── 📁 Financial Update - 3Q26  (Excel, PDF, gambar tabel, narasi)
└── 📁 _Sistem                ← watchlist, gaya bahasa, catatan analis, data
```

Waktu setup: sekitar 1–2 jam, cukup sekali. Ikuti langkah berurutan.

---

## Langkah 1 — Webhook Discord

1. Buka server Discord → klik kanan channel tujuan → **Edit Channel**.
2. **Integrations → Webhooks → New Webhook** → **Copy Webhook URL**.
3. Simpan URL ini di catatan sementara (dipakai di Langkah 6). Jangan bagikan ke siapa pun.

## Langkah 2 — Folder Google Drive

1. Buat folder baru di Google Drive, misalnya `Laporan Keuangan IDX`.
2. Buka folder itu. Salin bagian URL setelah `/folders/`.
   Contoh: `https://drive.google.com/drive/folders/1AbCdEfGh` → ID-nya `1AbCdEfGh`.
3. Simpan ID ini (dipakai di Langkah 6 dan 8). Subfolder lain dibuat otomatis oleh bot.

## Langkah 3 — Google Cloud (akses Drive untuk bot)

1. Buka https://console.cloud.google.com → login dengan akun pemilik folder.
2. Klik pemilih project (kiri atas) → **New Project** → nama `idx-bot` → **Create**.
3. Menu ☰ → **APIs & Services → Library** → cari **Google Drive API** → **Enable**.
4. Menu **APIs & Services → OAuth consent screen** (atau "Google Auth Platform"):
   - User type **External**, isi nama aplikasi `idx-bot` dan email Anda → simpan.
   - Bagian **Audience / Test users**: tambahkan email Anda.
   - **PENTING:** klik **Publish app** sampai status menjadi **In production**.
     Kalau tetap "Testing", token kedaluwarsa tiap 7 hari dan bot berhenti.
5. Menu **Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Desktop app** → **Create** → **Download JSON**.
   - Ganti nama file menjadi `credentials.json`.

## Langkah 4 — Buat token Google (sekali, di komputer Anda)

1. Install Python 3.10+ dari https://python.org (Windows: centang **Add Python to PATH**).
2. Ekstrak zip bot ini. Taruh `credentials.json` di folder `scripts/`.
3. Buka Terminal / Command Prompt di folder bot, jalankan:
   ```
   pip install google-auth-oauthlib
   python scripts/auth_google.py
   ```
4. Browser terbuka → pilih akun Google → muncul peringatan *"Google hasn't verified this app"* →
   klik **Advanced → Go to idx-bot (unsafe)** → **Continue**. Ini aman karena aplikasinya milik Anda sendiri.
5. Terminal menampilkan teks panjang berawalan `{"token": ...`. **Salin seluruhnya** (dipakai di Langkah 6).

## Langkah 5 — Repository GitHub

1. Login https://github.com → **New repository** → nama `idx-financial-bot` → pilih **Private** → **Create**.
2. Klik **uploading an existing file** → seret **semua isi** folder bot (bukan folder luarnya) → **Commit changes**.
3. Cek apakah folder `.github/workflows/pipeline.yml` ikut terunggah (folder berawalan titik kadang tidak ikut saat seret-lepas). Jika tidak ada:
   **Add file → Create new file** → nama file `.github/workflows/pipeline.yml` → tempel isi file tersebut dari zip → **Commit**.
4. Jangan unggah `credentials.json` dan `token.json`.

## Langkah 6 — GitHub Secrets

Di repo: **Settings → Secrets and variables → Actions → New repository secret**. Buat tiga secret:

| Name | Isi |
|---|---|
| `GOOGLE_TOKEN` | Teks token dari Langkah 4 |
| `DRIVE_ROOT_FOLDER_ID` | ID folder dari Langkah 2 |
| `DISCORD_WEBHOOK_URL` | URL webhook dari Langkah 1 |

## Langkah 7 — Tes pertama

1. Upload beberapa file laporan ke folder **Inbox** di Drive (misalnya file AADI & BRIS yang Anda punya).
2. Di GitHub: tab **Actions** → **IDX Financial Bot** → **Run workflow** → **Run workflow**.
3. Tunggu sampai centang hijau (±5–15 menit). Hasilnya:
   - File pindah ke `Emiten/KODE/Financial Update - xxx`
   - Excel `KODE - Financial Data.xlsx` terbentuk
   - Pesan status & laporan muncul di Discord (narasi hanya untuk periode **3Q26 ke atas**)
4. Kalau merah (gagal): klik job yang gagal, salin pesan error terakhir, lalu lihat bagian *Masalah umum*.

## Langkah 8 — Pemicu otomatis Inbox (Google Apps Script)

Supaya file yang Anda upload langsung diproses dalam hitungan menit tanpa menghabiskan jatah GitHub.

1. Buat token GitHub: **Settings (profil) → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   - Repository access: **Only select repositories** → `idx-financial-bot`
   - Permissions → Repository → **Contents: Read and write**
   - Generate, lalu salin token.
2. Buka https://script.google.com → **New project** → hapus isi bawaan → tempel isi `apps_script/InboxWatcher.gs` → simpan.
3. ⚙️ **Project Settings → Script properties → Add**:
   - `ROOT_FOLDER_ID` = ID folder Langkah 2
   - `GITHUB_REPO` = `namaakun/idx-financial-bot`
   - `GITHUB_TOKEN` = token GitHub tadi
4. Kembali ke editor → pilih fungsi **setup** → **Run** → izinkan akses (Advanced → Go to … → Allow).
5. Selesai. Apps Script memeriksa Inbox tiap 5 menit.

## Langkah 9 — Jadwal otomatis

Tidak perlu diatur. Workflow berjalan tiap 2 jam. Scraper IDX berjalan setiap kali di musim laporan
(Mar–Mei, Jul–Sep, Okt–Nov) dan maksimal tiap 12 jam di luar musim. Atur di `config/settings.yaml`.

---

## Pemakaian sehari-hari

| Ingin… | Caranya |
|---|---|
| Menambah laporan manual | Upload ke **Inbox**. Nama ideal: nama asli IDX (`FinancialStatement-2026-III-AADI.xlsx`) atau `AADI_3Q26.pdf`. Bisa juga taruh di subfolder `Inbox/AADI/`. |
| Mengubah watchlist | Edit `_Sistem/watchlist.csv` di Drive (kolom: ticker, nama, sektor). |
| Menambah kata yang dilarang | Edit `_Sistem/style_guide.yaml` di Drive. |
| Menyisipkan konteks kualitatif | Tambah baris di `_Sistem/catatan_analis.txt`: `AADI \| 3Q26 \| kalimat Anda`. |
| Mengirim ulang narasi | Actions → Run workflow → isi `tickers` = AADI, centang `force`, `periods` = 3Q26. |
| Mengubah warna tema | Edit bagian `theme` di `config/settings.yaml` (kode warna hex, default merah Victoria `C00000`). |
| Mengatur pengelompokan komponen | Edit `config/groups.yaml` (kata kunci per kelompok) dan `table.max_groups` di `config/settings.yaml`. |
| Memperbaiki terjemahan label tabel | Tambah baris di bagian `exact` pada `config/labels_en.yaml` (label Indonesia: label Inggris). |
| File masuk `_Tidak Dikenali` | Ganti nama dengan pola `KODE_3Q26.pdf`, pindahkan kembali ke Inbox. |

## Kalau scraper diblok (pesan merah "Scraper IDX diblok" di Discord)

Jalur Inbox tetap berjalan normal. Untuk menjalankan scraper dari komputer/VPS sendiri:

1. Repo → **Settings → Actions → Runners → New self-hosted runner** → ikuti perintah yang ditampilkan di komputer Anda (Windows/Mac/Linux), lalu jalankan `run`.
2. Repo → **Settings → Secrets and variables → Actions → tab Variables → New variable**:
   `COLLECTOR_RUNNER` = `self-hosted`.
3. Komputer itu harus menyala saat jadwal berjalan. Hapus variable ini untuk kembali ke server GitHub.

## Masalah umum

| Gejala | Solusi |
|---|---|
| `invalid_grant` / token error | Pastikan OAuth consent **In production**, ulangi Langkah 4, perbarui secret `GOOGLE_TOKEN`. |
| `DRIVE_ROOT_FOLDER_ID / GOOGLE_TOKEN belum diisi` | Cek nama secret persis sama (huruf besar). |
| Tidak ada pesan Discord | Cek secret `DISCORD_WEBHOOK_URL`; pastikan webhook belum dihapus. |
| "pos wajib tidak ditemukan" | Template emiten berbeda; kirim file Excel-nya ke pengembang untuk penyesuaian pemetaan. |
| Segmen tidak muncul di tabel | Tabel segmen di PDF tidak terbaca atau tidak cocok dengan total Excel; data utama tetap diproses. |
| Apps Script tidak memicu | Cek Script properties dan izin token (Contents: Read and write). Lihat log di menu Executions. |

## Catatan metodologi

- Kuartal murni = kumulatif periode berjalan − kumulatif periode sebelumnya. Pembanding YoY memakai kolom pembanding laporan terbaru (sudah disajikan ulang).
- Operating Profit non-bank = laba kotor − beban penjualan − beban umum & administrasi.
- Mata uang sesuai pelaporan (Rp miliar / USD juta). n.m. = tidak bermakna (basis nol/negatif atau berbalik rugi).
- Data operasional (volume, NPL/NPF, CAR) tidak tersedia di laporan keuangan standar, sehingga belum dibahas.
- Narasi bersifat otomatis berbasis aturan; review beberapa minggu pertama sebelum disebarluaskan.

## Uji coba lokal (opsional, butuh Python)

```
pip install -r requirements.txt
STORAGE=local LOCAL_ROOT=./local_drive DISCORD_DRY_RUN=true python main.py run-all --no-scrape
```
Taruh file contoh di `local_drive/Inbox/`. Hasil "pesan Discord" tersimpan di `.work/discord_outbox/`.

## Struktur kode

| Folder | Isi |
|---|---|
| `bot1_collector/` | Pengenalan file, pemrosesan Inbox, scraper IDX |
| `bot2_extractor/` | Pembaca Excel IDX, pembaca segmen PDF, perhitungan, penulis Excel |
| `bot3_narrator/` | Mesin narasi, gambar tabel, pengiriman |
| `core/` | Konfigurasi, Google Drive, Discord, format angka |
| `config/` | Pengaturan, watchlist, gaya bahasa, catatan analis |
| `apps_script/` | Pemantau Inbox |
| `.github/workflows/` | Jadwal & alur GitHub Actions |

## Opsi tanpa Google Cloud Console (jembatan Apps Script)

Jika secret `BRIDGE_URL` diisi, bot otomatis memakai jembatan Apps Script (`apps_script/DriveBridge.gs`)
alih-alih Google Drive API. Langkah 3, Langkah 4, serta secret `GOOGLE_TOKEN` dan `DRIVE_ROOT_FOLDER_ID` tidak diperlukan.
Secret yang dibutuhkan: `BRIDGE_URL`, `BRIDGE_KEY`, `DISCORD_WEBHOOK_URL`. Batas ukuran file lewat jembatan: 35 MB.
Setiap kali kode `DriveBridge.gs` diubah, buat versi deployment baru (Deploy → Manage deployments → Edit → New version).


## Perubahan versi 2 (ringkas)

- Discord hanya menerima foto tabel + narasi (tanpa lampiran Excel, tanpa pesan status).
- Pesan status kini dicatat di Drive: `_Sistem/log/TANGGAL/`.
- Jadwal: setiap 15 menit pukul 07.00–17.30 WIB. Inbox adalah jalur utama.
- **Scraper IDX v9** (workflow `scraper.yml`, tiap 10 menit di server GitHub) mengisi `Inbox/KODE/` otomatis: laporan keuangan, annual report, pubex, presentasi, siaran pers. Panduan & langkah manual: `docs/panduan_scraper_idx.md`. Scraper lama di dalam pipeline tetap nonaktif (`scraper.enabled: false`).
- Pembanding tahun lalu selalu basis restated; laba inti (continuing) dipisah dari operasi yang dihentikan.
- Validasi otomatis PASS/WARN/FAIL (toleransi 3%); tabel FAIL tidak dikirim. Riwayat ada di sheet **Validasi** pada Excel emiten.
- Banyak emiten dihitung paralel, lalu dikirim berurutan per emiten.
- Laporan yang dulu terkirim tanpa data kuartalan otomatis dikirim ulang satu kali saat data lengkap.
- Kamus pos laporan lintas sektor: `config/line_items.yaml`. Regression test: `tests/run_regression.py`.


## Perubahan versi 3 (ringkas)

- Narasi berbasis *fact registry*: setiap angka tercatat sumbernya; checker dua lapis sebelum kirim.
- Format angka Indonesia (Rp783,6 miliar / Rp4,16 triliun). Label laba mengikuti hierarki baku.
- Penggerak ditentukan nominal, jembatan laba otomatis, deteksi pos berpotensi sekali jadi, efek basis & emiten musiman.
- Laporan yang ditahan dicatat di `_Sistem/NOTIFIKASI - PERLU DICEK.txt`.
- Kasus khusus: rugi ke rugi, koreksi setelah terkirim, beda mata uang, tahun buku non-Desember, ekuitas negatif,
  template baru (tinjau sekali lewat `_Sistem/review_ok.txt`), PDF tanpa Excel, kuota Apps Script.
- Corporate presentation bank (opsional): nama file memuat "presentation/presentasi/investor", mis. `BBCA_9M26_presentation.pdf`.
- Pengaturan baru di `config/settings.yaml` bagian `narrative`, `oneoff`, `review`.

## Perubahan versi 4 (ringkas)

- Narasi: headline bertema, penggerak bruto → penyeimbang → bersih, kata netral untuk biaya, kausalitas berbasis angka,
  jembatan laba (volume vs tarif pajak, pos keuangan vs lain-lain), divergensi kuartalan bank, tanpa spekulasi.
- Kerangka analisis: DuPont, operating leverage, interest coverage, utang bersih/EBITDA, arus kas & capex, siklus konversi kas;
  bank: dekomposisi NII, kredit vs NII vs laba, provisi vs kredit, pembentukan modal internal.
- Tabel: baris PBT/pajak/NCI bank, aturan n.m. per sifat pos, baris kosong & kembar tidak ditampilkan.
- Validasi: kandidat pos tak terpetakan (bank), NCI, Q1+..+Qn = kumulatif, sinyal perubahan struktur grup.
- File baru di `_Sistem`: `struktur.txt`, `makro.txt`, `koreksi.txt`, `usulan_kamus.txt` (dibuat otomatis).
- Notifikasi: entri yang teratasi pindah ke bagian "SUDAH SELESAI".
- Pertumbuhan terkendali: `tests/golden_gate.py` + job "Gerbang mutu" (toleransi 1,5%). Bila gagal, semua laporan ditahan.

## Perubahan versi 5 (ringkas)

- Narasi otomatis lebih bervariasi (variasi pembuka, penghubung, dan penutup per emiten).
- Potensi katalis positif dari RSS Google News (gratis); setiap katalis memuat link sumber dan tanggal.
- Narasi semi-manual lewat chat Claude untuk emiten prioritas (`claude_manual.tickers` di `config/settings.yaml`):
  bot menulis prompt ke `_Sistem/untuk_claude/`, Claude (Project + konektor Google Drive) menyimpan jawaban ke
  `_Sistem/dari_claude/`, bot memeriksa angka & link lalu mengirim. Bila tidak ada jawaban dalam `wait_hours`,
  narasi otomatis yang dikirim. Instruksi Project: `docs/instruksi_project_claude.md`.

## Perubahan versi 6 (ringkas)

- Mode narasi **ringkas** untuk nasabah awam (`narrative.style: "ringkas"` di `config/settings.yaml`, bawaan):
  Ringkasan (mengikuti baris tabel highlight) → Intinya → Yang perlu diketahui (maks. 4 poin) → Yang perlu dipantau.
  Margin ditulis "dari X% menjadi Y%". Ubah ke `"lengkap"` untuk analisis panjang.
- Prompt Claude mengikuti gaya yang sama.
- Perbaikan: huruf kapital nama segmen berbahasa Inggris, kalimat pajak yang terlihat bertentangan,
  pertumbuhan > 100% ditulis nominal.

## Perubahan versi 7 (format highlight + penyebab)

- **Tabel gambar baru (6 kolom):** kumulatif tahun lalu | kumulatif kini | YoY | kuartal sebelumnya | kuartal kini | QoQ.
  Kolom kuartal tersembunyi otomatis bila laporan kuartal sebelumnya belum ada.
  - Alur laba rugi utuh: semua segmen pendapatan dan komponen beban; rincian non-operasi hanya muncul bila melonjak.
  - Panah ▲/▼ berwarna menurut polaritas (beban naik = merah, pos netral = abu-abu); margin & rasio dalam bps.
  - Blok hijau lembut: segmen penggerak utama, komponen yang berubah >= 15% dan >= 5% dari induknya, serta lonjakan
    pos lain (pajak, beban usaha, pencadangan, neraca, arus kas). Aturan di `config/settings.yaml` bagian `highlight`.
  - Neraca ringkas (YtD & QoQ) dan arus kas ringkas ikut ditampilkan. Catatan kaki: 1 baris sumber + 1 catatan penting.
- **Excel:** sheet periode memakai format yang sama dengan gambar; rasio lengkap pindah ke sheet `Analisis`;
  sheet `Data` dan `Validasi` tetap ada.
- **Bukti penyebab dari catatan PDF** (`bot2_extractor/notes.py`): rekonsiliasi pajak, rincian pendapatan lain,
  beban umum, beban pencadangan, dan pos besar arus kas investasi/pendanaan. Tabel catatan hanya dipakai bila
  totalnya cocok dengan angka laporan laba rugi Excel (toleransi 0,5%). Untuk bank, rincian pendapatan
  operasional lain diambil dari catatan (mis. pendapatan berbasis jasa, keuntungan surat berharga, pemulihan).
- **Narasi format v7** (`narrative.style: "highlight"`, bawaan): Highlight → 3 paragraf narasi tanpa sub-judul yang
  menjelaskan penyebab → katalis → Hal yang perlu diperhatikan. Pola angka: "mengalami kenaikan sebesar X% YoY
  menjadi [nilai] di 9M26", persentase lanjutan dalam kurung bertanda (+8,0%), tanpa angka pembanding dalam kurung.
- **Antrean narasi Claude:** prompt memuat tabel baru (★ = baris blok hijau), BUKTI PENYEBAB, dan daftar angka resmi
  yang lebih lengkap (nilai, selisih, persen bertanda/tanpa tanda, bps). Format kecil dirapikan otomatis
  (mis. sub-judul "Narasi" dihapus). Bila jawaban ditolak, bot membuat `KODE_PERIODE_PERBAIKAN.md` di
  `_Sistem/untuk_claude`; cukup ketik lagi "proses antrean narasi". Setelah terkirim, file prompt dipindah ke
  `_Sistem/untuk_claude/_selesai`. Instruksi Project terbaru: `docs/instruksi_project_claude.md`.
- **Gerbang mutu** (diperbarui v7.3): penyimpangan sampai 5% lolos, 5-8% lolos dengan tanda di log, di atas 8% gagal (`learning.gate_pct`, `learning.warn_pct`).

## Perubahan versi 7.1 (rilis tepat waktu & minim tertahan)

- **Detak jantung 15 menit** (`.github/workflows/jadwal.yml`): satu job yang memicu pipeline tepat setiap 15 menit
  pada 07.00-17.30 WIB dan menyambung dirinya sendiri tiap 5,5 jam. Cron bawaan GitHub (yang sering telat berjam-jam
  dan pernah mengirim pukul 03.00 WIB) tidak dipakai lagi di pipeline; cron per jam hanya menghidupkan ulang rantai.
  Mulai pertama kali: Actions > "Jadwal (detak jantung 15 menit)" > Run workflow.
- **Jam kirim** (`send_window`): pesan Discord hanya dikirim 07.00-17.30 WIB (run manual dengan `force` boleh kapan saja).
- **Tenggat Claude** (`claude_manual`): menunggu maks. 2 jam, tidak melewati 16.45 WIB; laporan sore/malam bertenggat
  besok 09.00 WIB. Lewat tenggat = narasi otomatis.
- **Perbaikan otomatis jawaban Claude** sebelum menolak: angka yang beda pembulatan diganti angka resmi, format lama
  (Ringkasan / "Hal yang perlu dicermati") diubah ke format baru, bagian kecil berisi angka karangan dipangkas, dan
  maksimal 3 kalimat tak terverifikasi dibuang. Daftar angka resmi kini mencakup semua angka hitungan bot
  (termasuk YoY kuartalan, rasio di sheet Analisis, selisih bps).
- **Siklus perbaikan**: bila tetap ditolak, `KODE_PERIODE_PERBAIKAN.md` memuat saran angka resmi terdekat untuk
  tiap pelanggaran. `_Sistem/STATUS ANTREAN.md` menunjukkan apa yang perlu dikerjakan dan tenggatnya; cukup ketik
  "proses antrean narasi".


## v7.3 - PBV & tabel ringkas yang terbaca di HP

- **PBV terkini** di gambar tabel dan Excel: harga penutupan / (ekuitas induk x kurs / jumlah saham tercatat).
  Ekuitas dari laporan terbaru yang sudah terbit pada tanggal harga (tidak melihat ke depan). Laporan USD memakai kurs
  yang dicantumkan laporan; bila tidak ada, kurs JISDOR BI pada tanggal harga (dengan catatan kaki).
- Sumber harga: file harian `GetStockSummary-YYYYMMDD.json` di folder Drive (GitHub Secret `MARKET_FOLDER_ID`),
  **hanya dibaca**; diringkas ke cache `_Sistem/harga_saham.json`. Tanpa secret ini PBV dilewati.
- Rasio margin tidak lagi ditampilkan di tabel (tetap dihitung untuk narasi); bagian "Valuation" hanya berisi PBV.
- Lebar kolom mengikuti panjang teks agar terbaca tanpa zoom; catatan kaki mengikuti ukuran huruf tabel dan ditandai
  bintang (`*`, `**`) pada baris yang dirujuk. Pengaturan: `table.font_boost_pt`, `table.width_factor`,
  `table.footnote_scale`, `table.label_chars`.
- Perbaikan kuartalan: segmen baru di tengah tahun tidak lagi tergabung ke "Others".

## v8 - Narasi poin ringkas

- `narrative.style: "poin"` (bawaan): judul, 5-6 poin highlight, **Perlu diperhatikan**, catatan kaki bernomor pangkat.
  Pola "naik sebesar X% YoY menjadi [nilai]", kontribusi komponen (0-100%), jembatan laba untuk laba bersih,
  satu poin kuartalan (QoQ), satu poin neraca. Kode: `bot3_narrator/narrative_v8.py`.
- Angka dari luar laporan keuangan (dokumen perusahaan, berita) hanya boleh di kalimat bernomor pangkat, dan nomornya
  wajib ada di catatan kaki dengan link atau nama dokumen (`facts.footnote_problems`, `facts.unsourced`).
- Pertanyaan "kenapa" per sektor: `config/pertanyaan_sektor.yaml` (dipakai prompt antrean Claude dan ekstraksi dokumen).
- Prompt antrean Claude memakai format poin, daftar pertanyaan sektor, dan fakta dokumen perusahaan (bila ada).

## v8 - Dokumen pendukung (annual report, paparan publik, presentasi)

- Taruh PDF di `Inbox`. Nama/isi yang mengandung "annual report", "laporan tahunan", "public expose", "paparan publik",
  "presentation", "siaran pers" dsb. dikenali sebagai dokumen pendukung, dicocokkan ke kode saham, lalu dipindah ke
  `Emiten/KODE/Dokumen Pendukung` dan masuk antrean `_Sistem/antrean_ekstrak.json`.
  Antrean ditulis dua workflow yang bisa jalan bersamaan; `core/antrean.py` menggabungkan perubahan keduanya saat menyimpan
  (uji: `python tests/test_antrean.py`).
- Workflow **Ekstrak dokumen pendukung** (`.github/workflows/ekstrak.yml`, perintah `python main.py ekstrak`) dipicu
  Apps Script `InboxWatcher.gs` tiap 5 menit, 24 jam. Satu permintaan Gemini per dokumen (PDF utuh). Kuota habis
  (HTTP 429) = antrean menunggu sampai `retry_after`, lalu dicoba lagi otomatis.
- Gemini hanya mengambil informasi di luar laporan keuangan (harga, volume, target, aksi korporasi, proyek, regulasi,
  strategi, risiko) dengan halaman dan kutipan asli. **Setiap kutipan dicocokkan kode ke teks asli halaman PDF**, dan
  angka di kalimat wajib ada di kutipan; yang tidak cocok tidak dipakai narasi.
- Hasil: `<nama>.facts.json` per dokumen dan `_indeks.json` per emiten. Narasi memakai fakta yang relevan dengan tahun
  periode (atau bersifat ke depan), dengan nomor pangkat dan sumber "Paparan Publik AADI, 06/03/2026, slide 12".
- GitHub Secret baru: `GEMINI_API_KEY` (opsional `GEMINI_MODEL`; kosong = model "flash" terbaru dipilih otomatis).

## v8 - Spreadsheet per rilis (rumus hidup)

- Tiap rilis (emiten + periode) mendapat Google Sheet sendiri di `Publik/KODE/` ("siapa saja dengan link: lihat",
  unduh/salin/cetak dimatikan untuk pelihat). Link-nya ikut di pesan Discord.
- Isi: **Tabel** (sama dengan gambar, semua sel rumus), **Analisis** (margin, kontribusi komponen, jembatan laba YoY
  & QoQ, rekonsiliasi komponen = total), **Penyesuaian** (pos sekali terjadi + tarif pajak tanpa pos itu),
  **Historis PBV** (BVPS & PBV berupa rumus), **Rincian Lengkap**, **Data** (angka laporan apa adanya).
- Kode: `bot2_extractor/release_book.py`; publikasi: `storage.publish_sheet` (aksi `publish_sheet` di `DriveBridge.gs`).
- Pengaturan: `spreadsheet.publish`, `spreadsheet.folder`.

## v8 - Perintah slash Discord: /pdf, /word, /excel

- `/pdf kode:AADI [periode:3Q26]` -> tabel ringkas + highlight (PDF); `/word` -> sama dalam Word; `/excel` ->
  spreadsheet dengan rumus. Periode boleh `1Q26`, `9M26`, `FY25`; kosong = terbaru. Periode tak tersedia -> bot
  membalas daftar periode yang ada. Hanya di channel yang tersambung webhook rilis; semua anggota server boleh memakai.
- Alur: Discord -> Cloudflare Worker (`cloudflare/worker.js`, verifikasi + balasan "sedang diproses") -> GitHub
  workflow `perintah.yml` (`python main.py perintah`) -> file dibalas lewat token interaksi (tanpa token bot).
- PDF/Word memakai narasi yang sama dengan yang terkirim ke Discord (`<KODE>_<periode>_terkirim.json` di folder periode).
- Pendaftaran perintah: workflow **Daftarkan perintah Discord** (sekali). Secrets: `DISCORD_APP_ID`, `DISCORD_BOT_TOKEN`.
