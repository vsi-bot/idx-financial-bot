# Panduan Scraper IDX (v9)

Scraper berjalan **di server GitHub**, bukan di laptop/PC kantor. Tidak ada yang dipasang di komputer Anda dan
Windows Defender tidak disentuh.

## Cara kerja singkat

- Tiap **10 menit** (menit :03, :13, :23, ...) pada **07.00–17.30 WIB**, bot mengecek IDX:
  - pengumuman 2 hari terakhir: annual report, public expose, presentasi, siaran pers;
  - daftar laporan keuangan untuk emiten watchlist yang belum lapor (Excel + PDF).
- File baru diperiksa (benar PDF/XLSX, ukuran wajar, tanpa makro), lalu disimpan ke `Inbox/KODE/`.
  Bot 1 memindahkannya seperti biasa: laporan keuangan → folder periode, dokumen lain → `Dokumen Pendukung`.
- Bila Cloudflare memblokir: Tahap 1 (curl_cffi) → Tahap 2 (Camoufox) → Tahap 3 (layanan scraping, opsional,
  hanya untuk file yang tertunda ≥20 menit, maks. 40 request/hari). Diblokir 3 putaran berturut-turut → bot
  pindah ke server GitHub baru (IP baru).
- **Isi mundur otomatis 5 tahun**: dokumen lama emiten watchlist (laporan keuangan sejak 1Q21, annual report,
  pubex, presentasi, siaran pers) diambil pelan-pelan dari yang **terbaru ke yang terlama**, memakai sisa kapasitas
  setelah dokumen baru (maks. 12 cek + 20 file per putaran, tanpa Tahap 3). Perkiraan selesai ±2–4 hari kerja.
  - Laporan keuangan periode 2025 ke atas → `Inbox/KODE/` (diolah Bot 1/2, narasi tidak dikirim karena di bawah 3Q26).
  - Laporan keuangan sebelum 2025 → langsung ke `Emiten/KODE/Financial Update - xQyy` (arsip).
  - Annual report tahun buku terakhir dan dokumen pendukung ≤180 hari → `Inbox/KODE/` (diekstrak Gemini).
  - Dokumen pendukung lebih lama → `Emiten/KODE/Dokumen Pendukung/Arsip` (tidak masuk antrean Gemini).
  - File >35 MB (sebagian annual report) tidak bisa lewat jembatan Drive; tercatat "gagal" di sheet Antrean.
  - Pengaturan: `idx_scraper.backfill` di `config/settings.yaml` (`enabled: false` untuk berhenti, `years` untuk rentang).
- **Mode tes** (bawaan): progres dikirim ke Discord tiap putaran. **Mode produksi**: hanya file baru + peringatan.
- **Peringatan** dikirim bila file belum masuk Inbox 45 menit setelah terbit, atau bila IDX tidak terbaca 45 menit.
- Semua tercatat di Google Sheet **`_Sistem/Progres Scraper IDX`** (privat): Status Emiten, Riwayat Run,
  Riwayat File (termasuk menit sejak terbit), Antrean, Isi Mundur (kemajuan per emiten & jenis).

## Langkah manual (sekali saja)

### 1. Gabungkan PR
1. Buka repo di GitHub → tab **Pull requests** → PR "Scraper IDX v9".
2. Klik **Files changed** bila ingin melihat isinya, lalu **Merge pull request** → **Confirm merge**.

### 2. Perbarui jembatan Drive (DriveBridge.gs)
Diperlukan agar spreadsheet progres tetap **privat**. Tanpa langkah ini scraper tetap jalan, hanya spreadsheet
progres yang tidak dibuat (bot tidak akan membuatnya publik).
1. Buka https://script.google.com → project Apps Script bot (yang berisi `InboxWatcher.gs` dan `DriveBridge.gs`).
2. Buka file `DriveBridge.gs` di GitHub (`apps_script/DriveBridge.gs`) → tombol **Copy raw file**.
3. Di Apps Script: buka `DriveBridge.gs`, pilih semua isinya (Ctrl+A), tempel (Ctrl+V), lalu **Save** (Ctrl+S).
4. **Deploy** → **Manage deployments** → ikon pensil pada deployment yang ada → **Version: New version** → **Deploy**.
   URL Web App tetap sama, jadi `BRIDGE_URL` tidak perlu diubah.

### 3. Buat channel & webhook Discord khusus progres (disarankan)
Agar progres tiap 10 menit tidak membanjiri channel rilis yang dilihat bos dan anggota server.
1. Di Discord: buat channel baru, misalnya `#scraper-idx`, lalu atur **privat** (hanya Anda/tim teknis).
2. Klik ikon gerigi channel → **Integrations** → **Webhooks** → **New Webhook** → **Copy Webhook URL**.
3. Di GitHub repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:
   - Name: `DISCORD_WEBHOOK_SCRAPER`
   - Secret: tempel URL webhook → **Add secret**.
   Tanpa secret ini, progres dikirim ke channel rilis (`DISCORD_WEBHOOK_URL`).

### 4. (Opsional) Tahap 3: layanan scraping
Hanya dipakai bila server GitHub diblokir terus. Bisa dilewati dulu dan ditambahkan nanti bila Riwayat Run sering
menunjukkan "diblokir".
1. Daftar akun gratis di ScraperAPI (bawaan), ScrapingBee, atau ZenRows. **Jangan pasang kartu kredit.**
   Kuota gratis tiap layanan berbeda dan bisa berubah; cek di situs masing-masing.
2. Salin API key dari dashboard layanan.
3. GitHub → Settings → Secrets and variables → Actions → **New repository secret**:
   Name `SCRAPER_API_KEY`, Secret = API key.
4. Bila memakai ScrapingBee/ZenRows, ubah `tahap3_provider` di `config/settings.yaml` (lihat langkah 7).

### 5. Nyalakan scraper
1. GitHub → tab **Actions** → **Scraper IDX (tiap 10 menit)** → **Run workflow** → mode `loop` → **Run workflow**.
2. Setelah itu bot jalan sendiri tiap hari (dihidupkan jadwal per jam dan menyambung dirinya sendiri).
3. Dalam ±15 menit, cek:
   - pesan progres di Discord (channel langkah 3);
   - Google Drive `_Sistem/Progres Scraper IDX` (spreadsheet) dan folder `Inbox/KODE/`.

### 6. Membaca pesan progres
- **Cloudflare ✅ lolos · Tahap 1** → kondisi terbaik.
- **⚠️ sebagian / Tahap 2** → Tahap 1 diblokir, browser stealth berhasil.
- **⛔ diblokir** → semua tahap gratis gagal pada putaran itu; bot mencoba lagi dan pindah server otomatis.
- **Status emiten**: `lengkap` (semua file baru sudah di Inbox), `sebagian`, `belum`.

### 7. Pindah ke mode produksi (setelah masa tes)
1. GitHub → buka `config/settings.yaml` → ikon pensil (**Edit**).
2. Di bagian `idx_scraper`, ubah `mode: "tes"` menjadi `mode: "produksi"`.
3. **Commit changes**. Berlaku di rantai berikutnya (paling lambat ±5,5 jam; atau jalankan ulang langkah 5).

### 8. Mematikan scraper
`config/settings.yaml` → `idx_scraper` → `enabled: false` → Commit. Atau Actions → workflow → **⋯** → **Disable workflow**.

## Keamanan
| Hal | Pengamanan |
|---|---|
| Laptop/PC kantor | Tidak dipakai sama sekali |
| Tempat kode jalan | Server sementara GitHub, dihapus otomatis setiap selesai |
| Rahasia (Drive, Discord, API key) | Hanya di GitHub Secrets; tidak pernah ditulis ke log (API key disensor) |
| Tujuan koneksi | Hanya `https://www.idx.co.id`; URL lain ditolak kode. TLS selalu diverifikasi, tanpa proxy gratisan |
| Layanan Tahap 3 | Hanya menerima URL publik IDX; tanpa cookie/token lain; kuota harian dibatasi |
| File unduhan | Dicek tipe asli (PDF/XLSX), ukuran, makro ditolak; tidak pernah dibuka atau dijalankan |
| Paket Python | Versi & hash dikunci (`requirements-scraper.txt`, `--require-hashes`) |
| GitHub Actions | Action dikunci ke commit SHA; izin token minimal (`contents: read`, `actions: write` untuk menyambung) |
| Spreadsheet progres | Privat (tidak dibagikan) |

Disarankan juga: aktifkan **2FA** di akun GitHub, dan di repo → Settings → Actions → General →
"Fork pull request workflows from outside collaborators" pilih **Require approval for all outside collaborators**.

## Bila ada masalah
- **Tidak ada pesan progres**: cek Actions → Scraper IDX → run terakhir → log langkah "Jalankan scraper".
- **Spreadsheet tidak muncul**: langkah 2 belum dilakukan (catatan "publish_sheet_private" di log).
- **File berstatus gagal** di sheet Antrean: unggah manual ke `Inbox/KODE/`.
- **Struktur API IDX berubah** (ditemukan 0 terus padahal ada rilis): kirim log run terakhir ke Claude.
