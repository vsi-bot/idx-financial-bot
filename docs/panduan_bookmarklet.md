# Panduan Bookmarklet "Ambil Dokumen IDX"

IDX memblokir semua server cloud (GitHub, Google, Cloudflare), tetapi tidak memblokir browser Anda. Bookmarklet ini
dijalankan **oleh Anda di browser Anda sendiri**: Anda yang membuka IDX (dan mengeklik verifikasi Cloudflare bila
muncul), bookmarklet yang mencari dan mengunduh dokumennya.

- Tidak ada yang dipasang (hanya sebuah bookmark), tidak ada pengaturan laptop yang diubah.
- Tidak menyimpan atau mengirim kunci/password; hanya membaca data publik idx.co.id; tidak mengirim apa pun ke server lain.
- File diunduh dengan nama yang dikenali Bot 1. Setelah diseret ke Drive › Inbox, Bot 1/2/3 berjalan seperti biasa.

## Memasang (sekali saja, ±2 menit)
1. Buka file `tools/bookmarklet/bookmarklet.txt` (atau file yang dikirim Claude), pilih semua isinya (Ctrl+A), salin (Ctrl+C).
2. Di Chrome, tampilkan bilah bookmark: **Ctrl+Shift+B**.
3. Klik kanan bilah bookmark → **Add page…** (Tambahkan halaman).
4. **Name**: `Ambil Dokumen IDX`. **URL**: tempel (Ctrl+V) isi tadi (diawali `javascript:`). → **Save**.

Firefox: klik kanan bilah bookmark → **Add Bookmark…** → isi Name dan URL dengan cara yang sama.

## Memakai
1. Buka **https://www.idx.co.id** seperti biasa. Bila muncul kotak **"Verify you are human"**, klik kotaknya.
2. Setelah halaman IDX tampil, klik bookmark **Ambil Dokumen IDX**. Panel merah muncul di kanan atas.
3. Pilih tugas (satu tugas berjalan pada satu waktu; semua memakai catatan yang sama sehingga tidak bentrok/dobel):
   - **Update rutin (10 hari)**: emiten terdaftar; pengumuman 10 hari terakhir (annual report, pubex, presentasi,
     siaran pers) + laporan keuangan 2 periode terakhir. Emiten yang sudah punya Excel tidak dicek lagi.
   - **Emiten baru (N)**: emiten yang baru masuk daftar (rebalancing). **Satu emiten sampai lengkap dulu**: semua
     dokumennya 5 tahun dari yang terbaru ke yang terlama, baru pindah ke emiten berikutnya. Emiten yang sudah lengkap
     otomatis pindah ke Update rutin. Emiten yang ditambahkan lewat **Daftar emiten** otomatis masuk antrean ini.
   - **Isi mundur (100 file)**: sama (per emiten, terbaru → terlama), untuk semua emiten. Klik berulang; tiap klik
     melanjutkan dari emiten terakhir.
   - Lampiran yang tidak penting dilewati: surat pengantar, checklist, surat pernyataan, versi publikasi ringkas, file
     XBRL/zip, laporan keberlanjutan. Yang diambil: Excel laporan keuangan, PDF laporan keuangan lengkap, **opini/laporan
     auditor independen** bila diunggah terpisah, annual report, materi pubex/presentasi, siaran pers.
   - **Status**, **Daftar emiten**, **Sinkron riwayat** (lihat di bawah).
4. Chrome mungkin bertanya **"Download multiple files?"** → pilih **Allow**.
5. Seret file dari folder **Download** ke **Google Drive › Inbox** (boleh sekaligus banyak).

Tips: bila laptop memasang **Google Drive for desktop**, atur Chrome (Settings › Downloads › Location) ke folder
`Inbox` di Google Drive agar langkah 5 tidak perlu.

## Mengubah daftar emiten (dari Excel)
1. Di Excel, blok **kolom kode saham saja** (boleh ikut judul kolom "Kode"), lalu **Ctrl+C**.
2. Di panel bookmarklet klik **Daftar emiten** → klik kotak teks → **Ctrl+A** → **Ctrl+V** → **Simpan**.
3. Panel menampilkan jumlah emiten yang tersimpan. Daftar ini tersimpan di browser ini; **Kembalikan ke bawaan**
   memakai lagi 50 emiten bawaan.

Agar emiten baru juga **dianalisis** Bot 2/3 (bukan hanya disimpan), tambahkan juga ke `_Sistem/watchlist.csv` di Drive
(kolom `ticker,nama,sektor,musiman,narasi_mulai`; `narasi_mulai` opsional, mis. `FY26` = data tetap diolah
tetapi narasi Discord emiten itu baru dikirim mulai FY26; kosong = ikut `narrate_from` di settings): siapkan di Excel, **File › Save As › CSV UTF-8**, beri nama `watchlist.csv`, lalu
di Drive klik kanan file `_Sistem/watchlist.csv` lama › **File information › Manage versions › Upload new version**
(jangan unggah sebagai file baru, agar tidak ada dua file bernama sama). Emiten di luar watchlist bot: laporan
keuangannya tetap disimpan tetapi tidak dianalisis, dan dokumen pendukungnya masuk `Inbox/_Tidak Dikenali`.

## Aturan tahun dokumen (bergeser otomatis tiap tahun)
| Jenis | Patokan | Diambil (Des 2026) | Mulai 2027 |
|---|---|---|---|
| Laporan keuangan (Excel, PDF lengkap, opini auditor) | periode | 5 tahun (1Q21 …) | 5 tahun (1Q22 …) |
| Annual report | tahun buku | FY2024 & FY2025 | FY2025 & FY2026 |
| Pubex | tahun buku | 2024 & 2025 | 2025 & 2026 |
| Presentasi & siaran pers | tahun terbit | 2025 & 2026 | 2026 & 2027 |

Tahun buku pubex diambil dari judul bila tertulis ("tahun buku 2024"); selain itu tahun terbit − 1. Nama file pubex/annual
report dari bookmarklet memuat penanda `TB2024`. Aturan yang sama dipakai bot (`core/aturan_dokumen.py`): dokumen di luar
aturan yang masuk Inbox dipindah ke `_Dibuang/KODE/`. File lama di Drive dibersihkan lewat workflow manual
**Bersihkan dokumen lama (ke _Dibuang)**: jalankan dulu mode `cek` (daftar saja), lalu `pindahkan` + ketik `YA`.
Tidak ada yang dihapus; isi `_Dibuang` bisa dicek lalu dihapus manual.

## Riwayat Dokumen & sinkron (agar tidak dobel)
- Bot 1 membuat spreadsheet privat **`_Sistem/Riwayat Dokumen`** dari isi Drive (diperbarui otomatis, paling lambat
  tiap 6 jam; ±30 menit setelah ada file baru):
  - **Per Emiten**: ✓ per periode laporan keuangan (1Q21 …) dan annual report (AR2021 …), plus jumlah dokumen pendukung.
  - **Dokumen Pendukung**: daftar file per emiten. **Kunci**: kode ringkas untuk bookmarklet.
- Di bookmarklet klik **Sinkron riwayat** → buka sheet **Per Emiten**, **Ctrl+A**, **Ctrl+C** → tempel → **Simpan**.
  Semua yang bertanda ✓ tidak akan diunduh lagi. Boleh juga menyalin sheet itu ke Excel, menandai sendiri (isi sel
  dengan ✓ atau 1 = tidak perlu diambil; kosong, `-` atau `0` = belum ada), lalu tempel dari Excel.
- Bookmarklet juga mengingat sendiri file yang pernah diunduhnya di browser ini.
- Laporan keberlanjutan (sustainability report) dan lampirannya **tidak diambil**. Pengumuman gabungan "Laporan
  Tahunan dan Laporan Keberlanjutan" tetap diambil bagian annual report-nya saja.
- Bot 1 membuang dokumen pendukung kembar berdasarkan nama **dan isi file** (nama beda, isi sama → `Inbox/_Duplikat`).

## Yang terjadi di Drive
- Laporan keuangan → folder periode emiten (sebelum 2025 diarsipkan otomatis oleh Bot 1). File kembar dibuang otomatis.
- Dokumen pendukung terbaru → `Emiten/KODE/Dokumen Pendukung` dan diekstrak Gemini.
- Dokumen pendukung lama (nama diawali `ARSIP`) → `Emiten/KODE/Dokumen Pendukung/Arsip`, tidak diekstrak.
- Dokumen pendukung yang sudah ada → `Inbox/_Duplikat`.

## Bila ada masalah
- **"IDX meminta verifikasi"**: tekan F5, klik kotak verifikasi, lalu klik bookmark lagi.
- **Watchlist berubah**: pakai tombol **Daftar emiten** (tidak perlu memasang ulang bookmark).
- **Mulai dari nol** (mis. pindah browser): catatan "sudah diunduh" tersimpan per browser; di browser baru semua dianggap
  belum diunduh. Aman: laporan kembar dibuang Bot 1, dokumen pendukung kembar masuk `_Duplikat`.
