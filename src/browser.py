"""Pengaturan Chrome yang dipakai bot (kirim pesan) dan login toko, supaya keduanya selalu sama."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from DrissionPage import ChromiumOptions

from .config import LOCAL_PORT
from .jendela import ARGUMEN_TETAP_AKTIF

# Setara Playwright: launch(channel="chrome", headless=False, args=['--force-device-scale-factor=0.8'])
SKALA_TAMPILAN = "--force-device-scale-factor=0.8"

_LOKASI_CHROME = (
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
)


# DrissionPage tidak aman bila get_tabs() (thread pemantau captcha) jalan bersamaan dengan new_tab():
# get_tabs() bisa mengambil alih tab baru lebih dulu, lalu new_tab() menunggunya TANPA batas waktu.
# Semua pembukaan, penutupan, dan pendaftaran tab wajib memegang kunci milik browsernya.
# Satu kunci PER browser: new_tab() yang macet di Chrome TikTok tidak boleh menahan Chrome Shopee
# yang berjalan bersamaan (kalau tertahan, penjaga macet ikut mematikan Chrome yang sehat).
_kunci_per_browser: dict[str, threading.RLock] = {}
_kunci_daftar = threading.Lock()


def kunci_tab(browser) -> threading.RLock:
    """Kunci tab untuk satu browser, dikenali dari alamat debug-nya (host:port)."""
    alamat = str(getattr(browser, "address", ""))
    with _kunci_daftar:
        return _kunci_per_browser.setdefault(alamat, threading.RLock())


def buka_tab(browser, url: str):
    """Tab baru yang memuat `url`. Halaman dimuat di luar kunci supaya pemantau captcha tidak tertahan."""
    with kunci_tab(browser):
        tab = browser.new_tab()
    try:
        tab.get(url)
    except Exception:
        try:
            with kunci_tab(browser):
                tab.close()
        except Exception:
            pass
        raise
    return tab


def lokasi_chrome() -> str | None:
    """Google Chrome terpasang (bukan Chromium), atau None -> biarkan DrissionPage mencari sendiri."""
    return next((str(p) for p in _LOKASI_CHROME if p.is_file()), None)


def opsi_browser(profile_dir: Path) -> ChromiumOptions:
    """Chrome asli, tampak (tidak headless), skala 0.8, profil khusus toko, port lokal bot."""
    co = ChromiumOptions().set_local_port(LOCAL_PORT).set_user_data_path(str(profile_dir))
    if (chrome := lokasi_chrome()):
        co.set_browser_path(chrome)
    co.headless(False)
    co.set_argument(SKALA_TAMPILAN)
    for argumen in ARGUMEN_TETAP_AKTIF:
        co.set_argument(argumen)
    # satu argumen saja: ganti bawaan DrissionPage (PrivacySandboxSettings4) dengan gabungannya
    co.remove_argument("--disable-features=PrivacySandboxSettings4")
    co.set_argument("--disable-features=PrivacySandboxSettings4,CalculateNativeWinOcclusion")
    return co
