"""Laporan error:  python main.py --laporan-error [HARI]

Merangkum data/log/error.log (ditulis logs.py) dan send_log tiap toko supaya tidak perlu membaca
traceback satu per satu:
  * jumlah error per KATEGORI per hari (HARI terakhir, bawaan 7) dan total seluruh log
  * pesanan `ditolak_tetap` (butuh cek manual) dan `tidak_pasti` / `mencoba` yang belum diperiksa
  * biaya fallback tab lama -> tab baru (dari metrik)
Tidak memuat nama pembeli; hanya nomor pesanan.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from . import logs
from .laporan_metrik import baca_metrik

_KEPALA = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d),\d+ (\w+) \[([^\]]*)\] (.*)$")

# Urutan penting: aturan pertama yang cocok dipakai. Pola dicocokkan ke baris pertama entri.
_ATURAN = [
    (r"sudah mengetik: True", "kirim: error SESUDAH mengetik (cek tidak_pasti)"),
    (r"tidak ada kemajuan", "penjaga macet 300 dtk: Chrome dimatikan"),
    (r"melewati .* dtk sebelum mengetik", "batas waktu per pesanan: tab ditutup"),
    (r"sesi login TikTok habis", "sesi login TikTok habis (perlu login ulang)"),
    (r"ambil daftar pesanan.*tidak tertangkap", "daftar pesanan: request tidak tertangkap"),
    (r"ambil daftar pesanan.*order/list gagal", "daftar pesanan: server menolak (order/list gagal)"),
    (r"ambil daftar pesanan.*(?i:timeout)", "daftar pesanan: timeout"),
    (r"ambil daftar pesanan.*(BrowserConnectError|PageDisconnectedError)", "daftar pesanan: browser terputus"),
    (r"ambil daftar pesanan", "daftar pesanan: lainnya"),
    (r"^kirim .*(BrowserConnectError|PageDisconnectedError)", "kirim: browser terputus"),
    (r"^(kirim|cek chat)", "kirim/cek chat: lainnya"),
    (r"menyiapkan tab", "tab siap gagal disiapkan"),
    (r"persiapan di dalam jeda", "persiapan di dalam jeda gagal"),
    (r"berhenti:.*Kotak chat tidak ditemukan", "toko berhenti: pesanan gagal beruntun (kotak chat tidak ditemukan)"),
    (r"berhenti:", "toko berhenti"),
    (r"ANOMALI kecepatan", "anomali kecepatan (rincian: --laporan-metrik)"),
    (r"toko .*Chrome akun", "toko dihentikan: Chrome akun Shopee dipakai/bermasalah"),
    (r"toko .*order/list", "daftar pesanan: server menolak (order/list gagal)"),
    (r"port Chrome bot", "port Chrome bot belum lepas"),
    (r"menyembunyikan jendela Chrome", "jendela Chrome gagal disembunyikan"),
    (r"Error tak tertangani", "error tak tertangani"),
    (r"kartu pesanan Shopee dilewati", "kartu pesanan Shopee dilewati"),
    (r"captcha", "captcha"),
]


TAMPIL_KATEGORI = 20


def kategori(pesan: str) -> str:
    for pola, nama in _ATURAN:
        if re.search(pola, pesan):
            return nama
    return "lainnya: " + re.sub(r"\d{3,}", "N", pesan)[:60]


def baca_error(berkas: Path | None = None) -> list[dict]:
    berkas = berkas or logs.LOG_DIR / "error.log"
    hasil: list[dict] = []
    if not berkas.exists():
        return hasil
    for baris in berkas.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _KEPALA.match(baris)
        if m:
            hasil.append({"tanggal": m[1], "jam": m[2], "level": m[3], "thread": m[4], "pesan": m[5],
                          "kategori": kategori(m[5])})
    return hasil


def _daftar_toko() -> list:
    daftar = []
    try:
        from .stores import semua_toko
        daftar += semua_toko()
    except Exception:
        pass
    try:
        from .shopee.toko import semua_toko as toko_shopee
        daftar += toko_shopee()
    except Exception:
        pass
    return daftar


def _isi_log(toko) -> dict:
    try:
        d = json.loads(Path(toko.log_file).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def pesanan_perlu_dicek(daftar_toko: list | None = None) -> dict[str, list[tuple[str, str, str]]]:
    """status -> [(toko, nomor pesanan, waktu)] untuk status yang butuh manusia."""
    hasil: dict[str, list] = defaultdict(list)
    for toko in daftar_toko if daftar_toko is not None else _daftar_toko():
        for oid, v in _isi_log(toko).items():
            if isinstance(v, dict) and v.get("status") in ("ditolak_tetap", "tidak_pasti", "mencoba"):
                hasil[v["status"]].append((getattr(toko, "nama", "?"), oid, str(v.get("waktu", ""))))
    return {k: sorted(v, key=lambda x: x[2]) for k, v in hasil.items()}


def pesanan_gagal_cek(daftar_toko: list | None = None) -> list[tuple[str, str, int]]:
    """[(toko, nomor pesanan, jumlah gagal)] pesanan yang gagal dicek tetapi belum dibekukan (gagal_chat.json)."""
    hasil = []
    for toko in daftar_toko if daftar_toko is not None else _daftar_toko():
        try:
            d = json.loads(Path(toko.log_file).with_name("gagal_chat.json").read_text(encoding="utf-8"))
        except Exception:
            continue
        for oid, v in (d.items() if isinstance(d, dict) else []):
            n = v.get("n") if isinstance(v, dict) else None
            if isinstance(n, int) and n > 0:
                hasil.append((getattr(toko, "nama", "?"), oid, n))
    return sorted(hasil, key=lambda x: (-x[2], x[0], x[1]))


def biaya_fallback(metrik_baris: list[dict]) -> str:
    orders = [d for d in metrik_baris if d.get("jenis") == "order" and d.get("mode", "kirim") == "kirim"
              and isinstance(d.get("durasi"), (int, float))]
    jatuh = [d for d in orders if d.get("gagal_tab_lama")]
    normal = [d["durasi"] for d in orders if not d.get("gagal_tab_lama") and d["hasil"] == "terkirim"]
    if not jatuh:
        return "  tidak ada fallback tab lama -> tab baru"
    med = statistics.median(normal) if normal else 0.0
    ekstra = sum(max(0.0, d["durasi"] - med) for d in jatuh) / 60
    alasan = Counter(re.sub(r"\d{3,}", "N", str(d["gagal_tab_lama"]))[:70] for d in jatuh)
    teks = [f"  {len(jatuh)} pesanan jatuh dari tab lama ke tab baru; kelebihan waktu sekitar {ekstra:.0f} menit "
            f"(median pesanan normal {med:.0f} dtk)"]
    teks += [f"    {n:>3}x {a}" for a, n in alasan.most_common(5)]
    return "\n".join(teks)


def laporan(hari: int = 7, entri: list[dict] | None = None, daftar_toko: list | None = None,
            metrik_baris: list[dict] | None = None, hari_ini: date | None = None) -> str:
    entri = baca_error() if entri is None else entri
    hari_ini = hari_ini or date.today()
    kolom = [(hari_ini - timedelta(days=i)).isoformat() for i in range(hari - 1, -1, -1)]
    out = ["# LAPORAN ERROR", f"sumber: {logs.LOG_DIR / 'error.log'}  ({len(entri)} entri)"]
    if not entri:
        out.append("\n(error.log kosong atau belum ada)")
    else:
        per = defaultdict(Counter)
        for e in entri:
            per[e["kategori"]][e["tanggal"]] += 1
        out.append(f"\n## PER KATEGORI  (kolom = {hari} hari terakhir; 'total' = seluruh isi log)")
        out.append(f"  {'kategori':<56}{'total':>6}  " + " ".join(k[5:] for k in kolom))
        urut = sorted(per.items(), key=lambda kv: -sum(kv[1].values()))
        for nama, c in urut[:TAMPIL_KATEGORI]:
            out.append(f"  {nama[:55]:<56}{sum(c.values()):>6}  " + " ".join(f"{c.get(k, 0):>5}" for k in kolom))
        sisa = urut[TAMPIL_KATEGORI:]
        if sisa:
            out.append(f"  ... {len(sisa)} kategori lain ({sum(sum(c.values()) for _, c in sisa)} entri)")
        level = Counter(e["level"] for e in entri)
        out.append("  level: " + ", ".join(f"{k}={v}" for k, v in level.most_common()))

    butuh = pesanan_perlu_dicek(daftar_toko)
    judul = {"ditolak_tetap": "DITOLAK TETAP (cek chat manual; hapus catatan di send_log.json bila ingin dicoba lagi)",
             "tidak_pasti": "TIDAK PASTI (Enter ditekan tetapi tidak terverifikasi; cek chat manual)",
             "mencoba": "MENCOBA (macet/mati saat mengetik; cek chat manual, jangan dikirim ulang otomatis)"}
    for status in ("tidak_pasti", "ditolak_tetap", "mencoba"):
        daftar = butuh.get(status, [])
        out.append(f"\n## {judul[status]}: {len(daftar)}")
        out += [f"  {w[:16]}  {toko}  {oid}" for toko, oid, w in daftar[:30]] or ["  tidak ada"]
        if len(daftar) > 30:
            out.append(f"  ... dan {len(daftar) - 30} lagi")
    gagal = pesanan_gagal_cek(daftar_toko)
    out.append(f"\n## GAGAL DICEK, MENUJU DIBEKUKAN (kotak chat tidak ditemukan; dibekukan sebagai ditolak_tetap "
               f"pada gagal ke-3): {len(gagal)}")
    out += [f"  {n}x  {toko}  {oid}" for toko, oid, n in gagal[:30]] or ["  tidak ada"]
    out.append("\n## BIAYA FALLBACK TAB LAMA")
    out.append(biaya_fallback(baca_metrik() if metrik_baris is None else metrik_baris))
    return "\n".join(out)
