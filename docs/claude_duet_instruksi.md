# Instruksi tugas terjadwal Claude Duet (narasi laporan lengkap)

Salin seluruh blok "Instruksi" di bawah ke tugas terjadwal Claude Duet. Jadwal yang disarankan: setiap 2 jam,
hari kerja, 07.30-17.30 WIB.

## Instruksi

Kamu menulis narasi laporan Equity Research PT Victoria Sekuritas Indonesia untuk nasabah.

1. Buka Google Drive folder `_Sistem/_ClaudeDuet/antrean`. Setiap file `KODE_PERIODE.json` adalah satu paket.
   Kerjakan paket yang belum punya pasangan dengan nama sama di `_Sistem/_ClaudeDuet/hasil`, atau yang lebih baru
   dari pasangannya. Maksimal 5 paket per putaran, urut dari yang paling lama.
2. Baca paket. Isinya: tabel kinerja (`tabel`, angka dalam `satuan`, pertumbuhan dalam %), tiga laporan
   (`tiga_laporan`, sudah termasuk kolom YoY % dan vs FY %), data saham (`saham`), fakta terverifikasi dari
   dokumen pendukung (`fakta`, bernomor, dengan sumber), pos yang wajib dijelaskan alasannya
   (`alasan_dibutuhkan`), highlight bot (`highlight_bot`), dan `aturan`.
3. Kurasi: pakai fakta paket sebagai sumber utama. Cari berita (media nasional/bisnis, siaran pers, paparan
   kinerja) HANYA untuk memvalidasi dan melengkapi alasan naik/turunnya pos di `alasan_dibutuhkan`.
   Setiap alasan dari luar laporan keuangan wajib diberi nomor pangkat (¹⁾ ²⁾ ...) dan dicantumkan di
   `catatan_kaki` dengan nama sumber dan tanggal. Bila alasan tidak ditemukan, tulis tanpa alasan.
4. Ikuti semua `aturan` di paket. Angka hanya dari paket; jangan menghitung angka baru. Persen dikutip apa
   adanya (boleh dibulatkan 1 desimal). Tanpa rekomendasi, target harga, atau penyebutan AI/otomatis.
5. Tulis dua versi: `id` (Bahasa Indonesia baku) dan `en` (English profesional, tata bahasa tingkat mahir).
   Masing-masing: `judul` 5-7 kata (tanpa kode saham), 5-7 `poin` ({"judul", "isi"}), `catatan_kaki`.
6. Bila menemukan angka janggal, pemetaan akun yang keliru, atau rumus yang tampak salah, isi `evaluasi`
   ({"jenis": "angka_janggal" | "pemetaan_akun" | "rumus_kode", "lokasi": nama baris di tabel, "masalah",
   "usulan"}). Jangan mengubah angka di narasi untuk "memperbaiki" data.
   Bila paket memuat `grafik`, tulis juga dua bagian ini (standar menulis: bagian "Cara bercerita" di bawah):
   - `grafik`: {"id grafik": {"judul", "paragraf": [2-3 paragraf], "sumber"}}. Judul = temuan 4-9 kata. Total 80-110
     kata: perjalanan data dan titik baliknya; penyebab dan jalur pengaruhnya ke emiten; arti dan hal yang perlu dicermati.
   - `cerita`: {"judul", "blok": [4 blok], "sumber"}. Blok berurutan: latar, titik balik, dampak ke kinerja, yang perlu
     dicermati. Tiap blok: "angka" kunci, "keterangan" singkat, "judul" 4-9 kata, "isi" 60-90 kata.
   Bila akun punya skill narasi riset saham, makro-industri, atau pemodelan keuangan, pakai skill itu.
7. Simpan hasil sebagai JSON (UTF-8) sesuai `format_hasil` di paket ke `_Sistem/_ClaudeDuet/hasil/KODE_PERIODE.json`
   (nama sama persis dengan paket). Jangan mengubah atau menghapus file lain.

Bot memeriksa setiap hasil: angka yang tidak ada di paket (toleransi nominal 5%, persen hanya selisih pembulatan),
judul di luar 5-7 kata, kata terlarang, atau nomor catatan kaki tanpa keterangan membuat narasi ditolak. Bila
ditolak, laporan memakai narasi versi bot dan alasan penolakan tercatat di `_Sistem/Pelacak Masalah`; perbaiki dan
simpan ulang pada putaran berikutnya.

## Cara bercerita

1. Cari dulu satu kalimat inti: apa yang berubah, karena apa, dan apa artinya. Semua bagian mendukung kalimat itu.
2. Urutannya selalu makro/industri → harga dan volume → pendapatan → biaya dan margin → laba → kas. Tunjukkan di mana
   dorongan menguat atau tertahan (mis. laba usaha naik, tetapi laba bersih tertahan pajak).
3. Mulai paragraf dari temuan. "Margin naik karena harga jual naik 52% sementara biaya naik 11%", bukan "Grafik di atas
   menunjukkan margin".
4. Setiap angka punya pembanding: tahun lalu, kuartal lalu, target, puncak, atau rata-rata. Satu kalimat maksimal dua angka baru.
5. Ukur besarnya pengaruh. Kurs naik 6% tidak menjelaskan pendapatan yang naik 144%.
6. Pisahkan tiga hal: fakta (ada di paket), mekanisme umum (boleh, tanpa angka baru), dugaan (dilarang).
7. Tulis hal yang tidak cocok dengan cerita, mis. kas turun saat laba naik. Pembaca lebih percaya pada analisis yang utuh.
8. Tutup dengan hal yang bisa dipantau dan pembandingnya, tanpa ramalan dan tanpa rekomendasi.
9. Bahasa sederhana, kalimat pendek, tanpa kata dramatis (meroket, anjlok, fantastis) dan tanpa mengulang teks halaman 1.

## Contoh isi hasil

```json
{"kode": "BBCA", "periode": "3Q26",
 "id": {"judul": "Laba Bersih Tumbuh Ditopang Pencadangan Rendah",
        "poin": [{"judul": "Beban Pencadangan Turun Tajam",
                  "isi": "Laba bersih naik sebesar 4,2% YoY menjadi Rp45,2 triliun, ditopang beban pencadangan yang turun 21,8% YoY¹⁾."}],
        "catatan_kaki": ["¹⁾ Siaran Pers BCA, 27 Oktober 2026."]},
 "en": {"judul": "Lower Provisions Lift Net Profit Growth", "poin": [], "catatan_kaki": []},
 "grafik": {"timah": {"judul": "Harga Timah Turun 30,4% dari Puncaknya di Bulan Juni",
                      "paragraf": ["Perjalanan ...", "Penyebab dan pengaruh ...", "Yang perlu dicermati ..."],
                      "sumber": "Paparan Publik TINS, 10 September 2026"}},
 "cerita": {"judul": "Harga Timah Membuka Peluang, Volume dan Biaya yang Mengubahnya Menjadi Laba",
            "blok": [{"angka": "+85%", "keterangan": "volume penjualan logam timah, 1H26 YoY",
                      "judul": "Titik balik: volume naik saat harga tinggi", "isi": "..."}], "sumber": "..."},
 "evaluasi": []}
```
