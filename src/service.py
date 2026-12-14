"""Menjalankan FU untuk beberapa toko di thread latar & menyimpan status yang dibaca UI web.

Tiap marketplace punya satu JALUR: antrean toko. Bawaannya toko diproses berurutan oleh satu thread dengan
satu Chrome bot. Jalur TikTok dan Shopee boleh berjalan bersamaan, dan bila `performa.paralel(marketplace)`
> 1 sebuah jalur memproses beberapa toko sekaligus (satu Chrome per toko, lihat src/penjadwal.py). Jalur yang
selesai lebih dulu tidak memengaruhi jalur lainnya.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import logs, metrik, notif, penjadwal, performa, runner
from .config import NAMA_MARKETPLACE
from .stores import Toko


class SedangJalan(Exception):
    pass


def pesan_galat(e: BaseException) -> str:
    """Ringkas & ramahkan pesan error untuk ditampilkan di kartu toko."""
    teks = " ".join(str(e).split())
    if "no location or size" in teks:
        return "Kotak chat belum tampil/tidak bisa diklik. Cek chat pesanan itu manual, lalu coba lagi."
    return (teks or e.__class__.__name__)[:200]


class RunManager:
    def __init__(self, jalankan_toko: Callable = runner.jalankan_toko,
                 beri_tahu: Callable[[str, str], None] = notif.peringatan):
        self._jalankan_toko = jalankan_toko  # bisa diganti saat uji
        self._beri_tahu = beri_tahu          # pop-up + suara saat proses terhenti
        self._lock = threading.Lock()
        self._stop: dict[str, threading.Event] = {}  # per marketplace
        # {"per": {slug: status toko}, "jalur": {marketplace: status antrean}}
        self._state: dict | None = None

    # ---- dibaca UI ----
    def snapshot(self) -> dict | None:
        """Rincian per marketplace ada di "jalur"; kunci di tingkat atas adalah gabungan semua jalur."""
        with self._lock:
            if self._state is None:
                return None
            per = {k: dict(v) for k, v in self._state["per"].items()}
            jalur = {pf: {**j, "cur": dict(j["cur"]) if j["cur"] else None}
                     for pf, j in self._state["jalur"].items()}
        semua = jalur.values()
        aktif = any(j["active"] for j in semua)
        return {
            "active": aktif,
            "stop": any(j["stop"] for j in semua),
            "t0": min(j["t0"] for j in semua),
            "t1": None if aktif else max(j["t1"] for j in semua),
            "idx": sum(j["idx"] for j in semua),
            "n": sum(j["n"] for j in semua),
            "cur": next((j["cur"] for j in semua if j["cur"]), None),
            "per": per,
            "jalur": jalur,
        }

    def aktif(self, platform: str | None = None) -> bool:
        """True bila `platform` sedang berjalan; tanpa `platform`, bila ada marketplace mana pun."""
        with self._lock:
            return bool(self._state) and any(j["active"] for pf, j in self._state["jalur"].items()
                                             if platform in (None, pf))

    # ---- kontrol ----
    def mulai(self, daftar: list[Toko], pesan_untuk: Callable[[Toko], str]) -> None:
        """Jalankan toko di jalur marketplace masing-masing. SedangJalan (dan tidak ada satu pun yang
        dimulai) bila salah satu marketplace-nya masih berjalan."""
        antrean: dict[str, list[Toko]] = {}
        for t in daftar:
            antrean.setdefault(t.platform, []).append(t)
        pesan = {t.slug: pesan_untuk(t) for t in daftar}  # sebelum status diubah: bila gagal, tak ada sisa
        metrik.catat("run_mulai", toko=[t.slug for t in daftar], konfig=performa.ringkasan())
        with self._lock:
            lama = self._state["jalur"] if self._state else {}
            sibuk = [NAMA_MARKETPLACE[pf] for pf in antrean if pf in lama and lama[pf]["active"]]
            if sibuk:
                raise SedangJalan(f"Proses {' & '.join(sibuk)} masih berjalan")
            if not any(j["active"] for j in lama.values()):
                self._state = {"per": {}, "jalur": {}}
            else:  # marketplace lain sedang jalan: statusnya dipertahankan
                self._state["per"] = {k: v for k, v in self._state["per"].items() if v["platform"] not in antrean}
            for pf, toko in antrean.items():
                self._stop[pf] = threading.Event()
                self._state["jalur"][pf] = {"active": True, "stop": False, "t0": time.time(), "t1": None,
                                            "idx": 0, "n": len(toko), "cur": None}
                for t in toko:
                    self._state["per"][t.slug] = {"platform": pf, "status": "menunggu", "done": 0, "total": 0,
                                                  "skip": 0, "msg": "", "warn": False}
            kerja = [threading.Thread(target=self._kerja, args=(pf, toko, pesan, self._stop[pf]),
                                      name=logs.AWALAN_THREAD_JALUR + pf, daemon=True)
                     for pf, toko in antrean.items()]
        for thread in kerja:
            thread.start()

    def hentikan(self, platform: str | None = None) -> None:
        """Hentikan satu marketplace, atau semuanya bila `platform` kosong."""
        with self._lock:
            for pf, j in (self._state["jalur"] if self._state else {}).items():
                if platform in (None, pf) and j["active"]:
                    j["stop"] = True
                    self._stop[pf].set()

    # ---- thread kerja (satu per marketplace) ----
    def _ubah(self, slug: str, **kv) -> None:
        with self._lock:
            self._state["per"][slug].update(kv)

    def _kerja(self, platform: str, daftar: list[Toko], pesan: dict[str, str], stop: threading.Event) -> None:
        try:
            self._loop(platform, daftar, pesan, stop)
        finally:  # apa pun yang terjadi, jalur harus ditandai selesai (jangan menggantung di "berjalan")
            with self._lock:
                self._state["jalur"][platform].update(active=False, cur=None, t1=time.time())

    def _loop(self, platform: str, daftar: list[Toko], pesan: dict[str, str], stop: threading.Event) -> None:
        def kerja(toko: Toko) -> None:
            with self._lock:
                self._state["jalur"][platform]["idx"] += 1
            if stop.is_set():
                self._ubah(toko.slug, status="berhenti", msg="Dihentikan pengguna")
                return
            self._ubah(toko.slug, status="jalan")
            try:
                self._jalankan_toko(toko, True, 0, pesan[toko.slug],
                                    hook=lambda ev, s=toko.slug: self._hook(s, ev), stop=stop)
            except BaseException as e:  # satu toko gagal tidak menghentikan toko lain
                logs.galat(f"toko {toko.nama} berhenti", e)
                self._ubah(toko.slug, status="berhenti", msg=pesan_galat(e))
                self._beri_tahu(f"Proses terhenti: {toko.nama} ({NAMA_MARKETPLACE[platform]})", pesan_galat(e))
            with self._lock:
                p = self._state["per"][toko.slug]
                if p["status"] == "jalan":
                    p["status"] = "selesai"
                cur = self._state["jalur"][platform]["cur"]
                if cur and cur.get("toko") == toko.slug:  # jalur paralel: jangan menghapus pesanan toko lain
                    self._state["jalur"][platform]["cur"] = None

        penjadwal.jalankan(daftar, kerja, performa.paralel(platform),
                           nama_thread=logs.AWALAN_THREAD_JALUR + platform)

    def _hook(self, slug: str, ev: dict) -> None:
        with self._lock:
            p = self._state["per"][slug]
            jalur = self._state["jalur"][p["platform"]]
            t = ev["t"]
            if t == "target":
                if not p["done"]:  # setelah diulang, angka dari percobaan sebelumnya dipertahankan
                    p["skip"] = ev["skip"]
                p["total"] = p["done"] + ev["total"]
                if not p["total"]:
                    p["msg"] = "Tidak ada pesanan baru"
            elif t == "proses":
                jalur["cur"] = {"toko": slug, "no": ev["no"]}
            elif t == "hasil":
                p["done"] += 1
                if jalur["cur"] and jalur["cur"].get("toko") == slug:
                    jalur["cur"] = None
                if ev["status"] == "perlu_dicek":
                    p["warn"] = True
            elif t == "ulang":
                if jalur["cur"] and jalur["cur"].get("toko") == slug:
                    jalur["cur"] = None
                p["msg"] = "Sempat macet, diulang otomatis dengan Chrome baru"
            elif t == "captcha":
                p["msg"] = "Captcha terdeteksi: selesaikan di jendela Chrome" if ev["ada"] else ""
            elif t == "selesai" and ev.get("berhenti"):
                p["status"], p["msg"] = "berhenti", ev["berhenti"]
                logs.log.warning("toko %s berhenti: %s", slug, ev["berhenti"])
                if ev["berhenti"] != "Dihentikan pengguna":
                    self._beri_tahu(f"Proses terhenti: {slug}", ev["berhenti"])
