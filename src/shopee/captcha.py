"""Deteksi captcha / halaman verifikasi Shopee, dipakai oleh Pemantau (src/captcha.py).

Belum ada contoh captcha Shopee pada hasil sniff, jadi penandanya konservatif: halaman /verify/
(verifikasi trafik Shopee) atau elemen/iframe captcha yang benar-benar tampil."""

from __future__ import annotations

from ..browser import kunci_tab

SELECTOR = ('xpath://div[starts-with(@id,"captcha") or contains(@class,"shopee-captcha")] '
            '| //iframe[contains(@src,"captcha")]')


def _terlihat_di_tab(tab) -> bool:
    try:
        url = (tab.url or "").lower().split("?")[0]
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
