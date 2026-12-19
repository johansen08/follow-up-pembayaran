"""Ambil pesanan belum bayar dari halaman pesanan TikTok Seller."""

from __future__ import annotations

import json
import time
from typing import Callable
from urllib.parse import parse_qs, urlparse

from . import logs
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
_FETCH_JS = (
    "const ac=new AbortController();const t=setTimeout(()=>ac.abort()," + str(BATAS_FETCH_MS) + ");"
    "return fetch(arguments[0],{method:'POST',credentials:'include',signal:ac.signal,"
    "headers:{'content-type':'application/json','x-tt-oec-region':'ID'},"
    "body:arguments[1]}).then(r=>r.json()).finally(()=>clearTimeout(t))"
)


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

    orders, offset = [], 0
    while True:
        body.update({"offset": offset, "count": PAGE_SIZE})
        data = tab.run_js(_FETCH_JS, url, json.dumps(body), timeout=BATAS_FETCH_MS / 1000 + 15)
        if not isinstance(data, dict):
            raise RuntimeError(f"order/list gagal: respons bukan JSON objek ({_ringkas(data)})")
        if data.get("code") != 0:
            raise RuntimeError(f"order/list gagal: {_alasan(data)}")
        isi = data.get("data") or {}
        page = isi.get("main_orders") or []
        orders += page
        offset += len(page)
        total = isi.get("total_count")
        # Halaman > 1 selalu dicek: lanjut selama halaman terisi penuh / belum mencapai total / server bilang masih ada.
        if not page:
            break
        if total is not None and offset >= total and not isi.get("has_more"):
            break
        if total is None and len(page) < PAGE_SIZE and not isi.get("has_more"):
            break

    hasil = []
    for o in orders:
        status = {s["main_order_status"] for s in o.get("order_status_module", [])}
        if STATUS_BELUM_BAYAR not in status:
            continue
        hasil.append({
            "order_id": o["main_order_id"],
            "pembeli": o.get("buyer_info_module", {}).get("buyer_nickname", "?"),
            "total": o.get("price_module", {}).get("grand_total", {}).get("format_price", "?"),
            "chat_link": o.get("action_module", {}).get("buyer_im_action_link"),
        })
    return seller_id, hasil
