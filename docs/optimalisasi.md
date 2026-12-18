# Optimalisasi kecepatan follow-up

Dokumen ini berisi: (1) alur yang dianalisa, (2) angka kecepatan nyata sebelum perubahan, (3) hasil benchmark
paralel, (4) apa yang sudah diimplementasikan, (5) rekomendasi berikutnya beserta cara memutuskannya, dan
(6) cara membaca log/metrik untuk penelusuran masalah. Semua angka berasal dari log asli dan benchmark
**baca-saja** (dry-run) pada mesin ini (Core i3-1315U, 6 inti, RAM 11,7 GB, ±3,4 GB bebas).

## 1. Alur satu pesanan

```
per toko:   buka Chrome -> ambil daftar belum bayar -> [per pesanan] -> tutup Chrome
per pesanan (TikTok):  buka tab chat -> cari kotak input -> verifikasi percakapan -> tunggu riwayat termuat
                       -> ketik + Enter -> verifikasi terkirim -> tutup tab -> JEDA acak 8-20 dtk
per pesanan (Shopee):  buka tab baru -> muat halaman Belum Bayar -> tunggu kolom cari -> cari No. Pesanan
                       -> klik ikon chat -> minichat terbuka -> riwayat termuat -> ketik + Enter
                       -> verifikasi respons server -> tutup tab -> JEDA acak 8-20 dtk
```

Seluruh pengaman kirim ganda (log, identitas percakapan, riwayat harus termuat) ada di jalur ini dan
**tidak diubah** oleh optimalisasi. Semua perubahan bersifat opt-in lewat konfigurasi.

## 2. Kecepatan sebelum perubahan (dari `data/log/fu-*.log`, 17-30 Nov s/d 2 Des)

| Marketplace | Selang antar pesanan | Laju satu toko | Porsi jeda acak |
|---|---|---|---|
| TikTok | rata-rata **31,6 dtk** (median 32, p90 37) | ±114 pesanan/jam | ±44 % |
| Shopee | rata-rata **46,5 dtk** (median 44, p90 58, maks 253) | ±78 pesanan/jam | ±30 % |

Penyebab utama lambat:

1. **Serial.** Semua toko satu marketplace diproses satu demi satu oleh satu Chrome. Contoh nyata 2 Des:
   Shopee 18 pesanan = 14,5 menit untuk satu toko; TikTok 23 pesanan = 12 menit.
2. **Jeda acak 8-20 dtk (rata-rata 14 dtk)** menempati 30-44 % waktu per pesanan. Itu sengaja (anti-bot),
   tetapi nilainya belum pernah diukur terhadap kemunculan captcha.
3. **Kerja per pesanan** (TikTok ≈ 17,6 dtk, Shopee ≈ 32,5 dtk) didominasi menunggu halaman (lihat 3).
4. Overhead per toko kecil (±20 dtk: buka Chrome ±10, ambil daftar ±8-11, tutup ±1,5) ≈ 5 % dari satu toko.
5. Lain-lain: `error.log` mencatat ±190 kegagalan sementara `ambil daftar pesanan` (±68 `TimeoutError` JS
   30 dtk, ±120 `order/list gagal`), tiap kejadian memakan 3-33 dtk; captcha 61 kali sejak 17 Nov, rata-rata
   28 dtk (±29 menit total). Keduanya bukan penyebab utama lambat.

## 3. Rincian fase (diukur dengan metrik baru, baca-saja, satu toko)

**TikTok** (rata-rata 11,4 dtk fase baca; fase kirim menambah ±6 dtk: ketik, Enter, verifikasi ≥ 2 dtk):

| Fase | dtk | Catatan |
|---|---|---|
| `riwayat_termuat` | 3,6 | lantai tetap 3 dtk + 2,5 dtk stabil (pengaman #4), ada batas bawah bawaan |
| `buka_tab` | 2,5 | |
| `cari_input` | 2,2 | halaman chat dirender |
| `verifikasi_halaman` | 1,6 | |
| `tutup_tab` | 1,5 | di jalur kritis sebelum jeda |

**Shopee** (rata-rata 24-29 dtk fase baca, satu toko):

| Fase | dtk | Catatan |
|---|---|---|
| `tunggu_kolom_cari` | **11,9** | SPA Seller Centre dimuat penuh di **tab baru tiap pesanan**; ini sumber lambat terbesar |
| `tunggu_riwayat` | 2,8-6,8 | |
| `pastikan_belum_bayar` | 2,0 | `sleep(2)` tetap |
| `buka_minichat` | 2,0 | |
| `ketik_cari`, `cari_input`, `kartu_pesanan`, dll. | < 1,5 masing-masing | |

## 4. Benchmark paralel (baca-saja, TikTok, `--uji-baca`, tanpa jeda)

Beban: tiap toko memeriksa 5-8 chat pesanan; diukur durasi per pesanan (tanpa jeda) dan hasil guna (pesanan/dtk).

| Toko bersamaan (N) | n | Durasi/pesanan | p90 | maks | Hasil guna | Kali lipat vs N=1 | Gagal |
|---|---|---|---|---|---|---|---|
| 1 | 10 | 11,4 dtk | 14,7 | 14,7 | 0,088/dtk | 1,0x | 0 |
| 2 | 8 | 11,6 dtk | 16,1 | 16,1 | 0,172/dtk | **1,96x** | 0 |
| 3 | 15 | 15,2 dtk | 22,1 | 26,3 | 0,197/dtk | 2,25x | 0 (1 captcha) |
| 4, serentak | 27 | 20,0 dtk | 32,4 | 41,7 | 0,200/dtk | 2,27x | 1 (`riwayat lama belum termuat`) |
| 4, **mulai bertahap 4 dtk** | 27 | 16,7 dtk | 20,8 | 26,1 | 0,240/dtk | **2,7x** | 0 |

Shopee: dua akun bersamaan (satu sub toko per akun) berjalan tanpa error. Median fase baca 27,8 dtk
dibanding 24,4 dtk saat sendirian (rata-rata sama-sama 28,7 dtk karena satu outlier 47 dtk di run tunggal),
jadi hasil guna ±1,75x. Maksimum Shopee = **jumlah akun (2)**: sub toko yang
satu akun memakai satu profil Chrome yang sama, sehingga penjadwal memaksa mereka bergantian.

Kesimpulan:

- **N=2 bebas biaya** (tidak melambat), **N=3-4 mulai mendatar**: RAM mesin ini (3,4 GB bebas, Chrome bot
  ±0,5-1 GB) dan CPU menjadi batas. Anomali pada N=4 serentak seluruhnya `buka_tab` 21-30 dtk saat empat Chrome
  dibuka bersamaan; memulai bertahap menurunkan p90 dari 32,4 ke 20,8 dtk. Pekerja bertahap kini bawaan.
- Benchmark tanpa jeda adalah skenario terberat. Pada pengiriman nyata tiap toko menganggur ±14 dtk per pesanan,
  sehingga beban sebenarnya lebih ringan; hasil guna nyata kemungkinan **sama atau lebih baik** dari tabel.
- Yang **tidak** bisa diuji tanpa mengirim pesan sungguhan: apakah paralel menaikkan captcha pada mode kirim.
  Itu diputuskan dengan protokol di bagian 6 (data captcha dan laporan perbandingan sudah disiapkan).

Perkiraan waktu untuk 100 pesanan (laju lama, jeda 8-20 dtk): TikTok 53 menit -> **±27 menit (N=2)**,
±20 menit (N=3); Shopee 78 menit -> **±40 menit (2 akun)**.

## 5. Yang sudah diimplementasikan

Default **tidak berubah**: tanpa konfigurasi, program berjalan persis seperti sebelumnya
(satu toko sekali jalan per marketplace, jeda 8-20 dtk). 252 tes lulus (211 lama + 41 baru).

| Fitur | File | Keterangan |
|---|---|---|
| Metrik terstruktur | `src/metrik.py` | `data/log/metrik.jsonl`: waktu tiap fase per pesanan, jeda, fase per toko, captcha, macet; deteksi anomali + peringatan di `fu-*.log` |
| Laporan | `src/laporan_metrik.py` | `python main.py --laporan-metrik` |
| Pengaturan kinerja | `src/performa.py` | `data/performa.json` / env / CLI; nilai buruk diabaikan + dilog |
| Penjadwal paralel | `src/penjadwal.py` | N toko bersamaan, port Chrome per slot, satu akun Shopee tidak pernah bersamaan, mulai bertahap |
| Benchmark baca-saja | `--uji-baca` | dry-run yang mengabaikan log; **ditolak bila bersama `--kirim`** |
| Label log paralel | `src/logs.py` | `[tiktok#1]`, `[tiktok#2]` ... di `fu-*.log` |

### Cara mengaktifkan

Buat `data/performa.json` (berkas ini diabaikan Git; hapus berkasnya untuk kembali ke perilaku lama):

```json
{"paralel": {"tiktok": 2, "shopee": 2}}
```

Opsional jeda (lihat 6 sebelum menurunkannya): `"jeda_min": 8, "jeda_max": 20`. Batas: paralel TikTok maks 4,
jeda minimum yang diizinkan 1 dtk. Untuk satu kali coba lewat CLI: `--paralel 2 --jeda 6 14`.
UI web membaca berkas ini setiap kali tombol Kirim ditekan.

## 6. Keputusan berikutnya: protokol percobaan

Prinsip: ubah **satu variabel per hari**, bandingkan dengan `--laporan-metrik` (bagian *PERBANDINGAN
KONFIGURASI* mengelompokkan per jeda & paralel dan menghitung captcha per 100 pesanan).

| Tahap | Perubahan | Lolos bila (lawan tahap sebelumnya) | Jika gagal |
|---|---|---|---|
| 0 | Satu kali kirim seperti biasa, kumpulkan metrik | - | - |
| 1 | `paralel` TikTok=2, Shopee=2 | captcha/100 pesanan tidak naik > 50 %; p90 durasi ≤ 1,3x; tanpa `tidak_pasti` baru | kembali ke 1 |
| 2 | TikTok=3 | sama seperti tahap 1; RAM bebas > 1 GB saat berjalan | tetap di 2 |
| 3 | jeda 6-14 dtk | captcha/100 pesanan tidak naik > 50 % | kembali ke 8-20 |
| 4 | jeda 4-10 dtk | sama | kembali ke tahap 3 |

Jangan menggabungkan tahap 3-4 dengan perubahan paralel pada hari yang sama. Hentikan percobaan dan kembali ke
bawaan bila ada captcha beruntun yang tak kunjung selesai, `MACET`, atau status `Perlu dicek` bertambah.

## 7. Rekomendasi lanjutan (belum diimplementasikan)

Diurutkan menurut perkiraan manfaat dibanding risikonya. Perkiraan diukur dari tabel fase di atas.

| # | Usulan | Perkiraan hemat | Risiko | Cara memutuskan |
|---|---|---|---|---|
| R1 | **Shopee: jangan memuat ulang SPA tiap pesanan.** Pakai satu tab daftar per toko (atau muat daftar di tab pra-pemanasan saat jeda), cari No. Pesanan lewat kolom cari yang sama | ±12 dtk dari 46 (≈ 25 %) | Sedang: ubah lifecycle tab, penyadap jaringan, pemblokiran URL kirim per tab | Prototipe di dry-run (`--uji-baca`), bandingkan `tunggu_kolom_cari` dan hasil `periksa`; wajib tes pencegahan ganda |
| R2 | **Pra-muat chat berikutnya selama jeda** (kedalaman 1: buka tab + verifikasi halaman + riwayat pesanan n+1 saat jeda pesanan n). Identitas dan "pesan sudah ada" dibaca ulang tepat sebelum mengetik | TikTok ±8-10 dtk dari 31 (≈ 30 %); Shopee ±12-15 dtk | Sedang: selang periksa-ke-ketik naik dari ±1 dtk menjadi ±14 dtk (dimitigasi pembacaan ulang; kunci toko mencegah pengirim lain) | Dry-run dulu; lalu `--limit 3 --kirim` di satu toko; tidak boleh ada `tidak_pasti` |
| R3 | Jeda dikurangi (bagian 6) | 8-20 -> 6-14 menghemat ±4 dtk/pesanan (≈ 13 % TikTok) | Anti-bot (captcha) | Protokol bagian 6 |
| R4 | Ganti `sleep(2)` tetap pada `_pastikan_belum_bayar` (Shopee) dengan tunggu berbasis kejadian | ±1-2 dtk/pesanan | Rendah | metrik `pastikan_belum_bayar` |
| R5 | `riwayat_termuat`: selesai lebih awal (±1,5 dtk) bila penanda "Tidak ada pesan sebelumnya" tampil dan teks stabil 1,5 dtk | ±1,5 dtk/pesanan (≈ 5 %) | Sedang: menyentuh pengaman #4 | Hanya bila tes identitas lulus dan perbandingan baca-saja identik |
| R6 | Selidiki `ambil daftar pesanan` gagal (`TimeoutError` 30 dtk, `code=10000`) | menghilangkan ±30-90 dtk per kejadian | Rendah | metrik `toko_fase ambil_pesanan` dan `toko.alasan` kini mencatat tiap kejadian |

**R1 sudah diimplementasikan sebagai opsi `satu_tab_shopee`** (bawaan mati, lihat [shopee.md](shopee.md)).
Uji baca-saja: 17,9 dtk -> 3-5 dtk per pesanan. Uji kirim terkendali belum dilakukan.

R1 dan R2 adalah dua lompatan terbesar berikutnya; keduanya menyentuh jalur kirim sehingga sengaja tidak
dikerjakan tanpa uji kirim terkendali (butuh pesan nyata ke pembeli, jadi keputusan ada pada pemilik toko).

## 8. Log dan metrik untuk penelusuran

| Berkas | Isi | Dipakai untuk |
|---|---|---|
| `data/log/metrik.jsonl` | Satu baris JSON per kejadian (rotasi di 20 MB) | Analisa kecepatan & perbandingan konfigurasi |
| `data/log/fu-<tanggal>.log` | Semua keluaran + baris `ANOMALI kecepatan ...` | Cerita kronologis; baris anomali memuat fase terlama & rincian |
| `data/log/error.log` | WARNING ke atas + traceback | Error teknis |
| `data/log/captcha.jsonl` | Kemunculan captcha | `--laporan-captcha` |

Jenis catatan `metrik.jsonl` (semua berstempel `ts`, `waktu`, `sesi` = satu kali jalan program, `thread`):

| `jenis` | Kolom penting |
|---|---|
| `order` | `marketplace`, `toko`, `order_id`, `no`/`dari`, `hasil`, `durasi`, `fase{}`, `percobaan`, `alasan_gagal`, `error`, `captcha`, `mode` (`kirim`/`dry`), `anomali{median_jendela, rasio}` |
| `jeda` | `rencana`, `nyata` |
| `toko_mulai` | `kirim`, `limit`, `konfig{jeda_min, jeda_max, paralel_*}` |
| `toko_fase` | `fase` (`buka_browser`, `ambil_pesanan`, `rekonsiliasi`, `kirim`, `tutup_browser`, `tunggu_port_bebas`), `durasi`, `hasil` |
| `toko` | ringkasan satu sesi: `hasil` (`ok`/`macet`/`error:<Tipe>`), `durasi`, `percobaan`, `alasan` |
| `captcha`, `macet`, `run_mulai` | kejadian terkait |

**Menelusuri anomali.** Pesanan dianggap anomali bila > 2x median 30 pesanan terakhir (marketplace + mode yang
sama; jendela diisi dari berkas saat program mulai) **dan** ≥ 15 dtk lebih lambat. Contoh baris di log:

```
ANOMALI kecepatan tiktok/YARRA STORE pesanan 5875...: 34.0 dtk (2.4x median 14.1 dtk), hasil=perlu_kirim,
fase terlama=buka_tab 25.0 dtk, rincian={'buka_tab': 25.0, ...}
```

Langkah: (1) lihat `fase terlama` -> penyebab; (2) cocokkan `waktu` dengan `error.log`, `captcha`, `macet`,
dan toko lain yang berjalan bersamaan (label `[tiktok#N]`); (3) ulangi dengan `--uji-baca` pada toko itu untuk
melihat apakah berulang. `alasan_gagal` dan `error` mencatat sebab penolakan (mis. "riwayat lama belum termuat
penuh"), dikelompokkan di bagian *PENYEBAB GAGAL* laporan. Nama pembeli **tidak pernah** masuk metrik.

## 9. Pengujian

- `tests/test_optimalisasi.py` (41 tes): metrik (fase, thread, anomali, seed berkas, gagal tulis, rotasi,
  privasi), performa (bawaan sama dengan perilaku lama, prioritas, nilai buruk, batas), penjadwal (urutan,
  batas N, port per slot, satu akun tidak bersamaan, kegagalan terisolasi, mulai bertahap), laporan, integrasi
  chat dengan browser palsu, dan RunManager paralel (hentikan, gagal sebagian).
- Seluruh 211 tes lama tetap lulus tanpa diubah. Metrik tes diarahkan ke berkas sementara agar tidak
  mencemari `data/log/metrik.jsonl` (lihat `tests/__init__.py`).
- Live baca-saja pada akun nyata: TikTok N=1/2/3/4 dan Shopee N=1/2, tanpa satu pun pesan terkirim.

## 10. Tinjauan log 18 Des 2026

Sumber: `--laporan-error`, `--laporan-metrik`, `fu-2026-12-18.log`. Run kirim 07:25-08:39 (227 pesan terkirim) lalu
run ulang 08:47-08:57.

| Temuan | Bukti | Tindakan |
|---|---|---|
| Pesanan yang gagal dicek (`belum_ketik`, kotak chat tidak ditemukan) diulang tiap run dan menghentikan toko | 13 pesanan gagal >= 2x sejak 1 Des, **0 yang akhirnya terkirim**; ~45 dtk per percobaan. OLIOLIO.ID berhenti 2x dan satu pesanan baru (khu3wc88lj) tidak pernah tercoba karena tiga pesanan bermasalah di depannya | Hitungan `gagal_chat.json`; gagal ke-3 dibekukan `ditolak_tetap`; pesanan bermasalah dikerjakan paling akhir (pencegahan_pesan_ganda.md butir 12) |
| Sesi login TikTok habis tampil sebagai galat umum | YARRA STORE: `request order/list tidak tertangkap` 2x (07:37, 07:42), kartu toko tetap "siap" | Dikenali bila halaman dialihkan ke halaman masuk (`SesiHabis`), pesan jelas, tanpa percobaan ulang |
| Profil Shopee masih terkunci setelah toko sebelumnya menutup Chrome | Dry run 09:11: lollysweet dan Topikece gagal dibuka setelah menunggu 20 dtk; profil bebas ~40 dtk setelah Chrome ditutup | `BATAS_TUNGGU_BEBAS` 20 -> 60 dtk |
| Tab siap Shopee 2x lebih cepat tetapi sering ditunda karena RAM | Median terkirim: tab siap 15-16 dtk vs tab baru 33-47 dtk; ditunda karena RAM 109x (52 pada 15 Des, 30 pada 18 Des). Saat dry run dua marketplace bersamaan, RAM bebas hanya 455-818 MB (TikTok juga ditunda) | **Tidak diubah**: `satu_tab_ram_min_mb` tetap 1700. Sampel pesanan tab siap pada RAM < 1700 MB hanya 17 (tanpa macet), terlalu sedikit untuk menurunkan pengaman ketika RAM bebas bisa jatuh di bawah 500 MB. Cara aman mempercepat: tutup aplikasi lain yang berat selama run |
| Laporan error mencampur penyebab | "toko berhenti" 102 entri, satu kategori | Kategori baru: sesi login habis, gagal beruntun (kotak chat), dan bagian "GAGAL DICEK" |

Belum dikerjakan (butuh uji kirim terkendali, keputusan pemilik toko): `tab_siap_tiktok` (perkiraan hemat 8-10 dtk dari
21 dtk per pesanan TikTok). Pada dry run 18 Des opsi itu aktif tetapi seluruh pra-muat ditunda pengaman RAM
(`tab_siap_dilewati ram`), jadi jalur pra-muat TikTok belum teruji di Chrome asli. Ujinya: jalankan satu marketplace
saja agar RAM longgar, `FU_TAB_SIAP_TIKTOK=1 python main.py --toko NAMA --limit 3 --kirim`, cek chat manual,
pastikan tanpa `tidak_pasti`.
