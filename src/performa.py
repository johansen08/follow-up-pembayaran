"""Pengaturan kinerja (kecepatan) yang bisa diubah TANPA mengubah kode: data/performa.json.

    {"jeda_min": 8, "jeda_max": 20, "paralel": {"tiktok": 1, "shopee": 1}}

Semua nilai bawaan sama persis dengan perilaku sebelum berkas ini ada (jeda 8-20 dtk, satu toko sekali
jalan per marketplace), jadi tanpa berkas ini program tidak berubah. Nilai yang tidak valid diabaikan
(dipakai nilai bawaan) dan dicatat di log, bukan membuat program gagal jalan.

Urutan prioritas: argumen CLI (override_cli) > variabel lingkungan > data/performa.json > bawaan.
  FU_JEDA_MIN, FU_JEDA_MAX, FU_PARALEL_TIKTOK, FU_PARALEL_SHOPEE

`paralel` = jumlah TOKO yang diproses bersamaan di satu marketplace (satu Chrome per toko). Kecepatan per
toko tidak berubah (jeda antar pesanan di satu toko sama), jadi laju kirim per akun tetap.
"""

from __future__ import annotations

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


def atur_override(jeda: tuple[float, float] | None = None, paralel: int | None = None) -> None:
    """Dipanggil CLI untuk percobaan sekali jalan. Tidak menyentuh berkas."""
    _override_cli.clear()
    if jeda is not None:
        _override_cli["jeda"] = jeda
    if paralel is not None:
        _override_cli["paralel"] = paralel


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


def ringkasan() -> dict:
    """Konfigurasi yang berlaku saat ini; disimpan di tiap catatan metrik agar hasil bisa dikelompokkan."""
    lo, hi = jeda()
    return {"jeda_min": lo, "jeda_max": hi, "paralel_tiktok": paralel("tiktok"), "paralel_shopee": paralel("shopee")}
