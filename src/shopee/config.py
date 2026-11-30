"""Konstanta Shopee."""

from __future__ import annotations

from ..config import ROOT

BASE_URL = "https://seller.shopee.co.id"
URL_PORTAL_TOKO = f"{BASE_URL}/portal/shop"
URL_BELUM_BAYAR = f"{BASE_URL}/portal/sale/order?type=unpaid"

# Profil Chrome & daftar toko dipakai bersama project balas-ulasan-otomatis (config-nya hanya DIBACA).
# Lokasinya bisa diganti lewat data/shopee.json: {"sumber": "D:\\folder-lain"}
SUMBER_BAWAAN = r"C:\balas-ulasan-otomatis"
FILE_PENGATURAN = ROOT / "data" / "shopee.json"
DIR_TOKO = ROOT / "data" / "shopee" / "stores"  # sengaja terpisah dari data/stores (TikTok)

TAB_BELUM_BAYAR = 200            # order_list_tab "Belum Bayar"
UKURAN_HALAMAN = 40
UKURAN_KARTU = 5                 # sama dengan yang dikirim halaman Seller Centre
MAKS_HALAMAN = 100
STATUS_BELUM_BAYAR = ("belum bayar", "unpaid")

BATAS_RIWAYAT = 20               # limit satu halaman riwayat minichat
# Request pengiriman chat. Diblokir di level browser pada setiap tab yang hanya boleh membaca.
BLOKIR_KIRIM = ["*webchat/api/*/messages?_uid=*", "*webchat/api/*mini/messages?*", "*webchat/api/*typing_status*"]
