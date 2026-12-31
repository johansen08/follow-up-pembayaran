"""Metrik kinerja terstruktur: data/log/metrik.jsonl (satu JSON per baris).

Tujuan: setiap pengiriman punya catatan waktu per fase supaya (1) peningkatan kecepatan bisa dibuktikan
dengan angka, (2) kejadian yang jauh di atas rata-rata bisa ditelusuri penyebabnya. Laporan: `python
main.py --laporan-metrik` (src/laporan_metrik.py).

Jenis catatan (`jenis`):
  order        satu pesanan selesai diproses: hasil, durasi total, durasi per fase, percobaan, error
  jeda         jeda acak antar pesanan (detik rencana & kenyataan)
  toko         satu sesi toko selesai: durasi buka Chrome, ambil daftar pesanan, kirim, total, alasan berhenti
  toko_fase    fase di tingkat toko (buka_browser, ambil_pesanan, tutup_browser, ...)
  captcha      captcha muncul/hilang
  macet        penjaga macet mematikan Chrome
  tab_siap     tab pesanan berikutnya selesai disiapkan di dalam jeda
  tab_siap_dilewati  tab siap dinyalakan tetapi tidak jadi: alasan 'ram' (RAM bebas) atau 'gagal' (error)
  program      program mulai (menyimpan konfigurasi kinerja)

Aturan keras: mencatat metrik TIDAK BOLEH membuat program gagal atau melambat berarti. Semua fungsi di sini
menelan error sendiri, dan tulisan berkas dikunci supaya baris dari beberapa thread tidak bercampur.
Nama pembeli tidak pernah dicatat (hanya nomor pesanan).
"""

from __future__ import annotations

import json
import statistics
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import logs
from .config import ROOT

FILE = ROOT / "data" / "log" / "metrik.jsonl"
MAKS_UKURAN = 20_000_000      # byte; di atas ini berkas dirotasi jadi metrik.jsonl.1 (satu cadangan)
SESI = uuid.uuid4().hex[:8]   # pengenal satu kali jalan program; membedakan data sebelum/sesudah perubahan

# Deteksi anomali: sebuah pesanan dianggap anomali bila durasinya > FAKTOR x median jendela terakhir DAN
# lebih lambat dari median sedikitnya SELISIH_MIN detik (mencegah alarm palsu pada median yang kecil).
JENDELA_ANOMALI = 30
MIN_SAMPEL_ANOMALI = 8
FAKTOR_ANOMALI = 2.0
SELISIH_MIN = 15.0

_kunci = threading.Lock()
_lokal = threading.local()
_riwayat: dict[str, deque] = defaultdict(lambda: deque(maxlen=JENDELA_ANOMALI))
_nonaktif = False  # berubah True bila berkas tidak bisa ditulis; tidak dicoba terus-menerus
_sudah_seed = False
BARIS_SEED = 400  # baris terakhir berkas yang dibaca untuk mengisi jendela anomali saat program baru mulai


def _sekarang() -> dict:
    t = time.time()
    return {"ts": round(t, 3), "waktu": datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")}


def catat(jenis: str, **data) -> None:
    """Tulis satu baris metrik. Tidak pernah melempar."""
    global _nonaktif
    if _nonaktif:
        return
    try:
        baris = {**_sekarang(), "jenis": jenis, "sesi": SESI, "thread": threading.current_thread().name, **data}
        teks = json.dumps(baris, ensure_ascii=False, default=str) + "\n"
        with _kunci:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            _putar_bila_besar()
            with open(FILE, "a", encoding="utf-8") as f:
                f.write(teks)
    except Exception as e:  # metrik tidak boleh mengganggu pengiriman
        _nonaktif = True
        try:
            logs.log.warning("metrik dimatikan, berkas %s tidak bisa ditulis: %r", FILE, e)
        except Exception:
            pass


def _putar_bila_besar() -> None:
    try:
        if FILE.exists() and FILE.stat().st_size > MAKS_UKURAN:
            lama = Path(str(FILE) + ".1")
            lama.unlink(missing_ok=True)
            FILE.replace(lama)
    except OSError:
        pass


# ------------------------------------------------------------------ konteks thread (marketplace & toko)
def atur_konteks(marketplace: str, toko: str) -> None:
    _lokal.konteks = {"marketplace": marketplace, "toko": toko}
    _lokal.rekaman = None


def konteks() -> dict:
    return getattr(_lokal, "konteks", None) or {}


def tab_siap_dilewati(alasan: str, **data) -> None:
    catat("tab_siap_dilewati", **konteks(), alasan=alasan, **data)


# ------------------------------------------------------------------ fase tingkat toko
@contextmanager
def waktu_toko(nama: str, **tambahan):
    """Ukur satu fase tingkat toko dan catat sebagai `toko_fase`. Error di dalam blok tetap diteruskan."""
    mulai = time.monotonic()
    hasil = "ok"
    try:
        yield
    except BaseException as e:
        hasil = f"error:{type(e).__name__}"
        raise
    finally:
        catat("toko_fase", **konteks(), fase=nama, durasi=round(time.monotonic() - mulai, 2), hasil=hasil, **tambahan)


# ------------------------------------------------------------------ satu pesanan
class Rekaman:
    """Data satu pesanan yang sedang diproses di satu thread."""

    def __init__(self, order_id: str, urutan: int, total: int):
        self.order_id, self.urutan, self.total = order_id, urutan, total
        self.mulai = time.monotonic()
        self.fase: dict[str, float] = {}
        self.jumlah_fase: dict[str, int] = {}
        self.catatan: dict = {}


def mulai_order(order_id: str, urutan: int = 0, total: int = 0) -> Rekaman:
    r = Rekaman(order_id, urutan, total)
    _lokal.rekaman = r
    return r


def tandai(**kv) -> None:
    """Tambahkan keterangan ke pesanan yang sedang berjalan (mis. percobaan=2, alasan_gagal='...')."""
    r = getattr(_lokal, "rekaman", None)
    if r is not None:
        r.catatan.update(kv)


def tambah_hitung(nama: str, n: int = 1) -> None:
    r = getattr(_lokal, "rekaman", None)
    if r is not None:
        r.catatan[nama] = r.catatan.get(nama, 0) + n


@contextmanager
def fase(nama: str):
    """Ukur satu fase pesanan yang sedang berjalan; durasi fase yang sama dijumlahkan (mis. dua percobaan).
    Tanpa pesanan aktif di thread ini tidak melakukan apa pun."""
    r = getattr(_lokal, "rekaman", None)
    mulai = time.monotonic()
    try:
        yield
    finally:
        if r is not None:
            r.fase[nama] = r.fase.get(nama, 0.0) + (time.monotonic() - mulai)
            r.jumlah_fase[nama] = r.jumlah_fase.get(nama, 0) + 1


def selesai_order(hasil: str, **tambahan) -> dict | None:
    """Tutup rekaman pesanan, tulis `order`, dan beri peringatan di log bila durasinya anomali.
    Return baris yang ditulis (untuk uji), None bila tidak ada pesanan aktif."""
    try:
        r = getattr(_lokal, "rekaman", None)
        if r is None:
            return None
        _lokal.rekaman = None
        durasi = time.monotonic() - r.mulai
        data = {
            **konteks(), "order_id": r.order_id, "no": r.urutan, "dari": r.total, "hasil": hasil,
            "durasi": round(durasi, 2),
            "fase": {k: round(v, 2) for k, v in r.fase.items()},
            **r.catatan, **tambahan,
        }
        data.setdefault("mode", "kirim")
        anomali = _nilai_anomali(kunci_anomali(data), durasi)
        if anomali:
            data["anomali"] = anomali
            _peringatkan(data)
        catat("order", **data)
        return data
    except Exception as e:
        try:
            logs.galat("metrik selesai_order", e)
        except Exception:
            pass
        return None


def kunci_anomali(data: dict) -> str:
    """Kelompok pembanding. Pesanan Shopee yang memuat tab sendiri (ada fase tab_baru) ~30 dtk lebih lama
    daripada yang memakai tab siap, jadi punya patokan terpisah."""
    kunci = f"{data.get('marketplace', '')}:{data.get('mode', 'kirim')}"
    return kunci + (":tab_baru" if "tab_baru" in (data.get("fase") or {}) else "")


def _nilai_anomali(kunci: str, durasi: float) -> dict | None:
    """Bandingkan dengan jendela pesanan terakhir marketplace+mode yang sama (hanya yang BUKAN anomali yang
    masuk jendela, supaya satu kejadian lambat tidak menaikkan patokan)."""
    with _kunci:
        _seed_dari_berkas()
        jendela = _riwayat[kunci]
        if len(jendela) >= MIN_SAMPEL_ANOMALI:
            median = statistics.median(jendela)
            if durasi > FAKTOR_ANOMALI * median and durasi - median >= SELISIH_MIN:
                return {"median_jendela": round(median, 2), "rasio": round(durasi / median, 2)}
        jendela.append(durasi)
    return None


def _seed_dari_berkas() -> None:
    """Sekali per proses: isi jendela dari pesanan non-anomali terakhir di berkas, supaya pesanan lambat di
    awal program (saat jendela masih kosong) tetap bisa dikenali. Dipanggil dengan _kunci terpegang."""
    global _sudah_seed
    if _sudah_seed:
        return
    _sudah_seed = True
    try:
        if not FILE.exists():
            return
        for baris in FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-BARIS_SEED:]:
            try:
                d = json.loads(baris)
            except ValueError:
                continue
            if d.get("jenis") == "order" and not d.get("anomali") and isinstance(d.get("durasi"), (int, float)):
                _riwayat[kunci_anomali(d)].append(d["durasi"])
    except Exception:
        pass


def _peringatkan(data: dict) -> None:
    fase_terlama = max(data["fase"].items(), key=lambda kv: kv[1], default=("?", 0))
    logs.log.warning(
        "ANOMALI kecepatan %s/%s pesanan %s: %.1f dtk (%.1fx median %.1f dtk), hasil=%s, fase terlama=%s %.1f dtk, "
        "rincian=%s", data.get("marketplace"), data.get("toko"), data.get("order_id"), data["durasi"],
        data["anomali"]["rasio"], data["anomali"]["median_jendela"], data["hasil"], fase_terlama[0],
        fase_terlama[1], data["fase"])


def reset_jendela() -> None:
    """Khusus uji."""
    global _sudah_seed
    with _kunci:
        _riwayat.clear()
        _sudah_seed = True  # uji mengisi jendela sendiri; jangan membaca berkas


@contextmanager
def jeda_tercatat(rencana: float):
    """Ukur jeda antar pesanan (waktu kenyataan bisa lebih pendek bila user menekan Hentikan)."""
    mulai = time.monotonic()
    try:
        yield
    finally:
        catat("jeda", **konteks(), rencana=round(rencana, 2), nyata=round(time.monotonic() - mulai, 2))
