"""Pemantau captcha latar belakang.

Captcha TikTok Seller tidak bisa dilewati bot: user harus menggesernya sendiri di jendela Chrome.
Pemantau memeriksa semua tab tiap beberapa detik, memberi tahu (pop-up + suara + hook), memunculkan
jendela Chrome yang biasanya ada di luar layar, lalu menyembunyikannya lagi setelah captcha hilang.
Halaman hanya dibaca, tidak pernah diklik. `tunggu_selesai` dipakai run untuk menahan diri selama
captcha masih tampil.

Penanda dialog sama dengan proyek update-promo-tiktok (diverifikasi dari dialog asli); jangan
dilebarkan jadi contains(@class,"captcha") karena terlalu longgar.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import captcha_log, jendela, logs, metrik, notif
from .browser import kunci_tab

CAPTCHA_SELECTOR = (
    'xpath://div[@id="captcha_container" '
    'or contains(@class,"captcha_verify_container") '
    'or contains(@class,"secsdk-captcha")]'
)
INTERVAL = 5.0  # detik antar pemeriksaan
INTERVAL_CAPTCHA = 1.0  # detik antar pemeriksaan selama captcha tampil
# Captcha baru dianggap hilang setelah tak terlihat sekian kali beruntun: kesalahan sesaat (halaman
# berpindah, CDP bentrok) juga terbaca "tidak terlihat" dan tidak boleh menyembunyikan jendela.
HILANG_BERUNTUN = 2
MAKS_TUNGGU = 10 * 60  # detik run menunggu user menyelesaikan captcha
BATAS_KELUAR = 30.0    # detik menunggu pemeriksaan terakhir selesai sebelum Chrome ditutup
PESAN_MENYERAH = f"Captcha belum diselesaikan dalam {MAKS_TUNGGU // 60} menit, jalankan ulang"

# timeout=0: pertanyaannya "terlihat SEKARANG?". Tanpa ini DrissionPage menunggu 10 dtk per locator
# saat tidak ada yang cocok (kasus normal) dan perintah CDP thread kerja ikut mengantre.
_PROBE = 0


def _nyata_terlihat(e) -> bool:
    """Tampil DAN berukuran nyata: wadah captcha kosong (tinggi 0) sisa captcha yang sudah selesai
    tetap "displayed" menurut DrissionPage, dan tidak boleh menahan jendela di layar user."""
    if not e.states.is_displayed:
        return False
    lebar, tinggi = e.rect.size
    return lebar > 1 and tinggi > 1


def _terlihat_di_tab(tab) -> bool:
    try:
        for e in tab.eles(CAPTCHA_SELECTOR, timeout=_PROBE):
            if _nyata_terlihat(e):
                return True
        for iframe in tab.eles("xpath://iframe", timeout=_PROBE):
            try:
                if any(_nyata_terlihat(e) for e in iframe.eles(CAPTCHA_SELECTOR, timeout=_PROBE)):
                    return True
            except Exception:
                pass
    except Exception:
        pass
    return False


def tab_bercaptcha(browser):
    """Tab yang sedang menampilkan captcha, atau None. Kesalahan (browser ditutup, CDP bentrok) = None."""
    try:
        with kunci_tab(browser):
            tabs = browser.get_tabs()
        return next((t for t in tabs if _terlihat_di_tab(t)), None)
    except Exception:
        return None


class Pemantau:
    """Context manager: `with Pemantau(browser, "Nama Toko", hook): ...`"""

    def __init__(self, browser, nama_toko: str, hook: Callable[[dict], None] | None = None,
                 cek: Callable[[object], object] = tab_bercaptcha, interval: float = INTERVAL,
                 beri_tahu: Callable[[str, str], None] = notif.peringatan,
                 layar=jendela, maks_tunggu: float = MAKS_TUNGGU, marketplace: str = "",
                 batas_keluar: float = BATAS_KELUAR):
        self._browser, self._nama, self._hook = browser, nama_toko, hook
        # nama toko bisa sama di dua marketplace yang berjalan bersamaan; catatan captcha tetap per nama toko
        self._sebutan = f"{nama_toko} ({marketplace})" if marketplace else nama_toko
        self._cek, self._interval, self._beri_tahu = cek, interval, beri_tahu
        self._layar, self._maks_tunggu = layar, maks_tunggu
        self._batas_keluar = batas_keluar
        self._stop = threading.Event()
        self._kunci = threading.RLock()  # diperiksa dari thread pemantau dan dari thread run
        self._thread: threading.Thread | None = None
        self._sejak = 0.0
        self._tak_terlihat = 0
        self._fokus_user = None
        self.tampil = False      # captcha sedang tampil (jendela ada di layar user)
        self.menyerah = False    # sudah ditunggu sampai batas waktu dan captcha masih tampil
        self.jumlah_muncul = 0

    def __enter__(self) -> "Pemantau":
        self._thread = threading.Thread(target=self._loop, name="pemantau-captcha", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        """Menunggu pemeriksaan yang masih berjalan. get_tabs() bertanya ke alamat debug Chrome; bila baru
        dijawab setelah Chrome toko berikutnya hidup di port yang sama, DrissionPage mengikat tab Chrome
        baru itu ke objek browser lama, dan toko berikutnya gagal ("Handshake status 404")."""
        self._stop.set()
        if not self._thread:
            return
        self._thread.join(self._batas_keluar)
        if self._thread.is_alive():
            logs.log.warning("pemantau captcha toko %s belum selesai setelah %.0f detik", self._nama,
                             self._batas_keluar)

    def _loop(self) -> None:
        # selama captcha tampil, periksa rapat: jendela harus cepat hilang begitu captcha selesai
        while not self._stop.wait(min(self._interval, INTERVAL_CAPTCHA) if self.tampil else self._interval):
            self.periksa()

    def periksa(self) -> None:
        """Satu kali pemeriksaan. Tidak pernah melempar: pemantau tidak boleh mematikan run."""
        with self._kunci:
            try:
                tab = self._cek(self._browser)
                if tab:
                    self._tak_terlihat = 0
                    if not self.tampil:  # satu kali pemberitahuan per kemunculan, bukan tiap 5 detik
                        self._muncul(tab)
                    else:
                        self._layar.pastikan_tampil(self._browser)
                elif self.tampil:
                    self._tak_terlihat += 1
                    if self._tak_terlihat >= HILANG_BERUNTUN:
                        self._hilang()
                else:
                    self._sembunyikan_bila_nyasar()
            except Exception as e:
                logs.galat("pemantau captcha", e)

    def _muncul(self, tab) -> None:
        self.tampil = True
        self._tak_terlihat = 0
        self.jumlah_muncul += 1
        self._sejak = captcha_log.catat_muncul(self._nama)
        metrik.catat("captcha", toko=self._nama, marketplace=self._sebutan, kejadian="muncul", ke=self.jumlah_muncul)
        self._fokus_user = self._layar.jendela_aktif()
        self._layar.tampilkan(self._browser, tab)
        print(f"\n[!] CAPTCHA terdeteksi di toko {self._sebutan}. Selesaikan di jendela Chrome.")
        if self._hook:
            self._hook({"t": "captcha", "ada": True})
        self._beri_tahu(
            "Captcha terdeteksi",
            f"Toko {self._sebutan}: proses ditahan. Selesaikan captcha di jendela Chrome yang muncul; "
            "setelah beres jendela disembunyikan lagi dan proses dilanjutkan.")

    def _sembunyikan_bila_nyasar(self) -> None:
        """Tanpa captcha, jendela Chrome tidak boleh terlihat di layar user: sembunyikan bila ternyata nyasar."""
        nyasar = getattr(self._layar, "nyasar_di_layar", None)
        if nyasar and nyasar(self._browser):
            fokus = self._layar.jendela_aktif()
            if self._layar.sembunyikan(self._browser):
                self._layar.kembalikan_fokus(self._browser, fokus)

    def _hilang(self) -> None:
        captcha_log.catat_hilang(self._nama, self._sejak)
        metrik.catat("captcha", toko=self._nama, marketplace=self._sebutan, kejadian="hilang",
                     durasi=round(time.time() - self._sejak, 1) if self._sejak else None)
        for _ in range(3):  # gagal sesaat (tab berganti, CDP timeout) jangan membiarkan jendela di layar user
            if self._layar.sembunyikan(self._browser):
                break
            time.sleep(0.5)
        self._layar.kembalikan_fokus(self._browser, self._fokus_user)
        # baru di sini run boleh lanjut: bila lebih awal, tab bisa ditutup saat jendela sedang dipindahkan
        self.tampil = self.menyerah = False
        if self._hook:
            self._hook({"t": "captcha", "ada": False})

    def tunggu_selesai(self, stop: threading.Event | None = None) -> bool:
        """Tahan pemanggil selama captcha tampil. True hanya bila tadi ada captcha dan kini sudah hilang;
        False bila memang tidak ada, user menekan Hentikan, atau batas waktu habis (`menyerah`)."""
        if not self.tampil:
            self.periksa()  # jangan menunggu giliran thread pemantau: captcha bisa baru saja muncul
        if not self.tampil or self.menyerah or (stop and stop.is_set()):
            return False
        print("[fu] menunggu captcha diselesaikan ...")
        batas = time.monotonic() + self._maks_tunggu
        jeda = min(1.0, self._interval)
        while self.tampil:
            if self._stop.is_set() or (stop and stop.is_set()):
                return False
            if time.monotonic() >= batas:
                self.menyerah = True
                print(f"[fu] {PESAN_MENYERAH}")
                return False
            (stop or self._stop).wait(jeda)
        print("[fu] captcha selesai, proses dilanjutkan")
        return True
