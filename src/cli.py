"""CLI: python fu_pembayaran.py [--toko NAMA ...] [--kirim] [--limit N] [--pesan TEKS]"""

from __future__ import annotations

import argparse

from . import logs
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
    args = ap.parse_args()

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

    for toko in daftar:
        try:
            jalankan_toko(toko, args.kirim, args.limit, args.pesan)
        except Exception as e:  # satu toko gagal tidak menghentikan toko lain
            logs.galat(f"toko {toko.nama}", e)
