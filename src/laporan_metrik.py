"""Laporan kecepatan dari data/log/metrik.jsonl:  python main.py --laporan-metrik

Isi laporan:
  * ringkasan per marketplace (mode kirim dan dry-run dipisah): jumlah, hasil, durasi rata-rata/median/p90/p95/maks
  * rincian durasi per fase -> fase mana yang paling memakan waktu
  * jeda antar pesanan & perkiraan laju (pesanan/jam) per toko
  * perbandingan antar konfigurasi (jeda, paralel): durasi per pesanan, captcha per 100 pesanan
  * pesanan ANOMALI (jauh di atas median) beserta fase terlama dan alasan gagal/error -> bahan penelusuran
  * penyebab gagal paling sering
  * BIAYA GAGAL (jam dan persen waktu kerja yang terbuang pada pesanan tidak sukses), median per MODE TAB
    (tab baru / tab lama / tab siap / jatuh ke tab baru), dan PERINGATAN otomatis di bagian atas
  * BASELINE dari log lama (fu-*.log, sebelum metrik ada) agar ada pembanding "sebelum"
Tidak ada nama pembeli di sini; hanya nomor pesanan.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

from . import metrik

BATAS_MACET_PER_HARI = 3          # peringatan bila macet lebih dari ini dalam sehari
BATAS_TIDAK_PASTI_PER_300 = 1.0   # peringatan bila tidak_pasti lebih dari ini per 300 pesanan kirim
HASIL_SUKSES = {"terkirim"}
HASIL_DILEWATI = {"sudah_ada", "sudah_dihubungi", "tak_layak", "tanpa_link"}
FAKTOR_ANOMALI = 2.0
SELISIH_MIN = 15.0
TOP_ANOMALI = 12


def baca_metrik(berkas: Path | None = None) -> list[dict]:
    berkas = berkas or metrik.FILE
    hasil: list[dict] = []
    for f in (Path(str(berkas) + ".1"), berkas):
        if not f.exists():
            continue
        for baris in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                d = json.loads(baris)
            except ValueError:
                continue  # baris terpotong (program mati saat menulis) dilewati
            if isinstance(d, dict):
                hasil.append(d)
    hasil.sort(key=lambda d: d.get("ts", 0))
    return hasil


def persentil(data: list[float], p: float) -> float:
    if not data:
        return 0.0
    urut = sorted(data)
    k = (len(urut) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(urut) - 1)
    return urut[lo] + (urut[hi] - urut[lo]) * (k - lo)


def statistik(data: list[float]) -> str:
    if not data:
        return "-"
    return (f"n={len(data)} rata2={statistics.mean(data):.1f}s median={statistics.median(data):.1f}s "
            f"p90={persentil(data, 90):.1f}s p95={persentil(data, 95):.1f}s maks={max(data):.1f}s")


def _konfig_untuk(baris: list[dict]) -> dict[int, str]:
    """Indeks baris order -> label konfigurasi (dari toko_mulai/run_mulai terakhir di thread yang sama)."""
    terakhir: dict[tuple, dict] = {}
    peta: dict[int, str] = {}
    for i, d in enumerate(baris):
        kunci = (d.get("sesi"), d.get("thread"))
        if d.get("jenis") in ("toko_mulai",) and isinstance(d.get("konfig"), dict):
            terakhir[kunci] = d["konfig"]
        elif d.get("jenis") == "order":
            k = terakhir.get(kunci)
            peta[i] = _label(k) if k else "tanpa-konfigurasi"
    return peta


def _label(k: dict) -> str:
    return (f"jeda {k.get('jeda_min'):g}-{k.get('jeda_max'):g}s, paralel tiktok={k.get('paralel_tiktok')} "
            f"shopee={k.get('paralel_shopee')}" + (", satu tab shopee" if k.get("satu_tab_shopee") else "")
            + (", tab siap shopee" if k.get("tab_siap_shopee") else "")
            + (", tab siap tiktok" if k.get("tab_siap_tiktok") else ""))


def deteksi_anomali(orders: list[dict]) -> list[dict]:
    """Anomali menurut median SELURUH data per (marketplace, mode) - dipakai laporan; catatan `anomali` yang
    ditulis saat berjalan memakai jendela bergulir dan ikut dihitung."""
    per = defaultdict(list)
    for d in orders:
        per[(d.get("marketplace"), d.get("mode", "kirim"))].append(d["durasi"])
    median = {k: statistics.median(v) for k, v in per.items() if len(v) >= 8}
    hasil = []
    for d in orders:
        m = median.get((d.get("marketplace"), d.get("mode", "kirim")))
        if d.get("anomali") or (m and d["durasi"] > FAKTOR_ANOMALI * m and d["durasi"] - m >= SELISIH_MIN):
            hasil.append({**d, "_median": m})
    return sorted(hasil, key=lambda d: -d["durasi"])


def _fase_terlama(d: dict) -> str:
    f = d.get("fase") or {}
    if not f:
        return "-"
    nama, dtk = max(f.items(), key=lambda kv: kv[1])
    return f"{nama} {dtk:.1f}s"


def _bagian_marketplace(orders: list[dict], jeda: list[dict]) -> list[str]:
    out: list[str] = []
    kunci = sorted({(d.get("marketplace", "?"), d.get("mode", "kirim")) for d in orders})
    for mp, mode in kunci:
        o = [d for d in orders if d.get("marketplace") == mp and d.get("mode", "kirim") == mode]
        out.append(f"\n## {mp.upper()} - {'KIRIM' if mode == 'kirim' else 'DRY-RUN'}  ({len(o)} pesanan)")
        out.append("hasil: " + ", ".join(f"{k}={v}" for k, v in Counter(d["hasil"] for d in o).most_common()))
        out.append("durasi per pesanan (tanpa jeda): " + statistik([d["durasi"] for d in o]))
        j = [x["nyata"] for x in jeda if x.get("marketplace") == mp]
        if j:
            rata_jeda = statistics.mean(j)
            rata = statistics.mean(d["durasi"] for d in o)
            out.append(f"jeda antar pesanan: rata2={rata_jeda:.1f}s (n={len(j)}) -> {rata_jeda / (rata + rata_jeda):.0%} "
                       f"dari waktu per pesanan; laju satu toko ~{3600 / (rata + rata_jeda):.0f} pesanan/jam")
        fase: dict[str, list[float]] = defaultdict(list)
        for d in o:
            for nama, dtk in (d.get("fase") or {}).items():
                fase[nama].append(dtk)
        if fase:
            total = statistics.mean(d["durasi"] for d in o)
            out.append("rincian fase (rata2 per pesanan yang melewati fase itu):")
            for nama, v in sorted(fase.items(), key=lambda kv: -sum(kv[1])):
                kontribusi = sum(v) / len(o)
                out.append(f"  {nama:<22} rata2={statistics.mean(v):6.1f}s median={statistics.median(v):6.1f}s "
                           f"p95={persentil(v, 95):6.1f}s  = {kontribusi / total:5.1%} dari durasi pesanan")
    return out


def _bagian_tab_siap(baris: list[dict]) -> list[str]:
    """Seberapa sering tab siap benar-benar terpakai, dan kenapa dilewati."""
    lewat = Counter((d.get("marketplace", "?"), d.get("alasan", "?"))
                    for d in baris if d.get("jenis") == "tab_siap_dilewati")
    if not lewat:
        return []
    dipakai = Counter(d.get("marketplace", "?") for d in baris if d.get("jenis") == "order" and d.get("tab_siap"))
    out = ["\n## TAB SIAP DILEWATI"]
    for mp in sorted({mp for mp, _ in lewat}):
        rinci = ", ".join(f"{alasan} {n}x" for (m, alasan), n in sorted(lewat.items()) if m == mp)
        out.append(f"  {mp:<7} dilewati: {rinci} (terpakai {dipakai[mp]} pesanan)")
    return out


def _bagian_konfigurasi(baris: list[dict]) -> list[str]:
    peta = _konfig_untuk(baris)
    grup: dict[str, list[dict]] = defaultdict(list)
    for i, label in peta.items():
        if baris[i].get("mode", "kirim") == "kirim":
            grup[(baris[i].get("marketplace", "?"), label)].append(baris[i])
    if len(grup) < 2:
        return []
    captcha = Counter()
    for i, d in enumerate(baris):  # captcha dikaitkan ke konfigurasi lewat thread/sesi yang sama
        if d.get("jenis") == "captcha" and d.get("kejadian") == "muncul":
            captcha[(d.get("sesi"), d.get("thread"))] += 1
    out = ["\n## PERBANDINGAN KONFIGURASI (hanya mode kirim)"]
    for (mp, label), o in sorted(grup.items()):
        threads = {(d.get("sesi"), d.get("thread")) for d in o}
        cap = sum(captcha[t] for t in threads)
        terkirim = sum(1 for d in o if d["hasil"] == "terkirim")
        out.append(f"{mp:<7} {label}")
        out.append(f"        {statistik([d['durasi'] for d in o])}  terkirim={terkirim}  "
                   f"captcha={cap} ({cap * 100 / max(len(o), 1):.1f} per 100 pesanan)")
    return out


def _bagian_anomali(orders: list[dict]) -> list[str]:
    a = deteksi_anomali(orders)
    out = [f"\n## ANOMALI KECEPATAN ({len(a)} dari {len(orders)} pesanan; > {FAKTOR_ANOMALI:g}x median dan >= {SELISIH_MIN:g}s lebih lambat)"]
    for d in a[:TOP_ANOMALI]:
        sebab = d.get("alasan_gagal") or d.get("error") or ("verifikasi lambat" if d.get("verifikasi_lambat") else "")
        median = f"{d['_median']:.0f}s" if d.get("_median") else "?"
        out.append(f"  {d['waktu']} {d.get('marketplace')}/{d.get('toko')} {d['order_id']}: {d['durasi']:.0f}s "
                   f"(median {median}) hasil={d['hasil']} fase terlama={_fase_terlama(d)}"
                   + (f" percobaan={d['percobaan']}" if d.get("percobaan", 1) != 1 else "")
                   + (f" | {sebab}" if sebab else ""))
    if not a:
        out.append("  tidak ada")
    return out


def _bagian_gagal(orders: list[dict]) -> list[str]:
    c = Counter()
    for d in orders:
        sebab = d.get("alasan_gagal") or d.get("error")
        if sebab:
            c[(d.get("marketplace"), re.sub(r"\d{6,}", "N", str(sebab))[:90])] += 1
    out = ["\n## PENYEBAB GAGAL / DITOLAK TERBANYAK"]
    out += [f"  {n:>4}x {mp}: {s}" for (mp, s), n in c.most_common(10)] or ["  tidak ada"]
    return out


def _kirim(orders: list[dict]) -> list[dict]:
    return [d for d in orders if d.get("mode", "kirim") == "kirim"]


def _bagian_biaya_gagal(orders: list[dict], jeda: list[dict]) -> list[str]:
    """Berapa banyak waktu kerja terbuang pada pesanan yang tidak sukses (mode kirim saja)."""
    out: list[str] = []
    for mp in sorted({d.get("marketplace", "?") for d in _kirim(orders)}):
        o = [d for d in _kirim(orders) if d.get("marketplace", "?") == mp]
        total = sum(d["durasi"] for d in o)
        gagal = [d for d in o if d["hasil"] not in HASIL_SUKSES | HASIL_DILEWATI]
        sukses = [d for d in o if d["hasil"] in HASIL_SUKSES]
        dilewati = [d for d in o if d["hasil"] in HASIL_DILEWATI]
        jam = lambda xs: sum(d["durasi"] for d in xs) / 3600
        j = sum(x["nyata"] for x in jeda if x.get("marketplace") == mp) / 3600
        out.append(f"{mp.upper()}: kerja {total / 3600:.1f} jam = sukses {jam(sukses):.1f} ({len(sukses)} pesanan), "
                   f"dilewati {jam(dilewati):.1f} ({len(dilewati)}), GAGAL {jam(gagal):.1f} jam "
                   f"({len(gagal)} pesanan = {len(gagal) / len(o):.0%} pesanan, "
                   f"{(sum(d['durasi'] for d in gagal) / total if total else 0):.0%} waktu kerja); jeda {j:.1f} jam")
        for hasil, n in Counter(d["hasil"] for d in gagal).most_common():
            xs = [d for d in gagal if d["hasil"] == hasil]
            out.append(f"    {hasil:<20} {n:>4}x  {jam(xs):.2f} jam  (rata2 {statistics.mean(d['durasi'] for d in xs):.0f}s)")
    return ["\n## BIAYA GAGAL (mode kirim)"] + out if out else []


def _mode_tab(d: dict) -> str:
    if d.get("gagal_tab_lama"):
        return "jatuh dari tab lama ke tab baru"
    if d.get("tab_dipakai_ulang"):
        return "tab lama (satu tab)"
    if d.get("tab_siap"):
        return "tab siap (pra-muat di jeda)"
    return "tab baru"


def _bagian_mode_tab(orders: list[dict]) -> list[str]:
    grup: dict[tuple, list[float]] = defaultdict(list)
    for d in _kirim(orders):
        if d["hasil"] in HASIL_SUKSES | HASIL_DILEWATI:
            grup[(d.get("marketplace", "?"), _mode_tab(d))].append(d["durasi"])
    mp_ragam = {mp for mp, label in grup if label != "tab baru"}
    if not mp_ragam:
        return []
    out = ["\n## DURASI PER MODE TAB (mode kirim; hanya pesanan sukses/dilewati)"]
    for (mp, label), v in sorted(grup.items()):
        if mp in mp_ragam:
            out.append(f"  {mp:<7} {label:<34} {statistik(v)}")
    return out


def peringatan(data: list[dict], orders: list[dict]) -> list[str]:
    """Peringatan otomatis: macet berulang dalam sehari dan terlalu banyak tidak_pasti."""
    hasil: list[str] = []
    macet = Counter(str(d.get("waktu", ""))[:10] for d in data if d.get("jenis") == "macet")
    for hari, n in sorted(macet.items()):
        if n > BATAS_MACET_PER_HARI:
            hasil.append(f"macet {n}x pada {hari} (batas {BATAS_MACET_PER_HARI}/hari): cek RAM dan jumlah toko paralel")
    for mp in sorted({d.get("marketplace", "?") for d in _kirim(orders)}):
        o = _kirim([d for d in orders if d.get("marketplace", "?") == mp])
        n = sum(1 for d in o if d["hasil"] == "tidak_pasti")
        per300 = n * 300 / len(o) if o else 0.0
        if per300 > BATAS_TIDAK_PASTI_PER_300:
            hasil.append(f"{mp}: tidak_pasti {n} dari {len(o)} pesanan kirim ({per300:.1f} per 300 pesanan, batas "
                         f"{BATAS_TIDAK_PASTI_PER_300:g}): cek chat pesanan itu secara manual (--laporan-error)")
    return hasil


def _bagian_toko(baris: list[dict]) -> list[str]:
    fase: dict[tuple, list[float]] = defaultdict(list)
    for d in baris:
        if d.get("jenis") == "toko_fase":
            fase[(d.get("marketplace", "?"), d.get("fase"))].append(d["durasi"])
    if not fase:
        return []
    out = ["\n## FASE TINGKAT TOKO (rata2 per sesi toko)"]
    for (mp, nama), v in sorted(fase.items()):
        if nama != "kirim":
            out.append(f"  {mp:<7} {nama:<20} {statistik(v)}")
    return out


# ---------------------------------------------------------------- baseline dari log teks lama
_POLA_ORDER = re.compile(r"^(\d\d:\d\d:\d\d)\s+\[(tiktok|shopee)(?:#\d+)?\] \[(\d+)/(\d+)\] \S+ .*?: ([A-Z_]+)\s*$")
_POLA_TOKO = re.compile(r"^(\d\d:\d\d:\d\d)\s+\[(tiktok|shopee)(?:#\d+)?\] === ")


def baseline_dari_log(folder: Path | None = None) -> dict[str, list[float]]:
    """Selang waktu antar pesanan berurutan (kerja + jeda) per marketplace dari fu-*.log. Hanya selang
    < 400 dtk dari pesanan ke-2 dst. dalam satu toko yang dihitung."""
    folder = folder or metrik.FILE.parent
    hasil: dict[str, list[float]] = defaultdict(list)
    for f in sorted(folder.glob("fu-*.log")):
        terakhir: dict[str, datetime] = {}
        for baris in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _POLA_TOKO.match(baris)
            if m:
                terakhir.pop(m[2], None)
                continue
            m = _POLA_ORDER.match(baris)
            if not m:
                continue
            t = datetime.strptime(m[1], "%H:%M:%S")
            if m[2] in terakhir and int(m[3]) > 1:
                selang = (t - terakhir[m[2]]).total_seconds()
                if 0 < selang < 400:
                    hasil[m[2]].append(selang)
            terakhir[m[2]] = t
    return hasil


def _bagian_baseline(folder: Path | None) -> list[str]:
    b = baseline_dari_log(folder)
    if not b:
        return []
    out = ["\n## BASELINE DARI LOG LAMA (fu-*.log; selang antar pesanan = kerja + jeda, sebelum metrik)"]
    for mp, v in sorted(b.items()):
        out.append(f"  {mp:<7} {statistik(v)}  -> ~{3600 / statistics.mean(v):.0f} pesanan/jam per toko")
    return out


def laporan(baris: Iterable[dict] | None = None, folder_log: Path | None = None) -> str:
    data = list(baris) if baris is not None else baca_metrik()
    orders = [d for d in data if d.get("jenis") == "order" and isinstance(d.get("durasi"), (int, float))]
    jeda = [d for d in data if d.get("jenis") == "jeda"]
    out = ["# LAPORAN KECEPATAN FOLLOW-UP", f"sumber: {metrik.FILE}  ({len(data)} catatan, {len(orders)} pesanan)"]
    warn = peringatan(data, orders)
    if warn:
        out += ["\n## PERINGATAN"] + [f"  ! {w}" for w in warn]
    if orders:
        out += _bagian_marketplace(orders, jeda)
        out += _bagian_biaya_gagal(orders, jeda)
        out += _bagian_mode_tab(orders)
        out += _bagian_tab_siap(data)
        out += _bagian_konfigurasi(data)
        out += _bagian_anomali(orders)
        out += _bagian_gagal(orders)
    else:
        out.append("\n(belum ada data metrik; jalankan follow-up dulu. Metrik terkumpul otomatis.)")
    out += _bagian_toko(data)
    out += _bagian_baseline(folder_log)
    return "\n".join(out)
