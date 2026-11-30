"""Login akun Shopee: user login MANUAL (termasuk OTP) di jendela Chrome profil akun.

Satu akun Shopee memuat beberapa sub toko, jadi satu login berlaku untuk semua toko di akun itu.
Dinyatakan berhasil hanya setelah bot bisa masuk ke toko yang diminta dan shop_id-nya cocok.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from DrissionPage import Chromium

from .. import jendela
from ..browser import opsi_browser
from . import sesi
from .config import URL_PORTAL_TOKO
from .toko import TokoShopee, periksa_identitas

BATAS_MENIT = 10
STABIL_DETIK = 3  # halaman harus bertahan di luar login selama ini (SSO bisa bolak-balik)


def _buka(toko: TokoShopee):
    return Chromium(opsi_browser(toko.profile_dir).set_local_port(toko.port))


def kerja_chrome(toko: TokoShopee, lapor: Callable[[str, str], None], batal: threading.Event,
                 buka: Callable = _buka, tidur: Callable = time.sleep, jam: Callable = time.monotonic) -> str:
    """Return 'berhasil' / 'dibatalkan'; raise bila gagal. Dipanggil di dalam kunci toko."""
    sesi.pastikan_bebas(toko)
    browser = buka(toko)
    try:
        tab = browser.latest_tab
        jendela.tampilkan(browser, tab, tetap_di_atas=False)
        sesi.siapkan_tab(tab)
        tab.get(URL_PORTAL_TOKO)
        pesan = f"Login akun Shopee '{toko.akun}' di jendela Chrome yang terbuka. Jangan ditutup."
        lapor("menunggu", pesan)
        batas = jam() + BATAS_MENIT * 60
        keluar_sejak = None
        while True:
            if batal.is_set():
                return "dibatalkan"
            if jam() > batas:
                raise RuntimeError(f"Waktu login habis ({BATAS_MENIT} menit).")
            url = tab.url or ""
            if "seller.shopee.co.id/portal" in url and not sesi.di_halaman_login(url):
                if keluar_sejak is None:
                    keluar_sejak = jam()
                if jam() - keluar_sejak >= STABIL_DETIK:
                    lapor("memeriksa", f"Memeriksa toko {toko.nama}…")
                    try:
                        shop_id = sesi.masuk_toko(tab, toko)
                    except Exception as e:
                        if sesi.PESAN_SESI_HABIS not in str(e):
                            raise
                        keluar_sejak = None  # ternyata belum benar-benar masuk
                        lapor("menunggu", pesan)
                        continue
                    periksa_identitas(toko, shop_id)
                    return "berhasil"
            else:
                keluar_sejak = None
            tidur(1)
    finally:
        sesi.tutup_chrome(browser)
