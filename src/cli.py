"""CLI: python fu_pembayaran.py [--toko NAMA ...] [--kirim] [--limit N] [--pesan TEKS]"""

from __future__ import annotations

import argparse

from . import logs, metrik, penjadwal, performa
from .config import PESAN_DEFAULT
from .runner import jalankan_toko
from .shopee import toko as toko_shopee
from .stores import cari_toko, semua_toko, siapkan_folder


def main() -> None:
    ap = argparse.ArgumentParser(description="Follow-up pembayaran TikTok Seller & Shopee (default: DRY-RUN)")
    ap.add_argument("--platform", choices=("tiktok", "shopee"), default="tiktok",
                    help="marketplace (default: tiktok)")
    ap.add_argument("--toko", action="append", metavar="NAMA",
                    help="nama toko (boleh berulang); default: semua toko siap di platform itu. "
                    f"TikTok: {', '.join(t.nama for t in semua_toko()) or '(belum ada, tambahkan lewat UI)'}; "
                    f"Shopee: {', '.join(t.username for t in toko_shopee.semua_toko()) or '(tidak ada konfigurasi)'}")
    ap.add_argument("--kirim", action="store_true", help="benar-benar kirim pesan (default dry-run)")
    ap.add_argument("--limit", type=int, default=0, help="maks. pesan per toko (0 = semua)")
    ap.add_argument("--pesan", default=PESAN_DEFAULT, help="ganti teks pesan")
    ap.add_argument("--laporan-captcha", action="store_true",
                    help="tampilkan ringkasan kemunculan captcha (data/log/captcha.jsonl) lalu keluar")
    ap.add_argument("--laporan-error", nargs="?", type=int, const=7, metavar="HARI",
                    help="ringkasan error.log per kategori per hari (bawaan 7 hari terakhir), pesanan yang perlu "
                    "dicek manual, dan biaya fallback, lalu keluar")
    ap.add_argument("--laporan-metrik", action="store_true",
                    help="tampilkan laporan kecepatan & anomali (data/log/metrik.jsonl) lalu keluar")
    ap.add_argument("--uji-baca", action="store_true",
                    help="benchmark baca-saja: dry-run yang memeriksa SEMUA pesanan belum bayar walau sudah di-FU "
                    "(tidak mengetik/mengirim; ditolak bila dipakai bersama --kirim)")
    ap.add_argument("--paralel", type=int, metavar="N",
                    help="jumlah toko yang diproses bersamaan di platform ini (hanya untuk run ini; "
                    "bawaan: data/performa.json atau 1)")
    ap.add_argument("--jeda", type=float, nargs=2, metavar=("MIN", "MAX"),
                    help="jeda acak antar pesan dalam detik (hanya untuk run ini; bawaan 8 20)")
    ap.add_argument("--satu-tab", action="store_true",
                    help="Shopee: pakai ulang satu tab daftar pesanan (hanya untuk run ini; bawaan: "
                    "data/performa.json atau mati)")
    ap.add_argument("--tab-siap", action="store_true",
                    help="muat tab chat pesanan berikutnya lebih dulu di dalam jeda, dipakai sekali "
                    "(hanya untuk run ini; bawaan: data/performa.json atau mati)")
    args = ap.parse_args()

    if args.laporan_error is not None:
        from .laporan_error import laporan as laporan_error
        print(laporan_error(max(1, args.laporan_error)))
        return

    if args.laporan_metrik:
        from .laporan_metrik import laporan
        print(laporan())
        return

    if args.laporan_captcha:
        from .captcha_log import laporan
        print(laporan())
        return

    siapkan_folder()
    logs.aktifkan()
    if args.platform == "shopee":
        cari, semua = toko_shopee.cari_toko, toko_shopee.semua_toko
        kosong = toko_shopee.baca_daftar()[1] or "Tidak ada toko Shopee yang sudah login"
    else:
        cari, semua = cari_toko, semua_toko
        kosong = "Tidak ada toko dengan cookies.json di data/stores/<nama_toko>/"
    daftar = [cari(n) for n in args.toko] if args.toko else [t for t in semua() if t.siap()]
    if not daftar:
        raise SystemExit(kosong)

    if args.uji_baca and args.kirim:
        raise SystemExit("--uji-baca hanya untuk dry-run; jangan digabung dengan --kirim")
    performa.atur_override(jeda=tuple(args.jeda) if args.jeda else None, paralel=args.paralel,
                          satu_tab=True if args.satu_tab else None,
                          tab_siap=True if args.tab_siap else None)
    metrik.catat("run_mulai", toko=[t.slug for t in daftar], kirim=args.kirim, konfig=performa.ringkasan())

    def kerja(toko) -> None:
        try:
            jalankan_toko(toko, args.kirim, args.limit, args.pesan, **({"abaikan_log": True} if args.uji_baca else {}))
        except Exception as e:  # satu toko gagal tidak menghentikan toko lain
            logs.galat(f"toko {toko.nama}", e)

    penjadwal.jalankan(daftar, kerja, performa.paralel(args.platform),
                       nama_thread=logs.AWALAN_THREAD_JALUR + args.platform)
