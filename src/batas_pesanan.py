"""Batas waktu per pesanan SEBELUM mengetik.

Sebagian panggilan ke Chrome menunggu tanpa batas (halaman macet, pendengar jaringan yang tak kunjung
menjawab). Penjaga macet (`macet.py`) baru bertindak setelah 300 dtk dan mematikan seluruh Chrome. Di sini,
bila satu pesanan belum sampai ke titik tanpa jalan kembali (log 'mencoba' + mengetik) dalam `batas` detik,
TAB pesanan itu ditutup: panggilan yang menggantung gagal, pesanan jadi BELUM_KETIK (dicoba lagi run
berikutnya) dan toko lanjut tanpa menyalakan ulang Chrome.

Aturan keselamatan: penjaga TIDAK PERNAH bertindak sesudah `titik_tanpa_balik()`. Pesan yang sudah
diketik/dikirim tetap melewati verifikasi biasa (tidak_pasti bila ragu). Waktu menunggu captcha tidak dihitung.
Penjaga macet 300 dtk tetap sebagai jaring pengaman terakhir (mis. saat membuat tab sendiri yang menggantung).
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import logs, metrik
from .browser import kunci_tab

INTERVAL = 2.0
_lokal = threading.local()


class BatasPesanan:
    """Context manager per sesi toko. Harus dimasuki (`__enter__`) di thread yang menjalankan pesanan."""

    def __init__(self, browser, nama_toko: str, batas: float, ditunda: Callable[[], bool] = lambda: False,
                 interval: float = INTERVAL, jam: Callable[[], float] = time.monotonic):
        self._browser, self._nama, self._batas, self._ditunda = browser, nama_toko, batas, ditunda
        self._interval, self._jam = interval, jam
        self._kunci = threading.Lock()
        self._henti = threading.Event()
        self._aktif = self._lewat_titik = self.kena = False
        self._t0 = self._terakhir = 0.0
        self._tab = None

    # -- siklus hidup
    def __enter__(self) -> "BatasPesanan":
        _lokal.penjaga = self
        threading.Thread(target=self._loop, name="batas-pesanan", daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._henti.set()
        if getattr(_lokal, "penjaga", None) is self:
            _lokal.penjaga = None

    # -- dipanggil thread kerja
    def mulai(self) -> None:
        with self._kunci:
            self._aktif, self._lewat_titik, self.kena, self._tab = True, False, False, None
            self._t0 = self._terakhir = self._jam()

    def selesai(self) -> None:
        with self._kunci:
            self._aktif, self._tab = False, None

    def pakai(self, tab) -> None:
        with self._kunci:
            self._tab = tab

    def titik_tanpa_balik(self) -> bool:
        """False bila penjaga sudah memutuskan menutup tab pesanan ini: JANGAN mengetik. Selain itu penjaga
        tidak akan bertindak lagi untuk pesanan ini."""
        with self._kunci:
            if self.kena:
                return False
            self._lewat_titik = True
            return True

    def lewat(self) -> bool:
        if self.kena:
            metrik.tandai(batas_pesanan=self._batas)
        return self.kena

    # -- thread penjaga
    def _loop(self) -> None:
        while not self._henti.wait(self._interval):
            try:
                self.periksa()
            except Exception as e:  # penjaga tidak boleh mati diam-diam
                logs.galat("batas pesanan", e)

    def periksa(self) -> None:
        with self._kunci:
            sekarang = self._jam()
            dt, self._terakhir = sekarang - self._terakhir, sekarang
            if not self._aktif or self._lewat_titik or self.kena:
                return
            if self._ditunda():  # menunggu user menyelesaikan captcha
                self._t0 += dt
                return
            if sekarang - self._t0 < self._batas:
                return
            self.kena, tab = True, self._tab
        metrik.catat("batas_pesanan", toko=self._nama, batas=self._batas, ada_tab=tab is not None)
        logs.log.warning("toko %s: pesanan melewati %.0f dtk sebelum mengetik, tab ditutup", self._nama, self._batas)
        print(f"[fu] pesanan melewati {self._batas:.0f} detik sebelum mengetik, tab ditutup (dicoba lagi nanti)")
        if tab is not None:
            self._tutup(tab)

    def _tutup(self, tab) -> None:
        kunci = kunci_tab(self._browser)
        punya = kunci.acquire(timeout=5)  # bila ditahan panggilan yang macet, tetap coba tutup
        try:
            tab.close()
        except Exception:
            pass
        finally:
            if punya:
                kunci.release()


# ---- antarmuka modul: tanpa penjaga di thread ini semuanya tidak melakukan apa pun
def _penjaga() -> BatasPesanan | None:
    return getattr(_lokal, "penjaga", None)


def mulai() -> None:
    if p := _penjaga():
        p.mulai()


def selesai() -> None:
    if p := _penjaga():
        p.selesai()


def pakai(tab) -> None:
    if p := _penjaga():
        p.pakai(tab)


def titik_tanpa_balik() -> bool:
    p = _penjaga()
    return p.titik_tanpa_balik() if p else True


def lewat() -> bool:
    p = _penjaga()
    return p.lewat() if p else False
