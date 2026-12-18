# Baris perintah

```bash
python main.py [--platform tiktok|shopee] [--toko NAMA] [--kirim] [--limit N] [--pesan TEKS]
```

| Opsi | Arti |
|---|---|
| `--platform` | `tiktok` (bawaan) atau `shopee` ([shopee.md](shopee.md)) |
| `--toko NAMA` | Nama toko (Shopee: username atau nama), boleh diulang. Bawaan: semua toko siap di platform itu |
| `--kirim` | Benar-benar mengirim. **Tanpa opsi ini adalah dry-run** |
| `--limit N` | Maksimal N pesanan per toko (0 = semua) |
| `--pesan TEKS` | Ganti teks pesan (bawaan: `PESAN_DEFAULT` di `src/config.py`, berakhir `~-pg`) |
| `--paralel N` | Proses N toko bersamaan di platform ini (hanya run ini). Bawaan 1, lihat [optimalisasi.md](optimalisasi.md) |
| `--jeda MIN MAX` | Jeda acak antar pesan, detik (hanya run ini). Bawaan `8 20` |
| `--uji-baca` | Benchmark baca-saja: dry-run yang memeriksa **semua** pesanan belum bayar walau sudah di-FU. Ditolak bila digabung `--kirim` |
| `--laporan-metrik` | Cetak laporan kecepatan & anomali dari `data/log/metrik.jsonl` lalu keluar. Memuat PERINGATAN (macet > 3/hari, `tidak_pasti` > 1 per 300 pesanan), BIAYA GAGAL (jam dan persen waktu kerja), dan durasi per mode tab |
| `--laporan-error [HARI]` | Ringkas `data/log/error.log` per kategori per hari (bawaan 7 hari terakhir), daftar pesanan `tidak_pasti` / `ditolak_tetap` / `mencoba` yang perlu dicek manual, pesanan yang gagal dicek dan menuju dibekukan (hanya nomor pesanan), dan biaya fallback tab lama lalu keluar |
| `--laporan-captcha` | Cetak ringkasan kemunculan captcha lalu keluar |

## Dry-run (aman)

```bash
python main.py --toko "NAMA TOKO" --limit 3
```

Dry-run membuka Chrome, mengambil daftar pesanan belum bayar, lalu **membuka chat tiap pesanan** dan
memutuskan. Tidak mengetik, tidak menekan Enter, tidak menulis log.

```
[1/3] 586...: PERLU KIRIM (pesan belum ada di chat)
[2/3] 586...: TIDAK PERLU KIRIM (pesan yang sama sudah ada di chat)
[3/3] 586...: TIDAK BISA DICEK (kotak input chat tidak ditemukan)
```

`TIDAK BISA DICEK` juga muncul bila percakapan atau riwayat tidak terverifikasi
(lihat [pencegahan_pesan_ganda.md](pencegahan_pesan_ganda.md)).

## Kirim sungguhan

```bash
python main.py --toko "NAMA TOKO" --limit 1 --kirim
```

Mengirim pesan nyata ke pembeli. Mulailah dari `--limit 1`, lalu cek chat pembelinya manual.
Jalankan perintah yang sama sekali lagi: pesanan tadi harus tidak diproses lagi.

## Catatan

- Nama pembeli tercetak di konsol oleh program. Samarkan bila Anda membagikan keluarannya.
- CLI dan UI web memakai kunci yang sama; keduanya tidak bisa menjalankan toko yang sama bersamaan.
- Template per toko di UI tidak dipakai CLI; CLI memakai `--pesan` atau `PESAN_DEFAULT`.
