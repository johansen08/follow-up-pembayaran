"""Perkiraan status login Shopee dari berkas cookie profil Chrome (tanpa membuka Chrome)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

# Hanya cookie sesi Seller Centre: SPC_SI/SPC_SEC_SI juga dibuat untuk pengunjung anonim.
COOKIE_SESI = ("SPC_SC_SESSION", "SPC_SC_OFFLINE_TOKEN")
_DETIK_1601_KE_1970 = 11644473600
_SQL = ("SELECT expires_utc FROM cookies WHERE host_key LIKE '%shopee.co.id' "
        "AND name IN (" + ",".join("?" * len(COOKIE_SESI)) + ")")
CACHE_DETIK = 3.0
_cache: dict[str, tuple[float, str]] = {}


def _kueri(uri: str) -> list:
    con = sqlite3.connect(uri, uri=True)
    try:
        return con.execute(_SQL, COOKIE_SESI).fetchall()
    finally:
        con.close()


def _baca(berkas: Path) -> list | None:
    """None bila berkas sedang dikunci Chrome (normal saat profil dipakai)."""
    try:
        return _kueri(berkas.resolve().as_uri() + "?mode=ro&immutable=1")
    except Exception:
        pass
    fd, tmp = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    try:
        shutil.copy2(berkas, tmp)
        return _kueri(Path(tmp).as_uri())
    except Exception:
        return None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def status_sesi(profile_dir: Path, sekarang: float | None = None) -> str:
    """'aktif' / 'kadaluarsa' / 'belum_login' / 'tidak_diketahui'."""
    berkas = Path(profile_dir) / "Default" / "Network" / "Cookies"
    if not berkas.exists():
        return "belum_login"
    baris = _baca(berkas)
    if baris is None:
        return "tidak_diketahui"
    if not baris:
        return "belum_login"
    kedaluwarsa = [b[0] for b in baris if b[0] and b[0] > 0]
    if not kedaluwarsa:
        return "tidak_diketahui"
    batas = min(kedaluwarsa) / 1_000_000 - _DETIK_1601_KE_1970
    return "aktif" if batas > (time.time() if sekarang is None else sekarang) else "kadaluarsa"


def sesi_siap(profile_dir: Path) -> bool:
    """Dipanggil berulang oleh UI untuk banyak toko pada profil yang sama, jadi di-cache sebentar.
    'tidak_diketahui' dianggap siap: run sendiri akan berhenti bila ternyata harus login."""
    kunci = str(profile_dir)
    now = time.monotonic()
    ada = _cache.get(kunci)
    if not ada or now - ada[0] > CACHE_DETIK:
        ada = _cache[kunci] = (now, status_sesi(profile_dir))
    return ada[1] in ("aktif", "tidak_diketahui")
