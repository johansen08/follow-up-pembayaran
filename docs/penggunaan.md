# Penggunaan UI web

Jalankan `follow_up_pembayaran.bat`. Browser terbuka ke <http://127.0.0.1:8765>.
Menutup jendela hitam `.bat` menghentikan server.

Selama bot berjalan, jendela Chrome bot ditempatkan di luar layar dan hanya muncul saat ada captcha.
Rinciannya di [pemecahan_masalah.md](pemecahan_masalah.md#jendela-chrome-bot).

## Tab Toko

Pemilih **TikTok / Shopee** di atas daftar toko menentukan toko yang tampil. **Kirim sekarang** dan
*Terapkan ke semua toko* hanya berlaku untuk platform yang sedang tampil. Toko Shopee dibaca dari
konfigurasi akun, jadi tidak ada tombol tambah toko di sana ([shopee.md](shopee.md)). Bagian di bawah
menjelaskan toko TikTok; kartu Shopee bekerja sama.

Pertama kali, daftar toko kosong: klik **＋ Tambah toko**, isi nama toko, lalu klik **Login** pada kartunya.

- **Kartu toko** menampilkan status **Siap** (cookies ada) atau **Belum login**, serta
  cuplikan pesan yang akan dikirim.
- **Centang** kartu untuk memilih toko yang dijalankan. Toko Belum login tidak bisa dicentang.
  Tombol *Pilih semua siap* dan *Kosongkan* tersedia di atas kartu.
- **＋ Tambah toko** membuat folder data toko baru. Nama toko 2-40 karakter
  (huruf, angka, spasi, `.`, `_`, `-`).

## Inisial

Inisial dipasang di akhir pesan sebagai `~-pg` (untuk inisial `pg`).

- Klik chip untuk memilih inisial aktif. Chip ✕ menghapus.
- Tambah inisial baru (1-6 huruf atau angka) lewat kolom di bawah chip; langsung terpilih.
- Inisial aktif dipakai oleh seluruh toko pada run berikutnya.

## Template pesan

Klik **✎ Edit template** pada kartu. Panel di kanan berisi editor dan pratinjau.

- Variabel yang tersedia: `{toko}` dan `{inisial}`. Variabel lain **ditolak** karena akan
  terkirim apa adanya ke pembeli.
- Maksimal 1500 karakter, tidak boleh kosong.
- Perubahan tersimpan otomatis. *Terapkan ke semua toko* menyalin pesan itu ke semua toko.
- Template bawaan: pengingat pembayaran sebelum jam 12:00 yang berakhir `~-{inisial}`.

> Pengecekan "pesan sudah ada" mencocokkan 40 karakter awal pesan. Kalau Anda mengubah
> kalimat awal template, pesan lama tidak lagi dikenali. Lihat
> [pencegahan_pesan_ganda.md](pencegahan_pesan_ganda.md).

## Menjalankan

1. Centang toko, pastikan inisial benar.
2. Klik **Kirim sekarang**, lalu konfirmasi pada dialog.
3. Tampilan pindah ke tab **Log pengiriman** (lihat [log_pengiriman.md](log_pengiriman.md)).

Dalam satu marketplace, toko diproses satu per satu, dengan jeda acak 8-20 detik setelah tiap pesan
terkirim. **Hentikan** berhenti setelah pesanan yang sedang diproses selesai.

## TikTok dan Shopee bersamaan

TikTok dan Shopee bisa berjalan paralel, masing-masing dengan satu browser bot (paling banyak dua).

1. Di tab TikTok, centang toko lalu klik **Kirim sekarang**.
2. Kembali ke tab **Toko**, pilih **Shopee**, centang toko, lalu klik **Kirim sekarang** lagi.
   Urutannya boleh dibalik.

- Satu marketplace tidak pernah punya dua browser. Selama TikTok berjalan, tombol kirim dan centang
  toko TikTok terkunci sampai antrean TikTok selesai; Shopee tetap bisa dimulai.
- Marketplace yang selesai lebih dulu menutup browsernya, dan yang lain terus bekerja dengan satu
  browser sampai antreannya habis. Dari situ, marketplace yang sudah selesai boleh dijalankan lagi.
- Saat keduanya berjalan, ada tombol **Hentikan TikTok** dan **Hentikan Shopee** yang terpisah.
- Tab **Log pengiriman** menampilkan satu status per marketplace.
- Captcha hanya menahan marketplace yang terkena. Pop-up menyebut nama toko dan marketplacenya.
  Bila keduanya terkena, selesaikan keduanya; jendela yang satu terlihat setelah yang lain beres.
- Di konsol dan `data/log/fu-<tanggal>.log`, baris proses diberi awalan `[tiktok]` atau `[shopee]`.
- Login toko tetap hanya bisa saat tidak ada proses kirim yang berjalan.

Server yang sudah berjalan harus ditutup lalu dibuka lagi setelah aplikasi diperbarui.

UI tidak punya mode dry-run dan tidak punya batas jumlah pesan per toko. Untuk uji kecil
gunakan [cli.md](cli.md).
