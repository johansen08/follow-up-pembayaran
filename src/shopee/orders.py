"""Ambil pesanan belum bayar toko Shopee yang sedang aktif (hanya membaca)."""

from __future__ import annotations

import time
from typing import Callable

from .. import logs
from . import sesi
from .config import MAKS_HALAMAN, STATUS_BELUM_BAYAR, TAB_BELUM_BAYAR, UKURAN_HALAMAN, UKURAN_KARTU

API_INDEX = "/api/v3/order/search_order_list_index"
API_KARTU = "/api/v3/order/get_order_list_card_list"


def body_index(halaman: int) -> dict:
    return {"order_list_tab": TAB_BELUM_BAYAR, "entity_type": 1,
            "pagination": {"from_page_number": 1, "page_number": halaman, "page_size": UKURAN_HALAMAN},
            "filter": {"fulfillment_type": 0, "is_drop_off": 0, "fulfillment_source": 0, "action_filter": 0}}


def format_rupiah(nilai) -> str:
    """Harga Shopee berskala 100.000: 2544600000 -> 'Rp25.446'."""
    if not isinstance(nilai, (int, float)):
        return "?"
    return "Rp" + f"{int(nilai) // 100000:,}".replace(",", ".")


def urai_kartu(kartu: dict, shop_id: str) -> tuple[dict | None, str]:
    """(pesanan, '') atau (None, alasan). Hanya pesanan berstatus belum bayar yang lolos."""
    isi = kartu.get("order_card")
    if not isinstance(isi, dict):
        return None, "bentuk kartu pesanan tidak dikenal"
    kepala = isi.get("card_header") or {}
    ext = isi.get("order_ext_info") or {}
    status = str((isi.get("status_info") or {}).get("status") or "").strip().lower()
    sn, id_angka = kepala.get("order_sn"), ext.get("order_id")
    if not sn or not id_angka:
        return None, "kartu tanpa nomor pesanan"
    if status not in STATUS_BELUM_BAYAR:
        return None, f"status '{status}' bukan belum bayar"
    info = kepala.get("buyer_info") or {}
    pembeli, id_pembeli = info.get("username") or "", info.get("user_id")
    if ext.get("buyer_user_id") and id_pembeli and ext["buyer_user_id"] != id_pembeli:
        return None, "ID pembeli di kartu tidak konsisten"
    id_pembeli = id_pembeli or ext.get("buyer_user_id")
    bisa_chat = bool(pembeli and id_pembeli) and not (isi.get("action_info") or {}).get("hide_chat_button")
    return {
        "order_id": str(sn),            # No. Pesanan: kunci log & yang ditampilkan di UI
        "id_angka": int(id_angka),
        "pembeli": pembeli or "?",
        "id_pembeli": id_pembeli,
        "shop_id": str(shop_id),
        "total": format_rupiah((isi.get("payment_info") or {}).get("total_price")),
        "chat_link": str(sn) if bisa_chat else None,
    }, ""


def _index(tab, shop_id: str, api: Callable) -> list[dict]:
    hasil: dict[int, dict] = {}
    for halaman in range(1, MAKS_HALAMAN + 1):
        data = api(tab, API_INDEX, body_index(halaman))
        daftar = data.get("index_list")
        if daftar is None:
            raise RuntimeError("daftar pesanan Shopee tidak berisi index_list")
        baru = 0
        for e in daftar:
            if str(e.get("shop_id")) != str(shop_id):
                raise RuntimeError(f"daftar pesanan milik shop_id {e.get('shop_id')}, bukan toko aktif {shop_id}")
            if e["order_id"] not in hasil:
                hasil[e["order_id"]] = e
                baru += 1
        total = (data.get("pagination") or {}).get("total") or 0
        if not baru or len(hasil) >= total:
            break
    return list(hasil.values())


def _ambil(tab, shop_id: str, api: Callable) -> list[dict]:
    index = _index(tab, shop_id, api)
    pesanan, ditolak = [], {}
    for i in range(0, len(index), UKURAN_KARTU):
        data = api(tab, API_KARTU, {"order_list_tab": TAB_BELUM_BAYAR, "need_count_down_desc": True,
                                    "order_param_list": index[i:i + UKURAN_KARTU]})
        for k in data.get("card_list") or []:
            o, alasan = urai_kartu(k, shop_id)
            if o:
                pesanan.append(o)
            else:
                ditolak[alasan] = ditolak.get(alasan, 0) + 1
    if ditolak:
        logs.log.warning("kartu pesanan Shopee dilewati: %s", ditolak)
    if index and not pesanan:  # jangan melapor "0 pesanan" bila sebenarnya format/bahasa berubah
        raise RuntimeError(f"{len(index)} pesanan belum bayar tidak bisa dibaca ({ditolak or 'kartu kosong'})")
    return list({o["order_id"]: o for o in pesanan}.values())


def ambil_pesanan_belum_bayar(tab, shop_id: str, percobaan: int = 3,
                              tunggu_captcha: Callable[[], bool] | None = None,
                              api: Callable = sesi.panggil_api, tidur: Callable = time.sleep) -> list[dict]:
    """Gangguan sesaat diulang `percobaan` kali (aman: hanya membaca). Kegagalan karena captcha
    tidak dihitung."""
    ke = 1
    while True:
        try:
            return _ambil(tab, shop_id, api)
        except Exception as e:
            if tunggu_captcha and tunggu_captcha():
                continue
            if ke >= percobaan:
                raise
            print(f"[shopee] gagal ambil daftar pesanan ({' '.join(str(e).split())[:200]}), "
                  f"percobaan {ke}/{percobaan}")
            logs.galat(f"ambil pesanan Shopee percobaan {ke}/{percobaan}", e)
            tidur(3)
            ke += 1
