"""Pengaturan Chrome yang dipakai bot (kirim pesan) dan login toko, supaya keduanya selalu sama."""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

from DrissionPage import ChromiumOptions

from . import logs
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


BATAS_PORT_BEBAS = 20.0  # detik menunggu Chrome yang ditutup melepas port debug-nya


def _port_terpakai(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def tunggu_port_bebas(alamat, batas: float = BATAS_PORT_BEBAS) -> bool:
    """Dipanggil setelah Chrome bot ditutup: proses Chrome bisa masih memegang port sesaat, padahal toko
    berikutnya memakai port yang sama. `alamat` = "host:port". False bila sampai `batas` masih dipakai
    (hanya dicatat; yang memutuskan tetap pembukaan Chrome berikutnya)."""
    host, _, port = str(alamat or "").rpartition(":")
    if not host or not port.isdigit():
        return True
    akhir = time.monotonic() + batas
    while _port_terpakai(int(port)):
        if time.monotonic() >= akhir:
            logs.log.warning("port Chrome bot %s masih dipakai %.0f detik setelah ditutup", port, batas)
            return False
        time.sleep(0.25)
    return True


def lokasi_chrome() -> str | None:
    """Google Chrome terpasang (bukan Chromium), atau None -> biarkan DrissionPage mencari sendiri."""
    return next((str(p) for p in _LOKASI_CHROME if p.is_file()), None)


# Thread penjadwal (src/penjadwal.py) memegang SLOT tetap; tiap slot punya port debug sendiri supaya beberapa
# Chrome TikTok bisa hidup bersamaan. Slot 0 = LOCAL_PORT (perilaku lama, satu-satunya yang dipakai login).
PORT_PER_SLOT = 1
_slot = threading.local()


def pakai_slot(nomor: int) -> None:
    """Dipanggil di awal thread kerja: Chrome yang dibuka thread ini memakai port slot-nya."""
    _slot.nomor = max(0, int(nomor))


def port_slot() -> int:
    return LOCAL_PORT + getattr(_slot, "nomor", 0) * PORT_PER_SLOT


def opsi_browser(profile_dir: Path) -> ChromiumOptions:
    """Chrome asli, tampak (tidak headless), skala 0.8, profil khusus toko, port lokal bot (menurut slot thread)."""
    co = ChromiumOptions().set_local_port(port_slot()).set_user_data_path(str(profile_dir))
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
