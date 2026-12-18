# Follow-up pembayaran Shopee

Dokumen ini memuat rancangan, dasar datanya (hasil sniff Seller Centre dan pemeriksaan di Chrome
asli), serta cara memakainya.

## Cara memakai

1. Pastikan project `balas-ulasan-otomatis` ada di `C:\balas-ulasan-otomatis` dan akunnya sudah login.
   Lokasi lain: buat `data/shopee.json` berisi `{"sumber": "D:\\folder-lain"}`.
2. Tutup program lain yang memakai profil Chrome Shopee yang sama (mis. balas ulasan akun itu).
3. Uji tanpa mengirim:

   ```bash
   python main.py --platform shopee --toko USERNAME_TOKO --limit 3
   ```

4. Uji kirim **satu** pesanan, lalu cek chat pembelinya secara manual:

   ```bash
   python main.py --platform shopee --toko USERNAME_TOKO --limit 1 --kirim
   ```

5. Pemakaian harian lewat UI web: pilih **Shopee** di atas daftar toko, centang toko, **Kirim sekarang**.
   Hanya toko di platform yang sedang tampil yang dijalankan.

## Toko, akun, dan login

- Daftar toko dibaca dari `config.json` milik `balas-ulasan-otomatis` (`accounts.<akun>.stores`).
  Aplikasi ini **tidak pernah menulis** berkas itu. Menambah toko Shopee dilakukan di sana.
- Satu akun = satu profil Chrome + satu port. Beberapa sub toko berbagi login yang sama.
- Cookies tidak disalin: profil Chrome akun dipakai langsung. Status **Siap** dibaca dari cookie
  sesi (`SPC_SC_SESSION` / `SPC_SC_OFFLINE_TOKEN`) di profil itu.
- Tombol **Login** membuka Chrome profil akun. Login (termasuk OTP) dilakukan manual. Berhasil hanya
  setelah bot bisa masuk ke toko tersebut.
- Bila sesi kedaluwarsa di tengah jalan, bot mencoba memilih akun yang **sudah tersimpan** di halaman
  "Pilih Akun". Bot tidak pernah mengetik username, sandi, atau OTP.
- Profil yang sedang dipakai program lain **ditolak**. Chrome milik program lain tidak diambil alih
  dan tidak dimatikan. Sebaliknya, selama bot ini berjalan, jangan jalankan balas ulasan pada akun
  yang sama.

Data milik aplikasi: `data/shopee/stores/<username>/` (`send_log.json`, `store.json` berisi
`shop_id`, `meta.json` berisi template, `run.lock`). Terpisah total dari `data/stores/` (TikTok).

## Alur satu toko

```
buka Chrome profil akun (di luar layar)
 -> /portal/shop -> klik "Detail" pada baris username toko
 -> buktikan toko aktif lewat API shop_info (nama sama dengan config), ikat shop_id
 -> buka halaman Belum Bayar (memasang token sesi toko)
 -> ambil semua pesanan Belum Bayar (hanya membaca)
 -> buang yang sudah ada di send_log.json
 -> untuk tiap pesanan, di tab baru:
      pastikan tab yang dimuat benar-benar Belum Bayar
      cari No. Pesanan -> klik ikon chat di kartunya -> verifikasi identitas & riwayat
      putuskan -> klik kotak chat -> catat 'mencoba' -> ketik -> Enter -> verifikasi
      -> jeda acak 8-20 detik
```

Run lock, rekonsiliasi `tidak_pasti`, batas 3 gagal beruntun, tombol Hentikan, penjaga macet,
pemantau captcha, dan pop-up peringatan sama dengan TikTok (`src/runner.py`).

## Opsi satu tab (bawaan mati)

Secara bawaan tiap pesanan membuka tab baru dan memuat ulang halaman Belum Bayar. Dengan opsi ini satu tab
daftar pesanan dipakai ulang; hanya pesanan pertama yang memuat halaman. Pengiriman tetap lewat UI.

Menyalakan: tambahkan `"satu_tab_shopee": true` di `data/performa.json` (berlaku juga untuk UI web), atau
untuk satu kali jalan:

```bash
python main.py --platform shopee --toko USERNAME_TOKO --satu-tab --limit 3
```

- Semua pemeriksaan di bagian pencegahan pesan ganda tetap berlaku. Request pencarian di tab lama tetap
  wajib berasal dari tab Belum Bayar.
- Gagal apa pun **sebelum mengetik** di tab lama: tab ditutup dan pesanan diulang di tab baru.
  Setelah mengetik tidak pernah diulang.
- Tab baru juga dipakai bila pembelinya sama dengan pesanan sebelumnya, setelah 30 pesanan, saat berganti
  antara baca-saja dan kirim, dan untuk memastikan pesan yang responsnya hilang.
- **Pengaman RAM**: bila RAM bebas di bawah 1700 MB (`"satu_tab_ram_min_mb"` di `data/performa.json`,
  atau `FU_SATU_TAB_RAM_MIN_MB`; 0 = pengaman mati), pesanan itu memakai tab baru dan tab simpanan ditutup.
  Dicek di awal dan akhir tiap pesanan; keadaan RAM yang tidak terbaca dianggap kurang. Alasannya: pada
  komputer dengan RAM bebas rendah, tab yang dipakai ulang tidak lebih cepat dan pengulangan di tab baru
  bisa sangat lambat (hingga 300 detik). Ambang 1700 MB berasal dari satu rangkaian pengukuran
  (9 Des 2026), bukan nilai yang sudah teruji luas. Pesan `satu tab ditunda: RAM bebas ...` di log
  menandakan pengaman bekerja; di mesin dengan RAM bebas hanya 1-2 GB, opsi ini akan sering tertunda.
- **Tab lama gagal cepat**: sebelum dipakai ulang tab diperiksa satu panggilan (<= 3 dtk: terlihat, kolom dan
  tombol cari tampil, tanpa popup); tab yang tidak sehat diganti seketika. Selama dipakai, batas tunggu
  lebih pendek (`BATAS_LAMA` di `chat.py`). Tiap kegagalan tab lama mencatat `diag_tab_lama` di metrik
  (keadaan halaman, RAM, urutan pemakaian; tanpa nama pembeli).
- **Tab siap (pra-muat di dalam jeda)**, bawaan mati: `"tab_siap_shopee": true` di `data/performa.json`, env
  `FU_TAB_SIAP_SHOPEE=1`, atau `--tab-siap`. Setelah satu pesanan selesai, runner memuat tab pesanan berikutnya
  DI DALAM jeda 8-20 dtk: tab dibuka, kolom cari dirender, dan tab Belum Bayar dibuktikan dari request
  (`_pastikan_belum_bayar`). Tab itu dipakai SEKALI lalu ditutup, jadi tidak ada keadaan yang terbawa seperti
  pada mode satu tab. Jeda total tidak dikurangi; bila muat halaman (~15-19 dtk) lebih lama dari jedanya, jeda
  nyata ikut memanjang. Gagal menyiapkan = pesanan berikutnya membuka tab sendiri. Memakai pengaman RAM yang
  sama (dua tab hidup bersamaan). Metrik: `tab_siap` dan `umur_tab_siap` di baris order; `tab_siap` di jenis sendiri.
- **Tanpa jeda tetap 2 dtk**: sesudah request daftar awal diterima, bot menunggu kartu pesanan pertama tampil
  (`_tunggu_daftar_terender`), bukan `sleep(2)`. Daftar kosong tetap menunggu sampai 2 dtk.
- **Batas waktu per pesanan** (`batas_pesanan`, bawaan 120 dtk, 0 = mati): pesanan yang belum sampai ke titik
  mengetik dalam waktu itu dihentikan dengan menutup tabnya (`belum_ketik`, dicoba lagi run berikutnya), tanpa
  menyalakan ulang Chrome. Waktu menunggu captcha tidak dihitung. Berlaku juga untuk TikTok.
- Sudah diuji baca-saja (6 pesanan, 1 toko): sekitar 4-5 detik per pesanan, hasil sama dengan tab baru.
  **Belum diuji pada pengiriman nyata.** Uji pertama: `--satu-tab --limit 3 --kirim` pada satu toko, lalu
  cek chat ketiga pembeli secara manual. Mematikan: hapus pengaturannya.

## Temuan dari data

| Temuan | Dipakai untuk |
|---|---|
| Belum Bayar = `search_order_list_index` dengan `order_list_tab: 200`, 40 per halaman | Ambil pesanan |
| Rincian = `get_order_list_card_list`, 5 pesanan per permintaan | No. pesanan, pembeli, total, status |
| Kartu memuat `buyer_info.user_id` dan `username` (tidak disamarkan) | Bukti identitas pembeli |
| Klik ikon chat mengirim `conversation/redirection` (`user_id`, `shop_id`) dan dijawab `to_id` | Memastikan percakapan benar |
| Riwayat `conversations/<id>/messages`, 20 terbaru, memuat `from_shop_id`, `source_content.order_id`, waktu | Deteksi duplikat |
| Sebagian teks FU **tidak** memuat `order_id` | Deteksi tidak boleh hanya mengandalkan tautan pesanan |
| Kirim pertama menghasilkan dua request: kartu pesanan, lalu teks | "Terkirim" hanya dari request teks |
| API pesanan menjawab 403 `token not found` sebelum halaman pesanan dimuat | Halaman dimuat dulu |
| Tur onboarding memaksa halaman ke tab **Semua** dan membuang `?type=unpaid` | Tab dibuktikan dari request |
| Pada tur itu, tab **tampak** pindah ke Belum Bayar tetapi permintaannya tetap tab Semua | Tampilan tidak dipercaya |

Pembacaan daftar pesanan memakai `fetch()` di konteks halaman. Pengiriman chat **selalu** lewat UI,
tidak pernah lewat API langsung.

## Pencegahan pesan ganda dan salah kirim

Di atas lapisan bersama (log per pesanan, kunci per toko, catat sebelum mengetik, berhenti saat tidak
pasti, lihat [pencegahan_pesan_ganda.md](pencegahan_pesan_ganda.md)):

1. **Tab Belum Bayar dibuktikan dari request**, saat halaman dimuat dan saat mencari pesanan. Tanpa
   ini pesanan yang sudah dibayar bisa ikut ditemukan.
2. **Pesanan dicek ulang** tepat sebelum chat dibuka. Sudah tidak Belum Bayar: dilewati, tidak
   dicatat, tidak dihitung gagal.
3. **Kartu harus tepat satu** dengan No. Pesanan dan username yang persis sama.
4. **Identitas dari jaringan**: `user_id` pembeli dan `shop_id` toko harus cocok pada permintaan dan
   jawaban buka chat; semua pesan riwayat harus milik percakapan itu; nama di header minichat harus
   sama dengan username.
5. **Keputusan duplikat** (hanya pesan dari toko yang dihitung):

   | Kondisi di riwayat | Hasil |
   |---|---|
   | Teks FU bertaut ke pesanan ini | `sudah_ada` (boleh menandai `terkirim`) |
   | Teks FU apa pun sejak pesanan dibuat atau dalam 24 jam terakhir | `sudah_dihubungi`, tidak dikirim |
   | Kartu pesanan ini sudah dikirim toko | `sudah_dihubungi`, tidak dikirim |
   | Hanya FU lama untuk pesanan lain | Boleh dikirim |

   "Teks FU" = memuat 40 karakter awal template aktif **atau** template bawaan. Tanggal pesanan
   dibaca dari 6 digit awal No. Pesanan (WIB). Bila tidak terbaca, FU kapan pun dianggap baru.
6. **Riwayat harus cukup**: bila 20 pesan yang termuat belum menjangkau batas waktu di atas, bot
   tidak mengirim.
7. **Pemeriksaan tidak bisa mengirim**: dry-run dan rekonsiliasi memblokir endpoint kirim dan
   "sedang mengetik" di level browser sebelum halaman dimuat.
8. **Sebelum Enter**: isi kotak harus sama persis, fokus keyboard di kotak itu, header masih pembeli
   yang sama.
9. **Terkirim** hanya bila server menjawab request kirim teks dengan pembeli dan teks yang benar.
   Bila jawabannya tidak tertangkap, chat dibaca ulang (diblokir untuk kirim) dan hanya FU yang
   bertaut ke pesanan ini yang diterima. Request menuju pembeli lain selalu menghentikan toko.

## Perbedaan dengan TikTok

- Satu pembeli dengan dua pesanan hanya menerima satu pesan per periode (pesanan kedua dilewati).
- Pembeli lama yang pernah di-FU untuk pesanan **sebelumnya** tetap di-FU untuk pesanan baru.

## Batas yang perlu diketahui

- Follow-up manual dengan kalimat yang sama sekali berbeda dan tanpa kartu pesanan tidak dikenali.
- Membuka chat menandai pesan pembeli sebagai **terbaca**, dan Shopee dapat menampilkan notifikasi
  "CS Admin telah bergabung". Ini juga terjadi saat dry-run, sama seperti membuka chat manual.
- Halaman captcha Shopee belum pernah terekam. Deteksinya (halaman `/verify/` atau elemen captcha)
  belum diuji pada captcha asli.
- Teks tombol dan status bergantung pada bahasa Seller Centre (Indonesia atau Inggris untuk status;
  "Detail" dan "Akun Utama/Sub Akun" harus Indonesia). Bila berubah, bot berhenti, bukan menebak.

## Pemecahan masalah

| Pesan | Arti dan solusi |
|---|---|
| Chrome akun Shopee 'x' sedang dipakai program lain | Tutup balas ulasan / login akun itu, lalu ulangi. Sesudah toko sebelumnya (satu akun) menutup Chrome, profil bisa masih terkunci sampai ~40 dtk; program menunggu sampai 60 dtk sebelum menyimpulkan dipakai program lain |
| Sesi Shopee habis | Klik **Login** pada kartu toko |
| Gagal masuk toko 'X' | Cek `name` dan username toko di `config.json` |
| shop_id sesi != yang tersimpan | Nama toko di config menunjuk toko lain. Hapus `store.json` hanya bila disengaja |
| halaman pesanan tidak terbuka di tab Belum Bayar | Ada popup/tur baru. Buka halaman pesanan manual sekali, tutup popupnya |
| riwayat chat terlalu panjang | Cek chat pesanan itu manual |
| N pesanan belum bayar tidak bisa dibaca | Format atau bahasa Seller Centre berubah; aplikasi perlu diperbarui |

## Modul

| Berkas (`src/shopee/`) | Peran |
|---|---|
| `toko.py` | Daftar toko dari config, folder data, pengikatan `shop_id` |
| `status.py` | Status login dari cookie profil |
| `sesi.py` | Chrome profil akun, pemulihan login, pindah sub toko, panggilan API baca |
| `orders.py` | Pesanan belum bayar |
| `chat.py` | Verifikasi, keputusan duplikat, kirim |
| `runner.py` | Sambungan ke alur bersama `src/runner.py` |
| `login.py`, `captcha.py` | Login manual dan deteksi captcha |
