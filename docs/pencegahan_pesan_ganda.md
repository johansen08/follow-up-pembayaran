# Pencegahan pesan ganda dan salah kirim

Lapisan 3-5 di bawah khusus TikTok. Padanan Shopee ada di [shopee.md](shopee.md).

Mengirim pesan yang sama dua kali ke pembeli terasa seperti spam, dan salah kirim ke pembeli lain
lebih buruk. Pengamannya berlapis, dan semuanya condong ke **tidak mengirim** bila ragu.

## Lapisan

1. **Log per pesanan.** Pesanan yang sudah ada di `send_log.json` (`mencoba`, `terkirim`,
   `sudah_ada_di_chat`, `tidak_pasti`) tidak diproses lagi.
2. **Kunci per toko.** `run.lock` mencegah dua proses pada toko yang sama. Klik ganda Kirim ditolak.
3. **Identitas percakapan.** Halaman chat bisa sempat menampilkan percakapan lain. Bot hanya
   percaya halaman bila ID pesanan tampil dan header percakapan memuat nama yang cocok dengan
   pembeli pesanan itu (huruf awal, huruf akhir, panjang). Kartu terpilih di daftar, bila ada,
   harus sama.
4. **"Sudah ada" hanya dari gelembung pesan kita** (`.chatd-message--right pre` di dalam daftar
   pesan), bukan dari seluruh halaman. Yang dicocokkan 40 karakter awal pesan.
5. **Riwayat harus lengkap.** Teks halaman stabil dan penanda "Tidak ada pesan sebelumnya" tampil,
   kecuali pesan kita sudah ketemu.
6. **Cek ulang sebelum mengetik.** Halaman yang berpindah di tengah proses membatalkan pengiriman.
7. **Catat sebelum mengetik.** Status `mencoba` ditulis setelah kotak input terbukti bisa diklik
   dan tepat sebelum mengetik, jadi crash setelah Enter pun tidak mengulang pengiriman.
8. **Berhenti saat tidak pasti.** Enter ditekan tetapi pesan tidak terverifikasi: toko berhenti dan
   pesanan tidak dikirim ulang.
9. **Enter yang belum pernah ditekan bukan "tidak pasti".** Hanya Enter yang mengirim. Bila pengetikan
   gagal sebelum Enter (isi kotak, fokus, atau percakapan tidak sesuai; koneksi putus saat mengetik),
   hasilnya `batal_sebelum_enter`: catatan `mencoba` dihapus (`LogKirim.hapus_percobaan`, hanya untuk
   status `mencoba`), pesanan dicoba lagi pada run berikutnya, dan toko tidak berhenti kecuali
   3 pesanan gagal beruntun. Berlaku untuk Shopee.
10. **Penolakan tetap.** Nama pembeli di percakapan tidak cocok, atau chat diblokir/dibatasi: hasil
    `ditolak_tetap`, dicatat di log dan tidak dicoba lagi tiap run (tidak dihitung gagal beruntun).
    Tampil sebagai "Perlu dicek" di UI. Untuk mencoba lagi, hapus catatannya di `send_log.json`.
12. **Gagal dicek berulang dibekukan.** Pesanan yang hasilnya `belum_ketik` (kotak chat tidak ditemukan) dihitung
    di `gagal_chat.json` (satu berkas per toko, di samping `send_log.json`). Gagal ke-3 lintas run: dicatat
    `ditolak_tetap` (tampil "Perlu dicek"; hapus catatannya di `send_log.json` untuk mencoba lagi). Alasannya data
    1-18 Des: 13 pesanan gagal >= 2x dan tak satu pun akhirnya terkirim, padahal tiap percobaan ~45 dtk dan tiga
    kegagalan beruntun menghentikan toko. Pesanan yang pernah gagal juga **dikerjakan paling akhir**, jadi
    pesanan baru tidak ikut tertahan. Berkas `gagal_chat.json` tidak mengubah arti log kirim: pesanan di dalamnya
    tetap boleh dicoba. Berkas rusak diabaikan (dianggap kosong). Hitungan dihapus saat pesanan terkirim.

11. **Batas waktu per pesanan hanya SEBELUM mengetik.** `batas_pesanan` (bawaan 120 dtk) menutup tab pesanan yang
    macet; hasilnya `belum_ketik` dan tidak diulang pada pesanan itu. Penjaga mengambil keputusan dan
    `titik_tanpa_balik()` dalam satu kunci: bila penjaga menang, pengetikan dibatalkan sebelum log `mencoba`
    ditulis; bila titik itu lebih dulu, penjaga tidak pernah bertindak lagi. Setelah mengetik berlaku verifikasi
    biasa (`tidak_pasti` bila ragu).

## Bila ragu, bot tidak mengirim

Hasil `belum_ketik` (tidak dicatat, dicoba lagi pada run berikutnya) muncul bila:

- kotak input tidak ditemukan atau tidak bisa diklik;
- ID pesanan atau header pembeli tidak cocok setelah menunggu 20 detik;
- daftar pesan tidak ditemukan;
- riwayat tidak stabil atau belum lengkap.

## Batas yang perlu diketahui

- Dua pembeli berbeda dengan huruf awal, huruf akhir, dan panjang nama yang sama bisa lolos
  pencocokan nama. Risikonya kecil dan dilapisi pengecekan lain, tetapi tidak nol.
- Mengubah kalimat awal template membuat pesan lama tidak dikenali.
- Pesanan tanpa nama pembeli (`?`) tidak bisa diverifikasi dan tidak dikirim.
- Menghapus `send_log.json` melepas lapisan 1; lapisan 3-5 tetap melindungi.

Kode: `src/chat.py` dan `src/runner.py`.
