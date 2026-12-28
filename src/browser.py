"""Pengaturan Chrome yang dipakai bot (kirim pesan) dan login toko, supaya keduanya selalu sama."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.request
from pathlib import Path

import psutil
import websocket
from DrissionPage import Chromium, ChromiumOptions
from DrissionPage._base.driver import BrowserDriver
from DrissionPage.errors import BrowserConnectError, PageDisconnectedError

from . import logs
from .config import LOCAL_PORT
from .jendela import ARGUMEN_TETAP_AKTIF
from .macet import matikan_proses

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


def buang_chrome(alamat: str) -> None:
    """Tutup Chrome bot di `alamat` dan hapus sambungannya dari cache DrissionPage.

    DrissionPage 4.1 menyimpan sambungan per id Chrome dan tidak membuang yang sudah putus. Selama Chrome
    itu masih hidup, setiap Chromium() berikutnya di port yang sama memakai sambungan mati tersebut."""
    port = int(alamat.rpartition(":")[2])
    if not _port_terpakai(port):
        return
    try:  # tanpa proxy: alamat lokal
        buka = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        with buka(f"http://{alamat}/json/version", timeout=5) as r:
            url = json.load(r)["webSocketDebuggerUrl"]
        ident = url.rsplit("/", 1)[-1]
        BrowserDriver.BROWSERS.pop(ident, None)
        Chromium._BROWSERS.pop(ident, None)
        ws = websocket.create_connection(url, timeout=5, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Browser.close"}))
            ws.recv()
        finally:
            ws.close()
    except Exception as e:  # Chrome tidak menjawab: dimatikan paksa di bawah
        logs.log.warning("Chrome bot %s tidak bisa ditutup baik-baik: %r", alamat, e)
    if tunggu_port_bebas(alamat, 5):
        return
    for c in psutil.net_connections("tcp"):
        if c.status == psutil.CONN_LISTEN and c.laddr.port == port and c.pid:
            matikan_proses(c.pid)
    tunggu_port_bebas(alamat, 5)


def buka_chromium(co, buat=Chromium):
    """`buat(co)` yang sambungannya terbukti hidup. Bila putus, Chrome di port itu dibuang dan dicoba sekali
    lagi; kegagalan kedua pun dibersihkan supaya toko berikutnya di port yang sama mulai dari Chrome baru."""
    for ke in (1, 2):
        try:
            br = buat(co)
            br.latest_tab  # objek lama dari cache baru ketahuan mati saat dipakai
            return br
        except (PageDisconnectedError, BrowserConnectError, AttributeError) as e:  # AttributeError: objek setengah jadi
            logs.log.warning("sambungan ke Chrome %s gagal (percobaan %d/2): %r", co.address, ke, e)
            buang_chrome(co.address)
            if ke == 2:
                raise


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
