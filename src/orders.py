"""Ambil pesanan belum bayar dari halaman pesanan TikTok Seller."""

from __future__ import annotations

import json
import threading
import time
from typing import Callable
from urllib.parse import parse_qs, urlparse

from . import logs, macet, metrik
from .config import ORDER_URL, PAGE_SIZE, STATUS_BELUM_BAYAR

# Dipakai bila DrissionPage tidak memberi body request asli: body tab "pending" dari hasil sniff.
BODY_PENDING = {
    "search_condition": {"condition_list": {"search_tab": {"value": ["110"]}}},
    "sort_info": "6",
    "pagination_type": 0,
}

# Tanpa batas waktu, fetch yang ditahan TikTok (menunggu verifikasi/captcha, atau tidak dijawab) membuat
# run menggantung sampai penjaga macet mematikan Chrome (300 dtk, 3x per toko). Dengan AbortController
# permintaan gagal cepat sebagai galat biasa dan ikut jalur ulang/tunggu captcha.
BATAS_FETCH_MS = 45_000
# Log 19-21 Des: fetch tunggal dengan batas 45 dtk (AbortController) + timeout run_js 60 dtk tetap menggantung
# 300+ dtk sampai penjaga macet mematikan Chrome, 0 pengambilan berhasil. Jadi permintaan dimulai di halaman
# tanpa ditunggu (hasil ditaruh di window.__fu) lalu dibaca berkala; tiap panggilan CDP dibatasi waktu keras
# dari sisi Python (_dengan_batas), sehingga yang macet menjadi galat biasa dan masuk jalur ulang.
_MULAI_JS = (
    "window.__fu=null;const ac=new AbortController();const t=setTimeout(()=>ac.abort()," + str(BATAS_FETCH_MS) + ");"
    "fetch(arguments[0],{method:'POST',credentials:'include',signal:ac.signal,"
    "headers:{'content-type':'application/json','x-tt-oec-region':'ID'},body:arguments[1]})"
    ".then(r=>r.json()).then(d=>{window.__fu={ok:d}},e=>{window.__fu={err:String(e)}})"
    ".finally(()=>clearTimeout(t));return true"
)
_BACA_JS = "return window.__fu===undefined?{hilang:true}:window.__fu"
BATAS_USIA_JAM = 72  # pesanan lebih tua dari ini tak mungkin masih belum bayar; menghentikan paginasi
MAKS_HALAMAN = 300  # pengaman paginasi (15.000 pesanan); jauh di atas yang dibutuhkan dalam BATAS_USIA_JAM
BATAS_CDP = 15.0  # detik keras per panggilan CDP singkat
JEDA_BACA = 0.5


class FetchMacet(RuntimeError):
    """Panggilan ke Chrome tidak kembali dalam batas waktu keras (thread-nya ditinggalkan)."""


def _dengan_batas(fungsi: Callable, detik: float):
    """Jalankan `fungsi` di thread daemon; bila tak selesai dalam `detik`, lepaskan dan lempar FetchMacet.
    Berbeda dari timeout DrissionPage, ini tidak bergantung pada Chrome/pustaka yang mau menjawab."""
    hasil: dict = {}

    def kerja():
        try:
            hasil["nilai"] = fungsi()
        except BaseException as e:  # diteruskan ke pemanggil
            hasil["galat"] = e

    t = threading.Thread(target=kerja, name="fetch-tiktok", daemon=True)
    t.start()
    t.join(detik)
    if t.is_alive():
        raise FetchMacet(f"panggilan ke Chrome tidak kembali dalam {detik:.0f} detik")
    if "galat" in hasil:
        raise hasil["galat"]
    return hasil.get("nilai")


def _fetch_json(tab, url: str, body: dict):
    """POST JSON dari konteks halaman. Total waktu dibatasi BATAS_FETCH_MS + 15 dtk, tiap langkah BATAS_CDP."""
    _dengan_batas(lambda: tab.run_js(_MULAI_JS, url, json.dumps(body), timeout=BATAS_CDP), BATAS_CDP + 5)
    akhir = time.monotonic() + BATAS_FETCH_MS / 1000 + 15
    while True:
        time.sleep(JEDA_BACA)
        r = _dengan_batas(lambda: tab.run_js(_BACA_JS, timeout=BATAS_CDP), BATAS_CDP + 5)
        if isinstance(r, dict):
            if r.get("hilang"):
                raise RuntimeError("halaman berpindah saat order/list diambil (hasil hilang)")
            if "ok" in r:
                return r["ok"]
            if "err" in r:
                raise RuntimeError(f"fetch order/list gagal: {r['err']}")
        if time.monotonic() >= akhir:
            raise FetchMacet("order/list tidak dijawab TikTok dalam batas waktu")


class SesiHabis(RuntimeError):
    """Halaman pesanan tidak termuat karena sesi login toko sudah habis (dialihkan ke halaman masuk).
    Mengulang tidak ada gunanya: perlu login ulang oleh pengguna."""


_PENANDA_LOGIN = ("login", "passport", "signin", "sign-in", "account/")


def _halaman_login(tab) -> bool:
    try:
        url = str(tab.url or "").lower()
    except Exception:
        return False
    return any(p in url.split("?")[0] for p in _PENANDA_LOGIN)


def _ringkas(obj, batas: int = 300) -> str:
    try:
        teks = json.dumps(obj, ensure_ascii=False)
    except (TypeError, ValueError):
        teks = repr(obj)
    return teks if len(teks) <= batas else teks[:batas] + "..."


def _alasan(data: dict) -> str:
    """Alasan gagal yang informatif: message bisa None/kosong, jadi sertakan code dan isi respons."""
    pesan = data.get("message") or data.get("msg")
    return f"code={data.get('code')!r} message={pesan!r} respons={_ringkas(data)}"


def ambil_pesanan_belum_bayar(tab, percobaan: int = 3,
                              tunggu_captcha: Callable[[], bool] | None = None) -> tuple[str, list[dict]]:
    """Ambil daftar pesanan; gangguan sesaat (halaman berpindah, 'searchId', request tak tertangkap)
    diulang `percobaan` kali. Aman diulang: hanya membaca. Kegagalan karena captcha tidak dihitung:
    `tunggu_captcha` menahan sampai captcha selesai (True) sebelum halaman dimuat ulang."""
    ke = 1
    while True:
        try:
            return _ambil(tab)
        except Exception as e:
            if isinstance(e, SesiHabis):
                raise
            if tunggu_captcha and tunggu_captcha():
                continue
            # Data log 2-11 Des: percobaan ke-3 untuk "tidak tertangkap" tidak pernah berhasil (0 dari 6).
            if ke >= percobaan or (ke >= 2 and "tidak tertangkap" in str(e)):
                raise
            print(f"[fu] gagal ambil daftar pesanan ({type(e).__name__}: {' '.join(str(e).split())[:200]}), "
                  f"percobaan {ke}/{percobaan}")
            logs.galat(f"ambil daftar pesanan percobaan {ke}/{percobaan}", e)
            time.sleep(3)
            ke += 1


def _belum_bayar(o: dict) -> bool:
    return STATUS_BELUM_BAYAR in {s["main_order_status"] for s in o.get("order_status_module", [])}


def _waktu_buat(o: dict) -> int | None:
    """Waktu pesanan dibuat dalam detik epoch (server bisa memberi milidetik)."""
    w = str((o.get("trade_order_module") or {}).get("create_time", ""))
    if not w.isdigit():
        return None
    return int(w) // 1000 if int(w) > 1e11 else int(w)


def _catat_usia(temuan: list[tuple[int, int | None]], halaman: int, sekarang: float) -> None:
    """Bahan untuk menurunkan BATAS_USIA_JAM: seberapa tua pesanan belum bayar tertua, dan di halaman berapa
    yang terakhir ditemukan. `temuan` = (halaman, waktu dibuat) tiap pesanan belum bayar."""
    waktu = [w for _, w in temuan if w]
    jam = round((sekarang - min(waktu)) / 3600, 1) if waktu else None
    terakhir = max((h for h, _ in temuan), default=0)
    metrik.catat("usia_belum_bayar", **metrik.konteks(), jam=jam, halaman_terakhir=terakhir, halaman=halaman,
                 jumlah=len(temuan))
    if jam is not None:
        print(f"[fu] pesanan belum bayar tertua {jam} jam; yang terakhir di halaman {terakhir} dari {halaman}")


def _ambil(tab) -> tuple[str, list[dict]]:
    """Return (seller_id, daftar pesanan belum bayar). Tangkap request order/list pertama dari halaman
    (agar parameter URL ikut), lalu paginasi dengan fetch di konteks halaman."""
    tab.listen.start("api/fulfillment/order/list", method="POST")
    tab.get(ORDER_URL)
    paket = tab.listen.wait(timeout=30)
    tab.listen.stop()
    if not paket:
        if _halaman_login(tab):
            raise SesiHabis("sesi login TikTok habis (dialihkan ke halaman masuk) - klik Login pada kartu toko")
        raise RuntimeError("request order/list tidak tertangkap - cek login/cookies")

    url = paket.url
    seller_id = parse_qs(urlparse(url).query).get("seller_id", [""])[0]
    raw = paket.request.postData
    if isinstance(raw, str):
        raw = json.loads(raw)
    body = dict(raw) if isinstance(raw, dict) else dict(BODY_PENDING)

    orders, offset, terlihat, temuan = [], 0, set(), []
    for ke in range(MAKS_HALAMAN):
        body.update({"offset": offset, "count": PAGE_SIZE})
        data = _fetch_json(tab, url, body)
        if not isinstance(data, dict):
            raise RuntimeError(f"order/list gagal: respons bukan JSON objek ({_ringkas(data)})")
        if data.get("code") != 0:
            raise RuntimeError(f"order/list gagal: {_alasan(data)}")
        isi = data.get("data") or {}
        page = isi.get("main_orders") or []
        total = isi.get("total_count")
        waktu = [w for o in page if (w := _waktu_buat(o))]
        macet.detak()  # toko besar butuh puluhan halaman (>5 menit): ini kemajuan nyata, bukan macet
        print(f"[fu] order/list halaman {ke + 1}: {len(page)} pesanan, offset {offset}, total {total}")
        # Server yang mengabaikan offset mengembalikan halaman yang sama terus: tanpa ini loop tak pernah
        # selesai dan tampak seperti Chrome macet (penjaga mematikan Chrome 300 dtk, 3x per toko).
        baru = [o for o in page if o.get("main_order_id") not in terlihat]
        terlihat.update(o.get("main_order_id") for o in page)
        orders += baru
        temuan += [(ke + 1, _waktu_buat(o)) for o in baru if _belum_bayar(o)]
        if page and not baru:
            break
        offset += len(page)
        # Sejak 19 Des filter "belum bayar" di server tak lagi berlaku: daftar berisi SEMUA pesanan toko (ratusan
        # ribu), urut dari yang terbaru. Memaginasi sampai habis tampak seperti Chrome macet. Pesanan belum
        # bayar selalu baru (TikTok membatalkannya otomatis), jadi berhenti setelah melewati batas usia.
        if waktu and min(waktu) < time.time() - BATAS_USIA_JAM * 3600:
            break
        # Halaman > 1 selalu dicek: lanjut selama halaman terisi penuh / belum mencapai total / server bilang masih ada.
        if not page:
            break
        if total is not None and offset >= total and not isi.get("has_more"):
            break
        if total is None and len(page) < PAGE_SIZE and not isi.get("has_more"):
            break
    else:
        raise RuntimeError(f"order/list tidak berhenti setelah {MAKS_HALAMAN} halaman (paginasi tidak wajar)")

    _catat_usia(temuan, ke + 1, time.time())
    hasil = []
    for o in orders:
        if not _belum_bayar(o):
            continue
        hasil.append({
            "order_id": o["main_order_id"],
            "pembeli": o.get("buyer_info_module", {}).get("buyer_nickname", "?"),
            "total": o.get("price_module", {}).get("grand_total", {}).get("format_price", "?"),
            "chat_link": o.get("action_module", {}).get("buyer_im_action_link"),
        })
    return seller_id, hasil
