"""Deteksi captcha / halaman verifikasi Shopee, dipakai oleh Pemantau (src/captcha.py).

Belum ada contoh captcha Shopee pada hasil sniff, jadi penandanya konservatif: halaman /verify/
(verifikasi trafik Shopee) atau elemen/iframe captcha yang benar-benar tampil."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

from ..browser import kunci_tab

SELECTOR = ('xpath://div[starts-with(@id,"captcha") or contains(@class,"shopee-captcha")] '
            '| //iframe[contains(@src,"captcha")]')


TOMBOL_UTAMA = 'xpath://button[contains(.,"Kembali ke Halaman Utama")] | //a[contains(.,"Kembali ke Halaman Utama")]'
JEDA_PULIH = 3.0  # detik minimal antar upaya memulihkan tab yang sama
_pulih_terakhir: dict[str, float] = {}


def _halaman_galat_trafik(url: str) -> bool:
    """/verify/traffic/error = "Halaman Tidak Tersedia", galat sesaat Shopee, bukan captcha."""
    u = (url or "").lower().split("?")[0]
    return "shopee" in u and "/verify/traffic/error" in u


def _pulihkan_galat_trafik(tab) -> None:
    """Klik "Kembali ke Halaman Utama" di tab itu. Tab tetap di luar layar; user tidak diganggu.
    Cadangan bila tombol tak ditemukan: buka `home_url` dari URL galat. Tidak pernah melempar."""
    try:
        kunci = str(getattr(tab, "tab_id", id(tab)))
        sekarang = time.monotonic()
        if sekarang - _pulih_terakhir.get(kunci, -JEDA_PULIH) < JEDA_PULIH:
            return
        _pulih_terakhir[kunci] = sekarang
        url = tab.url or ""
        tombol = tab.ele(TOMBOL_UTAMA, timeout=0)
        if tombol:
            tombol.click()
            return
        home = (parse_qs(urlparse(url).query).get("home_url") or [""])[0]
        if home.startswith("https://") and "shopee" in urlparse(home).netloc:
            tab.get(home)
    except Exception:
        pass


def _terlihat_di_tab(tab) -> bool:
    try:
        url = (tab.url or "").lower().split("?")[0]
        if _halaman_galat_trafik(url):
            _pulihkan_galat_trafik(tab)  # bukan captcha: dipulihkan diam-diam, jendela tidak dimunculkan
            return False
        if "shopee" in url and "/verify/" in url:
            return True
        return any(e.states.is_displayed for e in tab.eles(SELECTOR, timeout=0))
    except Exception:
        return False


def tab_bercaptcha(browser):
    try:
        with kunci_tab(browser):
            tabs = browser.get_tabs()
        return next((t for t in tabs if _terlihat_di_tab(t)), None)
    except Exception:
        return None
