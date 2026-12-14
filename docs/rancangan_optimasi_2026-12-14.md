# Rancangan optimasi bertahap (dari log 14 Des 2026)

Lanjutan `rancangan_optimasi.md`. Dasar: `data/log/fu-2026-12-14.log`, `metrik.jsonl`, `error.log`
(run 06:48-09:32). Angka bertanda **(perkiraan)** belum diukur; sisanya hasil ukur.

## 1. Hasil hari ini

| | Shopee | TikTok |
|---|---|---|
| Pesanan diproses / terkirim | 246 / 227 (92%) | 52 / 50 |
| Median / p90 per pesanan | 36,8 / 52,3 dtk | 25,6 / 29,6 dtk |
| Waktu kerja pesanan (semua jalur) | 171 menit | 21 menit |
| Jeda acak | 53 menit | 11 menit |
| Belum terkirim | 8 sudah dihubungi, 5 tak layak, 5 kotak chat tidak ada, 1 tidak pasti | 2 sudah ada |

Macet 1, captcha 0. Perbandingan 9 Des (Shopee): median 33,9, p90 69,7. Ekornya membaik, median belum.

## 2. Temuan

1. **Percepatan yang sudah dibangun mati.** Run hari ini `tab_siap_shopee=false`, `tab_siap_tiktok=false`
   (`data/performa.json` hanya berisi `paralel`). `tunggu_kolom_cari` Shopee median 16,8 dtk, total 72 menit,
   **42% waktu pesanan Shopee**. Uji baca-saja 11 Des: 18-27 dtk menjadi 3,8-7,1 dtk (Shopee), 10-14 menjadi
   3,7-4,8 dtk (TikTok).
2. **Selesainya run ditentukan akun2.** akun2 punya 6 toko, akun1 4 toko, dan satu akun tidak bisa diparalelkan.
   akun1 selesai 08:24, akun2 09:16. Menambah `paralel_shopee` tidak membantu; hanya kecepatan per pesanan.
3. **Penjaga macet memotong verifikasi.** `261213S0H9WD4X` (Topikece): `siap_diketik` 40 dtk + `ketik` 192 dtk,
   lalu Enter ditekan. Penjaga 300 dtk mematikan Chrome saat `verifikasi_kirim` baru berjalan 15 dtk, sehingga
   hasilnya `tidak_pasti` dan toko diulang. Batas per pesanan 120 dtk memang tidak bertindak setelah mulai
   mengetik. Rekonsiliasi sesudahnya tidak mengubah status.
4. **3 toko TikTok gagal di awal** (CARAMEL, MOONKLAZ, NOMIDE; `order/list tidak tertangkap`, ~88 dtk per toko).
   Ketiganya baru berhasil di run 09:26; CARAMEL saat itu mengirim 9 pesanan. Log tidak mencatat URL, jadi
   belum bisa dipastikan apakah sesi login habis.
5. **5 pesanan `kotak input chat tidak ditemukan`** (Alialia, Beverra, Yarra), masing-masing ~35 dtk. Penyebab
   belum diketahui.
6. **RAM tidak tercatat.** `siapkan_tab` dilewati diam-diam bila RAM bebas < 1700 MB. RAM total 12 GB, dan pada
   11 Des sempat tinggal 333 MB. Tanpa catatan, tidak bisa tahu seberapa sering tab siap benar-benar terpakai.

## 3. Tahapan

Ubah satu variabel per hari. Tidak ada pengaman kirim ganda yang dilemahkan.

### Tahap 0 - hari ini, tanpa kode
- Cek manual chat `261213S0H9WD4X` di Topikece. Statusnya tetap di log sehingga tidak akan dikirim ulang.
- Bila run pagi terganggu: login ulang CARAMEL, MOONKLAZ, NOMIDE sebelum memulai.

### Tahap 1 - pengaman dan pengukuran (perubahan kecil)
**Status 14 Des 2026: selesai di kode**, 347 tes lulus, belum teruji pada pengiriman nyata. Metrik baru:
`tab_siap_dilewati` (alasan `ram`/`gagal`, juga tampil di `--laporan-metrik`) dan `ram_mb` pada tiap `order`
mode kirim. Berlaku setelah program dijalankan ulang.

1. Panggil `detak()` penjaga macet tepat setelah Enter, agar verifikasi 30 dtk selalu punya waktu penuh
   (`src/shopee/chat.py`, `src/runner.py`; periksa jalur TikTok juga).
2. Catat metrik `tab_siap_dilewati` beserta alasannya (RAM, gagal memuat) dan RAM bebas per pesanan.

Lolos: seluruh tes lulus; tes baru membuktikan penjaga tidak memotong verifikasi.

### Tahap 2 - tab siap Shopee (manfaat terbesar)
**Status 14 Des 2026 10:06:** uji kirim 3 pesanan di `alialiastore` terkirim semua. Pesanan ke-2 dan ke-3 memakai
tab siap: 7,5 dan 10,6 dtk (pesanan ke-1 tanpa tab siap 27,4 dtk). Menyiapkan tab 17,4-21,1 dtk, sehingga jeda
memanjang 2,8-5,9 dtk. RAM bebas 2,6-3,0 GB, satu toko saja. Ketiga chat dicek pengguna: benar.
**`tab_siap_shopee` diaktifkan** di `data/performa.json`; kriteria lolos dinilai dari run penuh berikutnya.

1. `--kirim --limit 3 --tab-siap` pada satu toko, cek chatnya tidak ganda.
2. Bila aman, `"tab_siap_shopee": true` di `data/performa.json`.

Hemat **(perkiraan)** ~16 dtk per pesanan (menyiapkan tab 15-19 dtk, sedikit lebih lama dari jeda rata-rata
~13,6 dtk). Untuk ~130 pesanan akun2: selesai ~35 menit lebih awal.

Lolos: median <= 25 dtk; tab siap terpakai >= 70% pesanan; tidak ada pesan ganda; macet <= 1; captcha tidak naik.
Gagal karena RAM: kembali ke `false`, atau turunkan Chrome yang hidup bersamaan.

### Tahap 3 - tab siap TikTok
Cara yang sama, `"tab_siap_tiktok": true`, hari berikutnya. Hemat **(perkiraan)** 13-17 menit per ~50 pesanan.
Lolos: median <= 12 dtk dan tidak ada pesan ganda.

### Tahap 4 - diagnosis kegagalan berulang
1. TikTok `order/list` tidak tertangkap: catat jalur URL dan judul halaman; bila halaman login, berhenti seketika
   dengan pesan "perlu login" dan tampilkan daftar tokonya di UI.
2. Shopee kotak chat tidak ditemukan: catat keadaan minichat (tanpa nama pembeli). Perbaikan ditentukan setelah
   data terkumpul.

### Tahap 5 - evaluasi lanjutan (setelah 3 hari data)
- `ketik` dan `siap_diketik` yang sangat lama: cocokkan dengan RAM dari tahap 1.
- Jeda acak 8-20 dtk (53 menit hari ini) **tidak disarankan** dipersingkat: risiko captcha/pembatasan akun.

## 4. Batas data
- Satu hari; pengaruh jam sibuk belum dipisahkan (median Shopee jam 07 42,6 dtk, jam 08 30,4 dtk).
- Hasil tab siap berasal dari uji baca-saja dengan sampel kecil, belum dari pengiriman nyata.
