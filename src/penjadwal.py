"""Penjadwal antrean toko: jalankan sampai `n` toko bersamaan dalam satu marketplace.

Aturan yang ditegakkan di sini (bukan diserahkan ke pemanggil):
  * Toko dalam satu KELOMPOK tidak pernah jalan bersamaan. Kelompok TikTok = tiap toko sendiri; kelompok
    Shopee = akun (satu profil Chrome & satu port per akun, jadi dua sub toko satu akun harus bergantian).
  * Tiap thread kerja memegang SLOT tetap (0, 1, 2, ...). Slot menentukan port debug Chrome TikTok
    (browser.pakai_slot), sehingga dua Chrome tidak pernah berebut port. Slot 0 = port bawaan lama.
  * Urutan antrean dihormati: toko diambil dari depan antrean yang kelompoknya sedang bebas.
  * Dengan n = 1 perilakunya identik dengan loop berurutan lama (satu thread, urutan sama).

`kerja(toko)` dijalankan di thread penjadwal. Exception dari `kerja` TIDAK boleh keluar (pemanggil yang
menangkapnya per toko); bila tetap keluar, dicatat dan antrean dilanjutkan, supaya satu toko tidak
mematikan toko lain.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Hashable, Sequence, TypeVar

from . import browser, logs

T = TypeVar("T")

# Pekerja ke-k (k >= 1) baru mulai k x JEDA_MULAI detik setelah pekerja pertama. Dari benchmark: saat 4 Chrome
# dibuka serentak, tab pertama tiap toko lambat 21-30 dtk (rata-rata 2-3 dtk bila tidak serentak).
JEDA_MULAI = 4.0


def kelompok_bawaan(toko) -> Hashable:
    """Shopee: akun. TikTok (dan lainnya): toko itu sendiri."""
    akun = getattr(toko, "akun", "")
    return ("akun", akun) if akun else ("toko", getattr(toko, "slug", id(toko)))


def jalankan(daftar: Sequence[T], kerja: Callable[[T], None], n: int = 1,
             kelompok: Callable[[T], Hashable] = kelompok_bawaan, nama_thread: str = "jalur",
             awal_thread: Callable[[int], None] | None = None) -> None:
    """Blok sampai semua toko selesai. `awal_thread(slot)` dipanggil di tiap thread kerja sebelum mulai
    (dipakai untuk memasang konteks log/metrik per thread)."""
    antrean = list(daftar)
    if not antrean:
        return
    jumlah_kelompok = len({kelompok(t) for t in antrean})
    pekerja = max(1, min(int(n), jumlah_kelompok, len(antrean)))
    cond = threading.Condition()
    sibuk: set[Hashable] = set()

    def ambil() -> tuple[T, Hashable] | None:
        with cond:
            while True:
                if not antrean:
                    return None
                for i, t in enumerate(antrean):
                    k = kelompok(t)
                    if k not in sibuk:
                        sibuk.add(k)
                        return antrean.pop(i), k
                cond.wait()  # semua sisa antrean menunggu kelompoknya selesai

    def lepas(k: Hashable) -> None:
        with cond:
            sibuk.discard(k)
            cond.notify_all()

    def loop(slot: int) -> None:
        browser.pakai_slot(slot)
        if awal_thread:
            awal_thread(slot)
        if slot and JEDA_MULAI > 0:
            time.sleep(slot * JEDA_MULAI)
        while True:
            item = ambil()
            if item is None:
                return
            toko, k = item
            try:
                kerja(toko)
            except BaseException as e:  # jaring terakhir; pemanggil normalnya sudah menangani
                logs.galat(f"penjadwal: kerja {toko!r} gagal tak tertangani", e)
            finally:
                lepas(k)

    if pekerja == 1:  # jalur lama: tanpa thread tambahan, di thread pemanggil
        loop(0)
        return
    threads = [threading.Thread(target=loop, args=(slot,), name=f"{nama_thread}-{slot}", daemon=True)
               for slot in range(pekerja)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
