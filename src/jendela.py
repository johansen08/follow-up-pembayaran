"""Posisi jendela Chrome bot: normalnya di luar layar, dimunculkan hanya saat user harus bertindak.

Jendela sengaja TIDAK di-minimize dan TIDAK headless: di luar layar halaman tetap dirender seperti
biasa, dan captcha masih bisa dimunculkan untuk diselesaikan user.

Chrome yang baru dibuka atau baru dimunculkan memegang fokus keyboard walau jendelanya sudah
dipindahkan ke luar layar, jadi fokus dikembalikan ke jendela user sebelumnya.

Dua Chrome bot bisa berjalan bersamaan (satu per marketplace). Jendela yang berada di luar layar
tidak pernah dianggap jendela user, supaya penjaga fokus Chrome yang satu tidak mengembalikan fokus
ke Chrome tersembunyi yang lain.

Semua kegagalan di sini hanya dicatat: urusan posisi jendela tidak boleh menghentikan run.
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections import deque
from typing import Callable

from . import logs

# Jauh di kanan susunan monitor mana pun yang wajar (satuan piksel Chrome).
KIRI_SEMBUNYI, ATAS_SEMBUNYI = 20000, 0
# Ukuran tetap saat tersembunyi supaya tata letak halaman tidak bergantung pada ukuran jendela terakhir.
LEBAR, TINGGI = 1920, 1080

# Tanpa ini Chrome memperlambat/menghentikan halaman di jendela yang dianggap tidak terlihat.
ARGUMEN_TETAP_AKTIF = (
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
)

_user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None  # hanya Windows
if _user32:
    _user32.GetForegroundWindow.restype = ctypes.c_void_p
    _user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    _user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.IsWindow.argtypes = [ctypes.c_void_p]
    _user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    _user32.IsIconic.argtypes = [ctypes.c_void_p]
    _user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    _user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]
    _user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

_VK_ALT, _TOMBOL_LEPAS = 0x12, 0x0002
_SW_MAXIMIZE = 3
_HWND_TOPMOST, _HWND_NOTOPMOST = -1, -2
_SWP_TANPA_UBAH, _SWP_TANPA_AKTIFKAN = 0x0001 | 0x0002, 0x0010  # (NOSIZE | NOMOVE), NOACTIVATE

# Jendela user terakhir yang terlihat, dipakai bersama semua Chrome bot (terbaru di depan).
_riwayat_user: deque = deque(maxlen=5)
_kunci_riwayat = threading.Lock()
_kunci_fokus = threading.Lock()  # dua thread tidak boleh mengetuk Alt/memindah fokus bersamaan

PERCOBAAN_POSISI = 3
JEDA_STATUS = 0.3  # Windows mengubah status jendela tidak seketika; perintah berikutnya bisa tertimpa


def siapkan_opsi(co):
    """Chrome langsung dibuka di luar layar, supaya tidak sempat berkedip di layar user."""
    co.set_argument(f"--window-position={KIRI_SEMBUNYI},{ATAS_SEMBUNYI}")
    co.set_argument(f"--window-size={LEBAR},{TINGGI}")
    return co


def jendela_aktif():
    """Jendela yang sedang dipakai user (pemegang fokus), atau None."""
    return _user32.GetForegroundWindow() if _user32 else None


def _pid(hwnd) -> int:
    pid = ctypes.c_ulong()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def di_luar_layar(hwnd) -> bool:
    """True bila jendela diparkir jauh di kanan, yaitu Chrome bot yang sedang disembunyikan.
    Ambangnya setengah KIRI_SEMBUNYI karena koordinat Windows bisa berbeda skala dari koordinat Chrome."""
    if not _user32:
        return False
    kotak = (ctypes.c_long * 4)()  # kiri, atas, kanan, bawah
    return bool(_user32.GetWindowRect(hwnd, kotak)) and kotak[0] >= KIRI_SEMBUNYI // 2


def catat_user(hwnd) -> None:
    """Ingat `hwnd` sebagai jendela user. Chrome bot yang tersembunyi diabaikan."""
    if not hwnd or di_luar_layar(hwnd):
        return
    with _kunci_riwayat:
        if hwnd in _riwayat_user:
            _riwayat_user.remove(hwnd)
        _riwayat_user.appendleft(hwnd)


def _tujuan_fokus(tujuan, chrome: int):
    """`tujuan` bila masih layak menerima fokus; selain itu jendela user terakhir yang masih layak.
    Jendela yang diingat bisa sudah ditutup, atau ternyata Chrome bot lain yang kini disembunyikan."""
    with _kunci_riwayat:
        kandidat = [tujuan, *_riwayat_user]
    return next((h for h in kandidat
                 if h and _user32.IsWindow(h) and _pid(h) != chrome and not di_luar_layar(h)), None)


def kembalikan_fokus(browser, tujuan) -> None:
    """Kembalikan fokus ke `tujuan` HANYA bila fokus sedang dipegang Chrome bot. Bila user sudah
    pindah ke jendela lain, tidak melakukan apa pun."""
    if not _user32:
        return
    try:
        chrome = browser.process_id
        aktif = jendela_aktif()
        if not aktif or _pid(aktif) != chrome:
            return
        hwnd = _tujuan_fokus(tujuan, chrome)
        if hwnd:
            _beri_fokus(hwnd)
    except Exception as e:
        logs.galat("mengembalikan fokus jendela", e)


def _beri_fokus(hwnd) -> None:
    # Windows menolak SetForegroundWindow dari proses latar; satu ketukan Alt membuka izinnya.
    with _kunci_fokus:
        _user32.keybd_event(_VK_ALT, 0, 0, 0)
        _user32.keybd_event(_VK_ALT, 0, _TOMBOL_LEPAS, 0)
        _user32.SetForegroundWindow(hwnd)


def _jendela_chrome(pid: int) -> list:
    """Jendela tampak berjudul milik proses Chrome bot."""
    hasil = []

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    def kumpulkan(hwnd, _):
        if _pid(hwnd) == pid and _user32.IsWindowVisible(hwnd) and _user32.GetWindowTextLengthW(hwnd):
            hasil.append(hwnd)
        return 1

    _user32.EnumWindows(kumpulkan, None)
    return hasil


def _ke_depan(browser, tetap_di_atas: bool = True) -> None:
    """Pastikan jendela Chrome bot tidak ter-minimize, berada paling depan, dan memegang fokus."""
    if not _user32:
        return
    for hwnd in _jendela_chrome(browser.process_id):
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, _SW_MAXIMIZE)
        _selalu_di_atas(hwnd, True)  # naik ke depan walau permintaan fokus ditolak
        if not tetap_di_atas:
            _selalu_di_atas(hwnd, False)
        _beri_fokus(hwnd)


def _selalu_di_atas(hwnd, ya: bool) -> None:
    _user32.SetWindowPos(hwnd, _HWND_TOPMOST if ya else _HWND_NOTOPMOST, 0, 0, 0, 0,
                         _SWP_TANPA_UBAH | _SWP_TANPA_AKTIFKAN)


def nyasar_di_layar(browser) -> bool:
    """True bila ada jendela Chrome bot yang terlihat (tidak ter-minimize) di layar user."""
    if not _user32:
        return False
    try:
        return any(not _user32.IsIconic(h) and not di_luar_layar(h) for h in _jendela_chrome(browser.process_id))
    except Exception:
        return False


def pastikan_tampil(browser) -> None:
    """Selama captcha belum selesai: jendela yang ter-minimize dipulihkan lagi."""
    if not _user32:
        return
    try:
        if any(_user32.IsIconic(h) for h in _jendela_chrome(browser.process_id)):
            _ke_depan(browser)
    except Exception as e:
        logs.galat("memulihkan jendela Chrome", e)


def _atur(tab, jendela_id: int, **bounds) -> None:
    tab.run_cdp("Browser.setWindowBounds", windowId=jendela_id, bounds=bounds)


def _id_jendela(tab) -> int:
    return tab.run_cdp("Browser.getWindowForTarget")["windowId"]


def _terapkan(tab, langkah: list[dict], cocok: Callable[[dict], bool]) -> None:
    """Jalankan `langkah` perubahan jendela lalu pastikan hasilnya; ulangi bila belum sesuai."""
    wid = _id_jendela(tab)
    for _ in range(PERCOBAAN_POSISI):
        for bounds in langkah:
            _atur(tab, wid, **bounds)
            time.sleep(JEDA_STATUS)
        akhir = tab.run_cdp("Browser.getWindowForTarget")["bounds"]
        if cocok(akhir):
            return
    raise RuntimeError(f"posisi jendela tidak berubah sesuai perintah: {akhir}")


_SW_RESTORE = 9
_SWP_TANPA_UKURAN, _SWP_TANPA_Z = 0x0001, 0x0004


def _sembunyikan_win32(browser) -> bool:
    """Cadangan tanpa CDP: pulihkan (bila maximized/minimized) lalu geser jendela jauh ke kanan layar."""
    if not _user32:
        return False
    try:
        daftar = _jendela_chrome(browser.process_id)
        for hwnd in daftar:
            _selalu_di_atas(hwnd, False)
            _user32.ShowWindow(hwnd, _SW_RESTORE)
            _user32.SetWindowPos(hwnd, None, KIRI_SEMBUNYI, ATAS_SEMBUNYI, LEBAR, TINGGI, _SWP_TANPA_Z)
        return bool(daftar) and all(di_luar_layar(h) for h in daftar)
    except Exception as e:
        logs.galat("menyembunyikan jendela Chrome lewat Windows", e)
        return False


def sembunyikan(browser, tab=None) -> bool:
    """Pindahkan jendela ke luar layar. False bila gagal."""
    try:
        _terapkan(tab or browser.latest_tab,
                  [{"windowState": "normal"},  # posisi tidak bisa diubah saat maximized/minimized
                   {"left": KIRI_SEMBUNYI, "top": ATAS_SEMBUNYI, "width": LEBAR, "height": TINGGI}],
                  lambda b: b["windowState"] == "normal" and b["left"] >= KIRI_SEMBUNYI // 2)
        if _user32:
            for hwnd in _jendela_chrome(browser.process_id):
                _selalu_di_atas(hwnd, False)
        return True
    except Exception as e:
        logs.galat("menyembunyikan jendela Chrome", e)
        return _sembunyikan_win32(browser)  # CDP gagal (tab ditutup/timeout): pindahkan lewat Windows langsung


def tampilkan(browser, tab=None, tetap_di_atas: bool = True) -> bool:
    """Munculkan jendela di layar utama, paling depan, dengan `tab` sebagai tab aktif. False bila gagal.
    `tetap_di_atas`: tetap menutupi jendela lain sampai `sembunyikan` dipanggil (dipakai saat captcha)."""
    try:
        tab = tab or browser.latest_tab
        try:
            tab.set.activate()
        except Exception:  # tab keburu ditutup/berpindah: jendelanya tetap harus muncul
            pass
        _terapkan(tab,
                  [{"windowState": "normal"},
                   {"left": 40, "top": 40},         # masuk ke layar utama dulu ...
                   {"windowState": "maximized"}],   # ... baru dibesarkan di layar itu
                  lambda b: b["windowState"] == "maximized" and b["left"] < KIRI_SEMBUNYI // 2)
        _ke_depan(browser, tetap_di_atas)
        return True
    except Exception as e:
        logs.galat("memunculkan jendela Chrome", e)
        return False


class PenjagaFokus:
    """Selama run, membuka/mengaktifkan tab sesekali membuat Chrome (yang tak terlihat) merebut fokus.
    Thread ini mengingat jendela terakhir milik user dan mengembalikan fokus ke sana.
    `boleh()` False (captcha tampil) = fokus dibiarkan di Chrome."""

    def __init__(self, browser, boleh: Callable[[], bool], jendela_user=None,
                 interval: float = 0.2, jeda_gagal: float = 2.0):
        self._browser, self._boleh, self._user = browser, boleh, jendela_user
        self._interval, self._jeda_gagal = interval, jeda_gagal
        self._coba_lagi = 0.0
        self._stop = threading.Event()

    def __enter__(self) -> "PenjagaFokus":
        if _user32:
            threading.Thread(target=self._loop, name="penjaga-fokus", daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.periksa()
            except Exception as e:  # penjaga tidak boleh mematikan run
                logs.galat("penjaga fokus", e)
                return

    def periksa(self) -> None:
        aktif = jendela_aktif()
        if not aktif:
            return
        if _pid(aktif) != self._browser.process_id:
            if not di_luar_layar(aktif):  # Chrome bot lain yang tersembunyi bukan jendela user
                self._user = aktif
                catat_user(aktif)
        elif self._boleh() and time.monotonic() >= self._coba_lagi:
            kembalikan_fokus(self._browser, self._user)
            aktif = jendela_aktif()
            gagal = bool(aktif) and _pid(aktif) == self._browser.process_id
            # bila gagal, jangan mengetuk Alt terus-menerus
            self._coba_lagi = time.monotonic() + self._jeda_gagal if gagal else 0.0
