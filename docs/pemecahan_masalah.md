# Pemecahan masalah

| Gejala | Penyebab | Solusi |
|---|---|---|
| `run.lock terkunci: program lain sedang jalan` | Proses lain masih memegang toko itu | Tutup program lain tersebut. Sisa berkas `run.lock` dari program yang mati/ditutup paksa tidak memblokir dan tidak perlu dihapus |
| Output `MACET: tidak ada kemajuan 300 detik` | Chrome atau pustaka browser berhenti merespons | Tidak perlu tindakan: Chrome dimatikan dan toko diulang otomatis (maksimal 2 kali), lalu lanjut ke toko berikutnya. Pesanan yang sudah tercatat tidak dikirim ulang. Posisi macet tercatat di `error.log`. Waktu menunggu captcha tidak dihitung. Kirim dengan `--limit` tidak diulang. Kode: `src/macet.py` |
| Kartu toko Berhenti: "Kotak chat belum tampil/tidak bisa diklik" | Layout halaman belum siap saat bot mengklik | Jalankan lagi; pesanan tidak terkunci karena log ditulis setelah klik berhasil |
| Berhenti: "Kotak chat tidak ditemukan/tidak bisa diklik" pada pesanan pertama | Halaman lambat atau selector berubah | Coba lagi; bila terus terjadi, tampilan TikTok mungkin berubah dan aplikasi perlu diperbarui |
| Output: "percakapan yang tampil bukan milik pembeli ..." | Halaman masih menampilkan percakapan lain; bot sengaja tidak mengirim | Tidak perlu tindakan; dicoba lagi pada run berikutnya |
| Output: "riwayat lama belum termuat penuh" | Riwayat chat panjang | Kirim manual untuk pesanan itu atau abaikan |
| Pesanan berstatus **Perlu dicek** | Pengiriman tidak terverifikasi | Cek chat pesanan itu manual. Lihat [log_pengiriman.md](log_pengiriman.md) |
| "sesi login TikTok habis (dialihkan ke halaman masuk) - klik Login pada kartu toko" | Sesi login toko kedaluwarsa; halaman pesanan dialihkan ke halaman masuk. Tidak diulang karena pasti gagal lagi | Klik **⟳ Login ulang** pada kartu toko, lalu jalankan toko itu lagi |
| "request order/list tidak tertangkap - cek login/cookies" | Cookies kedaluwarsa (halaman tidak sedang di halaman masuk) atau jaringan lambat | Klik **⟳ Login ulang** pada kartu toko. Kartu toko tetap tampil "siap" walau sesi sudah habis; hanya kegagalan ini yang menandakannya |
| Pesanan **Perlu dicek** dan di `--laporan-error` tertulis "GAGAL DICEK" | Chat pembeli itu berkali-kali tidak punya kotak input (akun pembeli tidak aktif/chat dibatasi) | Setelah gagal ke-3 pesanan dibekukan sebagai `ditolak_tetap`. Cek chat manual; hapus catatannya di `send_log.json` bila ingin dicoba lagi ([pencegahan_pesan_ganda.md](pencegahan_pesan_ganda.md) butir 12) |
| "seller_id ... ternyata milik toko ..." | Cookies atau login ke akun toko lain | Login ulang dengan akun yang benar; hapus `store.json` hanya bila memang disengaja |
| Login ditolak: "port dipakai" | Chrome bot lain masih berjalan | Tutup jendela Chrome bot yang tersisa |
| Server gagal dibuka karena port 8765 sudah dipakai | Server web yang lama masih berjalan | Tutup jendela `.bat` yang lama |
| UI tidak mengikuti perubahan kode Python | Server lama masih berjalan | Tutup jendela `.bat`, jalankan lagi |
| `Python 3 tidak ditemukan di PATH` | Python belum terpasang atau tidak di `PATH` | Pasang Python 3.10+ dan centang "Add to PATH" |
| `PermissionError` pada `send_log.json` | Berkas sedang dibaca saat diganti (Windows) | Sudah ditangani dengan percobaan ulang otomatis |

## Pop-up peringatan + suara

Saat proses terhenti (captcha, sesi habis, pengiriman tidak terverifikasi, error lain), muncul pop-up
di pojok kanan bawah layar disertai bunyi alarm. Pop-up selalu di atas jendela Chrome dan **menutup
sendiri setelah 10 detik** (atau klik **Tutup**). Pesan yang sama tetap tampil di kartu toko.

- **Captcha**: dipantau tiap 5 detik di semua tab Chrome bot. Pop-up muncul sekali per kemunculan.
  Jendela Chrome otomatis muncul; geser captcha di sana. Lihat [Jendela Chrome bot](#jendela-chrome-bot).
- Berhenti karena tombol **Hentikan** tidak memunculkan pop-up.
- Kode: `src/notif.py` (pop-up + suara, tkinter + winsound), `src/captcha.py` (pemantau).

## Ganti toko

Sebelum membuka toko berikutnya, bot menunggu pemantau captcha toko sebelumnya selesai dan port Chrome
dilepas. Karena itu pergantian toko bisa makan beberapa detik, terutama bila Chrome sempat mati sendiri.
Bila port tetap dipakai lebih dari 20 detik, hal itu dicatat di `data/log/error.log`.

## Jendela Chrome bot

Selama bot berjalan (kirim maupun dry-run), jendela Chrome ditempatkan **di luar layar** supaya tidak
mengganggu. Ikonnya tetap ada di taskbar. Jendela tidak di-minimize dan tidak headless.

- **Captcha terdeteksi**: jendela muncul di layar utama (maximized, selalu di atas) dan bot **menunggu**.
  Kira-kira 5-10 detik setelah captcha hilang, jendela disembunyikan lagi dan bot lanjut.
- Pesanan yang gagal karena captcha tidak dihitung dalam batas 3 kegagalan beruntun. Pesanan itu
  dilewati dan diproses lagi pada run berikutnya.
- Bot menunggu paling lama **10 menit**, lalu toko berhenti dan Chrome ditutup. Tombol **Hentikan**
  mengakhiri penantian kapan saja.
- **Fokus keyboard**: bila membuka tab membuat Chrome yang tersembunyi merebut fokus, fokus
  dikembalikan ke jendela Anda dalam sekejap (bot mengetuk tombol `Alt` sekali untuk itu). Tombol yang
  ditekan tepat pada saat itu bisa tidak masuk.
- **Login toko**: jendela tetap tampil di layar karena Anda login manual.
- Kode: `src/jendela.py`.

| Gejala | Solusi |
|---|---|
| Jendela bot tidak terlihat padahal ingin diperiksa | Wajar. Hentikan run bila perlu; log ada di `data/log/` |
| Pop-up captcha muncul tetapi jendela Chrome tidak | Klik ikon Chrome bot di taskbar, lalu cek `data/log/error.log` |

Folder `data/stores/<toko>/chrome-profile` bisa dihapus untuk mereset profil Chrome toko; lakukan
Login ulang setelahnya.

## Log berkas

Semua kejadian dan error tersimpan otomatis di `data/log/`, tidak perlu menyalin dari konsol:

| Berkas | Isi |
|---|---|
| `error.log` | Hanya peringatan dan error, lengkap dengan traceback. **Buka ini dulu.** |
| `fu-<tanggal>.log` | Seluruh output program per hari, tiap baris berstempel waktu. Berkas lebih dari 14 hari dihapus otomatis |

Yang tercatat: toko berhenti (beserta alasannya), error saat cek/kirim chat per percobaan, gagal ambil
daftar pesanan, login gagal, error server web, error pemantau captcha/pop-up, dan error tak
tertangani di thread mana pun. Kode: `src/logs.py`.
