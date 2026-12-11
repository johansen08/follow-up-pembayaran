# Rancangan optimasi kecepatan dan penanganan error

Dasar: pemeriksaan seluruh log pada 11 Des 2026 (`data/log/metrik.jsonl` 2-11 Des, `error.log` sejak 22 Okt,
`fu-*.log` 27 Nov-11 Des, `captcha.jsonl` sejak 17 Nov). Angka di bawah dihitung ulang dari berkas itu.
Perkiraan hemat ditandai **(perkiraan)**; yang lain adalah hasil ukur.

## 1. Ringkasan

| # | Temuan | Dampak |
|---|---|---|
| 1 | Mode satu tab: tab yang bertahan hanya **1-2 pesanan** pada mode kirim. Saat gagal, pengulangan di tab baru rata-rata **163 detik** (median) | Hemat bersih hampir nol (lihat 3) |
| 2 | 13% waktu kerja Shopee habis di 5% pesanan yang gagal (60 pesanan = 1,9 jam dari 15,1 jam) | Terbesar yang bisa dihemat |
| 3 | 128 pesanan Shopee >= 60 detik; fase terlama hampir selalu `cari_pesanan` (total 269 menit) | Muat halaman daftar tiap pesanan |
| 4 | `tidak_pasti` 6 kali (3 di antaranya pada tab lama sejak 10 Des); tiap kejadian **menghentikan toko** dan butuh cek manual | Risiko operasional |
| 5 | Penjaga macet 24 kali (7 pada 10 Des, 9 pada 11 Des; 0-4 per hari sebelumnya), tiap kejadian >= 300 detik | Lambat + Chrome diulang |
| 6 | TikTok: 16 dari 21 detik per pesanan adalah memuat tab chat | Bisa disembunyikan di dalam jeda |
| 7 | Error deterministik diulang tiap run (nama pembeli tidak cocok: 11 pesanan) dan ikut menghitung "gagal beruntun" | Waktu terbuang dan toko berhenti |

## 2. Peta waktu (kirim, 2-11 Des)

| | Shopee | TikTok |
|---|---|---|
| Pesanan | 1.179 (88% terkirim) | 497 (91%) |
| Median / rata-rata / p90 / p99 | 33 / 46 / 81 / 304 dtk | 21 / 21 / 28 / 51 dtk |
| Kerja pesanan terkirim | 12,5 jam | 2,7 jam |
| Kerja pesanan gagal | **1,9 jam** | 0,1 jam |
| Jeda acak | 4,2 jam | 1,8 jam |
| Ambil daftar pesanan (semua sesi) | 0,7 jam | **2,3 jam** (satu kejadian 3.056 dtk saat captcha) |
| Buka + tutup Chrome | 0,15 jam | 0,5 jam |

Rata-rata fase Shopee (terkirim): `cari_pesanan` 21,8 dtk (menunggu kolom cari 14,4 + ketik 3,7), verifikasi
kirim 4,8, ketik 3,7, riwayat 2,9, buka minichat 2,5, `pastikan_belum_bayar` 2,4 (sleep tetap).
Fase TikTok: `buka_tab` 5,0, riwayat 3,8, `cari_input` 3,7, `kotak_siap` 3,5.

## 3. Evaluasi mode satu tab (data nyata 10-11 Des, 242 pesanan memakai tab lama)

| | n | median | catatan |
|---|---|---|---|
| Tab baru (bawaan) | 799 | 34,8 dtk | |
| Tab lama berhasil tanpa fallback | 210 | **8,4 dtk** | p90 48,9 |
| Tab lama gagal lalu diulang di tab baru | 32 | **163,5 dtk** | maks 300,6 |

- Hemat: (34,8 - 8,4) x 210 = **92 menit**. Rugi: (163,5 - 34,8) x 32 = **69 menit**. Bersih sekitar 23 menit
  dalam dua hari (+/- 3 detik per pesanan), sebelum menghitung macet dan `tidak_pasti` tambahan.
- Pola gagal: dari 48 fallback, 10 terjadi pada pemakaian ulang pertama dan 36 pada yang kedua. **Pada mode
  kirim tab praktis bertahan 1-2 pesanan**, padahal pada uji baca-saja bertahan 12 pesanan. Jadi keadaan
  setelah mengirim yang merusak tab; penyebab tepatnya **belum diketahui** (tidak ada diagnosis di log).
- Alasan gagal: `tombol cari pesanan tidak ditemukan` 18, `PageDisconnectedError` 6, `kotak input chat tidak
  ditemukan` 6, `minichat tidak merespons` 5, `hasil pencarian tidak diterima` 5, `nama pembeli tidak cocok` 4.
- Mahalnya fallback karena tab lama dibiarkan menunggu batas waktu penuh (30 dtk kolom, 20 dtk hasil cari,
  25 dtk minichat) sebelum menyerah.
- Penjaga RAM aktif 80 kali (`ditunda_ram`), jadi opsi sering tidak menyala di mesin ini.

Korelasi (bukan bukti sebab): macet naik dari 0-4 per hari menjadi 7 dan 9 sejak opsi dipakai.

## 4. Taksonomi error dan penanganan sekarang

| Kelompok | Kejadian | Penanganan sekarang | Masalah |
|---|---|---|---|
| Chrome profil dipakai program lain (Shopee) | 33 sesi, hampir semua 3-4 Des | Sudah diperbaiki (commit `d674270`); 3 kejadian sejak 5 Des | Tertinggal sisa Chrome dari proses yang dihentikan paksa |
| Penjaga macet 300 dtk | 24 | Matikan Chrome, ulang toko | Posisi macet: 13 di `queue.get`, 4 di `Penyadap.tunggu`, 2 `_wait_loaded`, 1 `kolom.input` |
| `PageDisconnectedError` / `BrowserConnectError` | 51 / 18 | Ulang 2 kali | Tab mati ditunggu penuh sebelum diulang |
| `UnboundLocalError` (`fail` di DrissionPage `listener.wait`) | 5 | Dianggap error biasa | Bug perpustakaan saat tab ditutup; 1 kasus berakhir `tidak_pasti` (11 Des 09:27) |
| `tidak_pasti` | 6 (3 "isi kotak tidak sesuai sebelum Enter") | Hentikan toko, cek manual | Tiga kasus Enter **belum** ditekan, jadi pasti belum terkirim, tetapi tetap menghentikan toko. `ketik` memakan 98-190 dtk di semua kasus |
| `nama pembeli percakapan tidak cocok` | 12 kejadian, 11 pesanan | `BELUM_KETIK`, dicoba lagi di run berikut | Deterministik; tiap run buang ~25 dtk dan menambah hitungan gagal beruntun |
| TikTok `request order/list tidak tertangkap` | 6 sesi | Ulang 3 kali x 30 dtk | Masalah login/cookie tidak membaik dengan diulang |
| TikTok `riwayat lama belum termuat penuh` | 11 dari 18 gagal | `BELUM_KETIK` | Menunggu berbasis waktu |
| Captcha | 106 kemunculan, 84 hilang sendiri (TOPI KECE 20, MOONKLAZ 17, NOMIDE 16) | Tunggu pengguna | Baik; tidak berkorelasi dengan perubahan kecepatan yang diuji |

## 5. Rancangan

**Status 11 Des 2026:** Fase 0 dan Fase 1 selesai di kode (butir 1-6 dan penonaktifan satu tab), 290 tes lulus,
belum diuji pada pengiriman nyata. Perbedaan dari rancangan: butir 3 hanya menambah klasifikasi `TabHilang`
(pendengar yang berhenti memang sudah langsung melempar error, tidak menggantung); butir 5 mencatat
`ditolak_tetap` permanen di log (tanpa masa berlaku) agar sederhana dan aman.

Urutan menurut manfaat per risiko. Tiap butir mengikuti prinsip lama: **tidak melemahkan satu pun pengaman
kirim ganda**; semua yang menyentuh jalur kirim diuji baca-saja dulu, lalu `--limit 3 --kirim`.

### Fase 0 - sekarang
- Matikan `satu_tab_shopee` sampai fase 1 selesai (bersih sekitar nol, risiko macet dan `tidak_pasti` naik).
  Kode dan penjaga RAM tetap ada.

### Fase 1 - kehilangan terbesar, risiko rendah
1. **Diagnosis saat tab lama gagal**: catat URL, `visibilityState`, jumlah tombol/kolom cari, teks popup,
   RAM bebas, memori Chrome, dan posisi pemakaian ulang ke metrik (tanpa tangkapan layar secara bawaan karena
   memuat data pembeli). Tujuan: mengetahui penyebab "tab rusak setelah kirim" (butir 1 di bagian 1).
2. **Gagal cepat pada tab lama**: batas tunggu pendek (kolom/tombol 5 dtk, hasil cari 8 dtk, minichat 10 dtk) dan
   pemeriksaan kesehatan murah sebelum dipakai (`run_js("return 1")` <= 3 dtk, kolom dan tombol cari ada,
   tidak ada popup). Tab tidak sehat langsung diganti. **Perkiraan**: fallback 163 dtk menjadi sekitar 40 dtk.
3. **Tangani `UnboundLocalError` dan `PageDisconnectedError` sebagai "tab hilang"** di `Penyadap.tunggu`:
   hentikan menunggu seketika, bukan sampai macet.
4. **Kasus Enter belum ditekan = bukan `tidak_pasti`**. Bila `ditekan` kosong dan kotak dikosongkan, status log
   `batal_sebelum_enter`: boleh dicoba lagi, toko **tidak** dihentikan (cukup dihitung sebagai gagal).
   Menghilangkan 3 dari 6 penghentian toko. Perlu tes khusus: Enter tidak boleh pernah ditekan pada jalur ini.
5. **Penolakan deterministik tidak diulang tiap run**: `nama pembeli tidak cocok` dicatat `ditolak_tetap` di
   `send_log` dengan masa berlaku (mis. 6 jam), tampil sebagai "perlu cek manual", dan tidak menambah
   `gagal_beruntun`. **Perkiraan**: hemat sekitar 25 dtk x 12 kejadian dan mencegah penghentian toko.
6. **Kesalahan TikTok yang tidak membaik bila diulang** (`order/list tidak tertangkap`): satu percobaan ulang,
   lalu hentikan toko dengan pesan "cek login". Percobaan ulang tetap untuk `TimeoutError`.

### Fase 2 - percepatan utama
**Status 11 Des 2026:** butir 7 terpasang sebagai opsi `tab_siap_shopee` (bawaan mati, belum diuji pengiriman
nyata). Uji baca-saja: pesanan dengan tab siap 3,8-7,1 dtk (sebelumnya 18-27 dtk); menyiapkan tab 15-19 dtk.
Temuan: `tab.get` hanya ~1,6 dtk; yang lama adalah render halaman (~10-14 dtk), jadi tab siap harus menunggu
kolom cari dan verifikasi Belum Bayar, bukan hanya membuka halaman. 
**Butir 9 selesai (Shopee)**: `sleep(2)` di `_pastikan_belum_bayar` diganti menunggu kartu pesanan pertama tampil
(`_tunggu_daftar_terender`, batas 2 dtk bila daftar kosong). Uji baca-saja: fase `pastikan_belum_bayar`
2,0 dtk menjadi 0,3 dtk, hasil sama. Berlaku tanpa opsi apa pun. `sleep` lain (0,3-1 dtk) adalah selang
polling atau jeda mengetik dan sengaja dibiarkan.

**Butir 8 terpasang sebagai opsi `tab_siap_tiktok`** (bawaan mati, `--tab-siap`, `FU_TAB_SIAP_TIKTOK`): chat
pesanan berikutnya dibuka dan riwayatnya ditunggu di dalam jeda, lalu dipakai sekali oleh pesanan itu.
Saat dipakai, identitas percakapan dan "pesan sudah ada" dibaca ulang seperti biasa; hanya kestabilan riwayat
yang dipersingkat (1 dtk, bukan 3+2,5 dtk). Tab yang tidak terverifikasi ditutup. Uji baca-saja `minzo-store`:
10-14 dtk menjadi 3,7-4,8 dtk per pesanan; menyiapkan tab 9-11 dtk. Belum diuji pengiriman nyata.
7. **Tab pra-pemanasan (Shopee)**: selama jeda 8-20 dtk, buka tab baru dan muat halaman Belum Bayar di latar
   belakang; pesanan berikutnya memakai tab itu **sekali** lalu ditutup. Tidak ada keadaan yang terbawa
   (tidak ada mode gagal "tab rusak"), tetapi 14-19 dtk waktu muat tersembunyi di jeda. Dijaga RAM yang sama
   (dua tab hidup bersamaan). **Perkiraan**: 46 dtk menjadi sekitar 30 dtk per pesanan, tanpa risiko tab basi.
8. **Pra-muat chat berikutnya (TikTok)**: selama jeda, buka tab chat pesanan n+1 dan baca riwayat; identitas
   dan "pesan sudah ada" dibaca ulang tepat sebelum mengetik (R2 di `optimalisasi.md`).
   **Perkiraan**: 21 dtk menjadi sekitar 8-10 dtk, hemat sekitar 80 menit per 500 pesanan.
9. Ganti `sleep(2)` di `_pastikan_belum_bayar` dan jeda tetap lain dengan menunggu kejadian (R4):
   hemat ~2 dtk x 838 pesanan = ~28 menit.

### Fase 3 - macet dan pengetikan
**Status 11 Des 2026:**
- **Butir 10 terpasang, aktif secara bawaan** (`batas_pesanan` = 120 dtk, 0 = mati; `FU_BATAS_PESANAN`;
  `src/batas_pesanan.py`). Ambang dipilih dari data 2-11 Des (1.493 pesanan sukses): 90 dtk memotong 2,7% pesanan
  sukses (40), 120 dtk 1,9% (29), 150 dtk 1,2% (18). Perkiraan net per 2 hari (hemat dikurangi biaya pesanan
  sukses yang terpotong dan diulang, 24 macet dihitung 300 dtk, biaya menyalakan ulang Chrome belum dihitung):
  90 dtk +47 menit, 120 dtk +35, 150 dtk +35, 180 dtk +26, 240 dtk +9. Dipilih 120: hampir sama untung dengan 90
  tetapi memotong lebih sedikit pesanan yang sebenarnya sehat. Uji nyata baca-saja (batas dipaksa 6 dtk di Shopee
  dan 4 dtk di TikTok): pesanan terpotong di 7-8 dtk dan 4-5 dtk, tidak diulang, Chrome tidak dinyalakan ulang,
  toko lanjut ke pesanan berikutnya. Penjaga tidak pernah bertindak setelah titik tanpa jalan kembali.
- **Butir 11 diuji dan TIDAK dipakai.** Pada toko `topikece2023` (3 pesanan, kirim diblokir di level browser,
  Enter tidak pernah ditekan): `box.input` 0,06-0,15 dtk, `Input.insertText` 0,31-0,65 dtk (termasuk
  mengosongkan dan fokus); isi persis sama dan kotak kosong lagi pada keduanya. Jadi `box.input` sudah
  memasukkan teks sekaligus dan dugaan "satu per satu tombol" keliru. Fase `ketik` median 1,2 dtk; ekornya
  (p99 58,8 dtk, maks 190 dtk, total 91 menit dari 1.499 pesanan) berasal dari halaman yang tidak responsif
  saat kekurangan RAM, bukan dari cara mengisi. Skrip: `prototype/isi_kotak.py`.
- **Butir 12 diputuskan: tidak ada perubahan kode.** Diagnosis tab lama (butir 1) belum punya data karena mode
  satu tab dimatikan tepat saat diagnosis dipasang. Mode satu tab tetap ada, bawaan mati, dan tidak
  direkomendasikan; gunakan `tab_siap_shopee`. Bila suatu saat dinyalakan untuk pengumpulan data, baca
  `diag_tab_lama` di metrik sebelum memutuskan memperbaiki atau menghapusnya.
10. **Batas waktu per pesanan** (mis. 90 dtk sebelum mengetik): penjaga menutup tab yang macet (membuat panggilan
    yang menggantung gagal) dan toko lanjut tanpa mematikan Chrome. Setelah mengetik tetap `tidak_pasti`.
    Penjaga 300 dtk tetap sebagai jaring pengaman terakhir. **Perkiraan**: kerugian per macet dari >= 300 dtk
    plus ulang Chrome menjadi sekitar 90 dtk.
11. **Eksperimen cara mengisi kotak**: `box.input` mengirim satu per satu tombol (98-190 dtk ketika halaman
    kekurangan tenaga); coba `Input.insertText` satu perintah. Uji dahulu dengan mengisi lalu mengosongkan
    **tanpa Enter** (endpoint kirim diblokir). Hanya dipakai bila isi dan fokus lolos pemeriksaan yang ada.
12. Perbaiki tab lama hanya bila diagnosis (butir 1) menemukan penyebab yang bisa ditangani; jika tidak, mode
    satu tab dipensiunkan dan digantikan butir 7.

### Pengamatan dan laporan
**Status 11 Des 2026:** butir 13 dan 14 selesai (`src/laporan_error.py`, tambahan di `src/laporan_metrik.py`,
bendera `--laporan-error [HARI]`). Peringatan otomatis: macet > 3 per hari, `tidak_pasti` > 1 per 300 pesanan.

13. `--laporan-error`: ringkasan `error.log` per kategori per hari (bagian 4 otomatis), pesanan `ditolak_tetap`,
    daftar `tidak_pasti` yang belum dicek, dan biaya fallback.
14. Laporan metrik: tambah kolom "biaya gagal" (jam dan persen), median per mode tab, dan peringatan bila
    macet > 3 per hari atau `tidak_pasti` > 1 per 300 pesanan.

## 6. Kriteria lolos tiap fase

| Fase | Lolos bila (dibanding 2-9 Des tanpa satu tab) |
|---|---|
| 1 | Biaya fallback < 50 dtk; `tidak_pasti` yang menghentikan toko turun; tidak ada pesan ganda; pesanan `ditolak_tetap` tampil di UI |
| 2 | Median Shopee <= 25 dtk dan TikTok <= 12 dtk; captcha per 100 pesanan tidak naik > 50%; macet <= 3/hari; satu run `--limit 3 --kirim` per toko tanpa pesan ganda |
| 3 | Macet <= 1/hari; waktu per macet <= 120 dtk; isi kotak lolos semua pemeriksaan sebelum Enter |

Ubah satu variabel per hari dan bandingkan lewat `--laporan-metrik` (kelompok konfigurasi sudah memisahkan
satu tab dan paralel).

## 7. Batas data

- Mode satu tab dievaluasi dari dua hari; sebabnya macet naik belum terbukti.
- Perkiraan hemat diturunkan dari rata-rata fase dan belum diuji pada pengiriman nyata.
- Metrik tidak menyimpan nama pembeli; analisis pesanan gagal berulang memakai No. Pesanan.
- Beban kerja menumpuk 07.00-10.00; hasil di jam lain tidak terwakili.
