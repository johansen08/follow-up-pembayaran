"""Toko Shopee = satu sub toko di dalam satu akun (satu profil Chrome).

Daftar akun & toko dibaca dari config.json project balas-ulasan-otomatis (tidak pernah ditulis).
Data milik aplikasi ini (log kirim, template, shop_id) ada di data/shopee/stores/<username>/.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .. import logs
from ..stores import Toko
from ..util import baca_json
from . import config, status

PREFIKS = "shopee~"  # '~' tidak mungkin ada di slug TikTok, jadi tidak bisa bentrok
_POLA_USERNAME = re.compile(r"^(?!.*\.\.)[a-z0-9_][a-z0-9_.]{0,49}(?<!\.)$")


@dataclass(frozen=True)
class TokoShopee(Toko):
    username: str = ""
    akun: str = ""
    profil: str = ""
    port: int = 0
    label_login: str = ""

    platform = "shopee"

    @property
    def slug(self) -> str:
        return PREFIKS + self.username

    @property
    def dir(self) -> Path:
        return config.DIR_TOKO / self.username

    @property
    def profile_dir(self) -> Path:
        return Path(self.profil)

    @property
    def alasan_belum_siap(self) -> str:
        return f"Belum login Shopee (akun {self.akun}). Klik Login pada kartu toko."

    def siap(self) -> bool:
        return status.sesi_siap(self.profile_dir)


def sumber() -> Path:
    nilai = baca_json(config.FILE_PENGATURAN, {})
    teks = nilai.get("sumber") if isinstance(nilai, dict) else None
    return Path(teks if isinstance(teks, str) and teks else config.SUMBER_BAWAAN)


def _urai(cfg: dict, dasar: Path) -> list[TokoShopee]:
    hasil: list[TokoShopee] = []
    ada: set[str] = set()
    for akun, a in cfg["accounts"].items():
        port = int(a["chrome_port"])
        profil = str(dasar / a["profile_dir"])
        for username, info in a.get("stores", {}).items():
            username = str(username).strip().lower()
            if not _POLA_USERNAME.match(username) or username in ada:
                logs.log.warning("toko Shopee dilewati (username tidak valid/ganda): %r", username)
                continue
            ada.add(username)
            hasil.append(TokoShopee(nama=str(info.get("name") or username).strip(), username=username, akun=str(akun),
                                    profil=profil, port=port, label_login=str(a.get("login_label", ""))))
    return hasil


_galat_terakhir = ""


def baca_daftar() -> tuple[list[TokoShopee], str]:
    """(daftar toko, pesan galat). Tidak pernah melempar: masalah konfigurasi Shopee tidak boleh
    mengganggu fitur TikTok."""
    global _galat_terakhir
    berkas = Path("config.json")
    try:
        dasar = sumber()
        berkas = dasar / "config.json"
        cfg = json.loads(berkas.read_text(encoding="utf-8"))
        return _urai(cfg, dasar), ""
    except FileNotFoundError:
        return [], f"{berkas} tidak ditemukan"
    except Exception as e:
        pesan = f"{berkas} tidak bisa dibaca ({type(e).__name__})"
        if pesan != _galat_terakhir:  # UI memanggil berulang; cukup catat sekali
            _galat_terakhir = pesan
            logs.galat("konfigurasi Shopee", e)
        return [], pesan


def semua_toko() -> list[TokoShopee]:
    return baca_daftar()[0]


def toko_dari_slug(slug: str) -> TokoShopee | None:
    return next((t for t in semua_toko() if t.slug == slug), None)


def cari_toko(nama: str) -> TokoShopee:
    """Cocokkan username, slug, atau nama toko (tanpa peduli huruf besar/kecil)."""
    kunci = nama.strip().lower()
    daftar = semua_toko()
    for t in daftar:
        if kunci in (t.username, t.slug, t.nama.lower()):
            return t
    raise SystemExit(f"Toko Shopee '{nama}' tidak dikenal. Pilihan: {', '.join(t.username for t in daftar)}")


def periksa_identitas(toko: TokoShopee, shop_id: str) -> None:
    """shop_id pertama disimpan ke store.json; run berikutnya harus sama dan bukan milik toko lain."""
    for t in semua_toko():
        if t.username != toko.username and baca_json(t.store_file, {}).get("shop_id") == shop_id:
            raise RuntimeError(f"shop_id {shop_id} ternyata milik toko '{t.nama}', bukan '{toko.nama}'")
    if toko.store_file.exists():
        try:
            tersimpan = json.loads(toko.store_file.read_text(encoding="utf-8")).get("shop_id")
        except (ValueError, AttributeError):
            raise RuntimeError(f"{toko.store_file} rusak, periksa secara manual")
        if tersimpan != shop_id:
            raise RuntimeError(f"shop_id sesi ({shop_id}) != yang tersimpan untuk '{toko.nama}' ({tersimpan}). "
                               "Hapus store.json bila memang disengaja.")
    else:
        toko.dir.mkdir(parents=True, exist_ok=True)
        toko.store_file.write_text(json.dumps({"nama": toko.nama, "shop_id": shop_id}, indent=2), encoding="utf-8")
