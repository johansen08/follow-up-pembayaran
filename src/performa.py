"""Pengaturan kinerja (kecepatan) yang bisa diubah TANPA mengubah kode: data/performa.json.

    {"jeda_min": 8, "jeda_max": 20, "paralel": {"tiktok": 1, "shopee": 1}, "satu_tab_shopee": false, "tab_siap_shopee": false, "tab_siap_tiktok": false}

Semua nilai bawaan sama persis dengan perilaku sebelum berkas ini ada (jeda 8-20 dtk, satu toko sekali
jalan per marketplace), jadi tanpa berkas ini program tidak berubah. Nilai yang tidak valid diabaikan
(dipakai nilai bawaan) dan dicatat di log, bukan membuat program gagal jalan.

Urutan prioritas: argumen CLI (override_cli) > variabel lingkungan > data/performa.json > bawaan.
  FU_JEDA_MIN, FU_JEDA_MAX, FU_PARALEL_TIKTOK, FU_PARALEL_SHOPEE, FU_SATU_TAB_SHOPEE, FU_TAB_SIAP_SHOPEE, FU_TAB_SIAP_TIKTOK, FU_BATAS_PESANAN

`satu_tab_shopee` = pakai ulang satu tab daftar pesanan Shopee antar pesanan (bawaan mati).
`batas_pesanan` = detik maksimum satu pesanan SEBELUM mengetik (bawaan 120; 0 = mati). Lewat dari itu tab pesanan
ditutup, pesanan jadi belum_ketik (dicoba lagi run berikutnya) dan toko lanjut tanpa menyalakan ulang Chrome.
`tab_siap_tiktok` = sama untuk TikTok: chat pesanan berikutnya dibuka dan riwayatnya ditunggu di dalam jeda;
identitas, riwayat, dan 'pesan sudah ada' dibaca ulang saat tab dipakai (bawaan mati).
`tab_siap_shopee` = tab pesanan berikutnya dimuat lebih dulu di dalam jeda lalu dipakai SEKALI (bawaan mati).
Jeda total antar pesanan tidak dikurangi; waktu muat halaman hanya ikut dihitung di dalamnya. Memakai pengaman RAM yang sama.
`satu_tab_ram_min_mb` = pengaman: bila RAM bebas di bawah angka ini (bawaan 1700 MB), satu tab tidak dipakai
dan tab simpanan ditutup. 0 = pengaman mati. FU_SATU_TAB_RAM_MIN_MB.

`paralel` = jumlah TOKO yang diproses bersamaan di satu marketplace (satu Chrome per toko). Kecepatan per
toko tidak berubah (jeda antar pesanan di satu toko sama), jadi laju kirim per akun tetap.
"""

from __future__ import annotations

import ctypes
import os

from . import logs
from .config import JEDA_MAX, JEDA_MIN, ROOT
from .util import baca_json

FILE = ROOT / "data" / "performa.json"

# Batas atas. TikTok 4 = yang tertinggi yang pernah diuji (benchmark baca-saja: hasil guna sudah mendatar di 3
# dan tab pertama melambat di 4; lihat docs/optimalisasi.md). Shopee dibatasi jumlah akun (satu profil Chrome per
# akun tidak boleh dibuka dua kali), ditegakkan oleh penjadwal.
MAKS_PARALEL = {"tiktok": 4, "shopee": 4}
JEDA_TERENDAH = 1.0  # jeda di bawah ini tidak diizinkan: tanpa jeda pesan beruntun mudah dianggap bot

_override_cli: dict = {}
_sudah_catat: set[str] = set()


def atur_override(jeda: tuple[float, float] | None = None, paralel: int | None = None,
                  satu_tab: bool | None = None, tab_siap: bool | None = None) -> None:
    """Dipanggil CLI untuk percobaan sekali jalan. Tidak menyentuh berkas."""
    _override_cli.clear()
    if jeda is not None:
        _override_cli["jeda"] = jeda
    if paralel is not None:
        _override_cli["paralel"] = paralel
    if satu_tab is not None:
        _override_cli["satu_tab"] = satu_tab
    if tab_siap is not None:
        _override_cli["tab_siap"] = tab_siap


def _peringatkan_sekali(kunci: str, pesan: str, *arg) -> None:
    if kunci not in _sudah_catat:
        _sudah_catat.add(kunci)
        logs.log.warning(pesan, *arg)


def _angka(nilai, kunci: str):
    try:
        v = float(nilai)
    except (TypeError, ValueError):
        _peringatkan_sekali(kunci, "performa: nilai %s=%r bukan angka, diabaikan", kunci, nilai)
        return None
    if v != v or v < 0:
        _peringatkan_sekali(kunci, "performa: nilai %s=%r tidak valid, diabaikan", kunci, nilai)
        return None
    return v


def _berkas() -> dict:
    d = baca_json(FILE, {})
    return d if isinstance(d, dict) else {}


def _env(nama: str):
    return os.environ.get(nama)


def _nilai(kunci: str, env: str, berkas: dict):
    """Angka dari lingkungan atau berkas (None bila tidak diatur / tidak valid)."""
    mentah = _env(env)
    if mentah is None:
        mentah = berkas.get(kunci)
    return None if mentah is None else _angka(mentah, kunci)


def jeda(bawaan: tuple[float, float] | None = None) -> tuple[float, float]:
    """(min, max) jeda acak antar pesanan dalam detik. `bawaan` dipakai bila tidak ada yang mengatur."""
    lo, hi = bawaan or (JEDA_MIN, JEDA_MAX)
    diatur = False
    if "jeda" in _override_cli:
        (lo, hi), diatur = _override_cli["jeda"], True
    else:
        d = _berkas()
        v_lo, v_hi = _nilai("jeda_min", "FU_JEDA_MIN", d), _nilai("jeda_max", "FU_JEDA_MAX", d)
        if v_lo is not None:
            lo, diatur = v_lo, True
        if v_hi is not None:
            hi, diatur = v_hi, True
    if lo > hi:
        _peringatkan_sekali("jeda-urutan", "performa: jeda_min %s > jeda_max %s, ditukar", lo, hi)
        lo, hi = hi, lo
    if diatur and lo < JEDA_TERENDAH:  # batas aman hanya untuk nilai yang diatur, bukan bawaan program
        _peringatkan_sekali("jeda-rendah", "performa: jeda_min %s di bawah batas aman, dinaikkan ke %s",
                            lo, JEDA_TERENDAH)
        lo, hi = JEDA_TERENDAH, max(hi, JEDA_TERENDAH)
    return lo, hi


def paralel(marketplace: str) -> int:
    """Jumlah toko yang boleh jalan bersamaan di `marketplace` (>= 1)."""
    n = 1
    if "paralel" in _override_cli:
        n = _override_cli["paralel"]
    else:
        env = _env(f"FU_PARALEL_{marketplace.upper()}")
        d = _berkas().get("paralel")
        mentah = env if env is not None else (d.get(marketplace) if isinstance(d, dict) else None)
        if mentah is not None:
            v = _angka(mentah, f"paralel.{marketplace}")
            if v is not None and int(v) >= 1:
                n = int(v)
            elif v is not None:  # (angka tidak valid sudah dilog oleh _angka)
                _peringatkan_sekali(f"paralel-{marketplace}", "performa: paralel.%s=%r tidak valid, dipakai 1", marketplace, mentah)
    batas = MAKS_PARALEL.get(marketplace, 1)
    if n > batas:
        _peringatkan_sekali(f"paralel-maks-{marketplace}", "performa: paralel %s=%s melebihi batas %s, dipakai %s",
                            marketplace, n, batas, batas)
        n = batas
    return n


def _opsi_hidup(kunci_cli: str, env: str, kunci_berkas: str) -> bool:
    """Hanya true/false (atau 1/0) yang diterima; selain itu tetap mati."""
    if kunci_cli in _override_cli:
        return bool(_override_cli[kunci_cli])
    mentah = _env(env)
    if mentah is None:
        mentah = _berkas().get(kunci_berkas)
    if mentah is None:
        return False
    teks = str(mentah).strip().lower()
    if teks in ("true", "1"):
        return True
    if teks not in ("false", "0"):
        _peringatkan_sekali(kunci_cli, "performa: %s=%r tidak valid, dianggap false", kunci_berkas, mentah)
    return False


def satu_tab_shopee() -> bool:
    return _opsi_hidup("satu_tab", "FU_SATU_TAB_SHOPEE", "satu_tab_shopee")


def tab_siap_tiktok() -> bool:
    return _opsi_hidup("tab_siap", "FU_TAB_SIAP_TIKTOK", "tab_siap_tiktok")


def tab_siap_shopee() -> bool:
    return _opsi_hidup("tab_siap", "FU_TAB_SIAP_SHOPEE", "tab_siap_shopee")


RAM_MIN_BAWAAN_MB = 1700  # pengukuran 9 Des: semua pesanan lambat terjadi di bawah 1,6 GB, yang lancar di atas 1,75 GB


class _StatusMemori(ctypes.Structure):
    _fields_ = [("panjang", ctypes.c_ulong), ("beban", ctypes.c_ulong), ("total_fisik", ctypes.c_ulonglong),
                ("bebas_fisik", ctypes.c_ulonglong), ("total_swap", ctypes.c_ulonglong),
                ("bebas_swap", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong),
                ("bebas_virtual", ctypes.c_ulonglong), ("bebas_virtual_ekstra", ctypes.c_ulonglong)]


def ram_tersedia_mb() -> int | None:
    """RAM fisik yang tersedia (MB); None bila tidak terbaca."""
    try:
        s = _StatusMemori()
        s.panjang = ctypes.sizeof(s)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            return None
        return int(s.bebas_fisik // (1024 * 1024))
    except Exception:
        return None


BATAS_PESANAN_BAWAAN = 120.0  # sebelum mengetik: 98% pesanan sukses lebih cepat (data 2-11 Des), lihat docs/rancangan_optimasi.md


def batas_pesanan() -> float:
    v = _nilai("batas_pesanan", "FU_BATAS_PESANAN", _berkas())
    return BATAS_PESANAN_BAWAAN if v is None else v


def satu_tab_ram_min_mb() -> float:
    v = _nilai("satu_tab_ram_min_mb", "FU_SATU_TAB_RAM_MIN_MB", _berkas())
    return RAM_MIN_BAWAAN_MB if v is None else v


def ringkasan() -> dict:
    """Konfigurasi yang berlaku saat ini; disimpan di tiap catatan metrik agar hasil bisa dikelompokkan."""
    lo, hi = jeda()
    return {"jeda_min": lo, "jeda_max": hi, "paralel_tiktok": paralel("tiktok"), "paralel_shopee": paralel("shopee"),
            "satu_tab_shopee": satu_tab_shopee(), "tab_siap_shopee": tab_siap_shopee(),
            "tab_siap_tiktok": tab_siap_tiktok(),
            "batas_pesanan": batas_pesanan()}
