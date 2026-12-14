"""Penjaga macet: bila run tidak menunjukkan kemajuan terlalu lama, Chrome bot dimatikan.

Sebagian perintah ke Chrome (mis. di dalam DrissionPage) menunggu tanpa batas waktu. Thread yang
macet tidak bisa dihentikan dari luar, tetapi mematikan Chrome memutus koneksinya sehingga
perintah itu gagal dan run bisa diulang. Runner memanggil `detak()` tiap ada kemajuan; waktu
menunggu user menyelesaikan captcha tidak dihitung.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import traceback
from typing import Callable

from . import logs, metrik

BATAS_MACET = 5 * 60  # detik tanpa kemajuan; satu pesanan yang paling lambat pun jauh di bawah ini
INTERVAL = 5.0
_lokal = threading.local()


class Macet(RuntimeError):
    """Sesi Chrome sudah dimatikan penjaga karena macet."""


def matikan_proses(pid: int) -> None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=30)


class PenjagaMacet:
    """Context manager. `ditunda()` True = sedang menunggu user, waktu tidak dihitung."""

    def __init__(self, browser, nama_toko: str, ditunda: Callable[[], bool] = lambda: False,
                 batas: float = BATAS_MACET, interval: float = INTERVAL,
                 matikan: Callable[[int], None] = matikan_proses):
        self._nama, self._ditunda, self._matikan = nama_toko, ditunda, matikan
        self._batas, self._interval = batas, interval
        self._pid = browser.process_id  # diambil sekarang: saat macet browser mungkin tak bisa ditanya
        self._thread_run = threading.get_ident()
        self._stop = threading.Event()
        self._terakhir = time.monotonic()
        self.macet = False

    def __enter__(self) -> "PenjagaMacet":
        _lokal.penjaga = self
        self.detak()
        threading.Thread(target=self._loop, name="penjaga-macet", daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if getattr(_lokal, "penjaga", None) is self:
            _lokal.penjaga = None

    def detak(self) -> None:
        self._terakhir = time.monotonic()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.periksa()
            except Exception as e:  # penjaga tidak boleh mati diam-diam
                logs.galat("penjaga macet", e)

    def periksa(self) -> None:
        if self._ditunda():
            self.detak()
            return
        if time.monotonic() - self._terakhir < self._batas:
            return
        self.macet = True
        metrik.catat("macet", toko=self._nama, batas=self._batas)
        frame = sys._current_frames().get(self._thread_run)
        posisi = "".join(traceback.format_stack(frame)) if frame else "(tidak diketahui)"
        logs.log.error("toko %s: tidak ada kemajuan %.0f detik, Chrome dimatikan. Posisi macet:\n%s",
                       self._nama, self._batas, posisi)
        print(f"[fu] MACET: tidak ada kemajuan {self._batas:.0f} detik, Chrome bot dimatikan")
        self.detak()  # bila belum lepas juga, coba matikan lagi setelah satu periode penuh
        self._matikan(self._pid)


def detak() -> None:
    """Catat kemajuan pada penjaga thread ini; tanpa penjaga tidak melakukan apa pun. Dipanggil jalur kirim tepat
    sesudah Enter supaya verifikasi selalu punya waktu penuh, walau pengetikannya sendiri sangat lambat."""
    if p := getattr(_lokal, "penjaga", None):
        p.detak()
