"""Log pesanan yang sudah di-FU (per toko). Keberadaan order_id di log = JANGAN dikirim lagi."""

from __future__ import annotations

import json
from datetime import datetime

from .stores import Toko
from .util import baca_json, ganti_berkas, tulis_json


class LogKirim:
    def __init__(self, toko: Toko):
        self._file = toko.log_file
        self._data: dict[str, dict] = {}
        if self._file.exists():
            try:
                self._data = json.loads(self._file.read_text(encoding="utf-8"))
            except Exception:
                # sengaja raise (bukan sys.exit): thread UI web tidak boleh mati diam-diam
                raise RuntimeError(f"{self._file} rusak, toko ini dihentikan agar tidak kirim ganda. "
                                   "Periksa/perbaiki berkas itu secara manual.")

    def __contains__(self, order_id: str) -> bool:
        return order_id in self._data

    def __len__(self) -> int:
        return len(self._data)

    def status(self, order_id: str) -> str:
        return self._data.get(order_id, {}).get("status", "")

    def catat(self, order_id: str, status: str, pembeli: str) -> None:
        self._data[order_id] = {
            "status": status,
            "waktu": datetime.now().isoformat(timespec="seconds"),
            "pembeli": pembeli,
        }
        self._simpan()

    def hapus_percobaan(self, order_id: str) -> bool:
        """Hapus catatan 'mencoba' yang terbukti tidak jadi (Enter tidak pernah ditekan) supaya pesanan boleh
        dicoba lagi. Status lain (terkirim, tidak_pasti, ...) tidak pernah dihapus lewat sini."""
        if self._data.get(order_id, {}).get("status") != "mencoba":
            return False
        del self._data[order_id]
        self._simpan()
        return True

    def ubah_status(self, order_id: str, status: str) -> None:
        self._data[order_id]["status"] = status
        self._simpan()

    # --- hitungan gagal-cek (BELUM_KETIK) per pesanan, lintas run. Berkas terpisah dari log kirim: ADA di
    # send_log = jangan kirim lagi, sedangkan pesanan yang gagal dicek justru harus tetap boleh dicoba.
    @property
    def _berkas_gagal(self):
        return self._file.with_name("gagal_chat.json")

    def _baca_gagal(self) -> dict:
        d = baca_json(self._berkas_gagal, {})
        return d if isinstance(d, dict) else {}

    def jumlah_gagal(self, order_id: str) -> int:
        n = self._baca_gagal().get(order_id, {}).get("n", 0)
        return n if isinstance(n, int) else 0

    def catat_gagal(self, order_id: str) -> int:
        """Tambah hitungan gagal-cek pesanan ini; return hitungan baru."""
        d = self._baca_gagal()
        n = self.jumlah_gagal(order_id) + 1
        d[order_id] = {"n": n, "waktu": datetime.now().isoformat(timespec="seconds")}
        tulis_json(self._berkas_gagal, d)
        return n

    def hapus_gagal(self, order_id: str) -> None:
        d = self._baca_gagal()
        if d.pop(order_id, None) is not None:
            tulis_json(self._berkas_gagal, d)

    def urutkan_gagal_belakang(self, target: list[dict]) -> list[dict]:
        """Pesanan yang pernah gagal dicek dikerjakan terakhir (urutan lain tetap): pesanan baru tidak
        ikut tertahan oleh pesanan bermasalah yang memicu berhenti-setelah-gagal-beruntun."""
        d = self._baca_gagal()
        return sorted(target, key=lambda o: bool(d.get(o["order_id"])))

    def _simpan(self) -> None:
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        ganti_berkas(tmp, self._file)
