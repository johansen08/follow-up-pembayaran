"""Bagian khusus Shopee dari alur satu toko; alur kirimnya sendiri ada di src/runner.py."""

from __future__ import annotations

from typing import Callable

from . import chat, orders, sesi
from .config import URL_BELUM_BAYAR
from .toko import TokoShopee, periksa_identitas

obrolan = chat  # memuat siapkan_tab: pra-muat tab di dalam jeda (opsi tab_siap_shopee)


def buka_browser(toko: TokoShopee):
    return sesi.buka_chrome(toko)


def ambil_pesanan(browser, toko: TokoShopee, tunggu_captcha: Callable[[], bool] | None = None) -> list[dict]:
    tab = browser.latest_tab
    try:
        shop_id = sesi.masuk_toko(tab, toko)
    except Exception:
        if not (tunggu_captcha and tunggu_captcha()):
            raise
        shop_id = sesi.masuk_toko(tab, toko)  # tadi tertahan captcha
    periksa_identitas(toko, shop_id)
    # token sesi toko baru dipasang oleh halamannya; tanpa ini API pesanan menjawab 403 'token not found'
    sesi.buka_halaman(tab, URL_BELUM_BAYAR, toko)
    return orders.ambil_pesanan_belum_bayar(tab, shop_id, tunggu_captcha=tunggu_captcha)


def tutup_browser(browser) -> None:
    chat.lupakan_tab(browser)
    sesi.tutup_chrome(browser)
