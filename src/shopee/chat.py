"""Follow-up lewat minichat Shopee Seller Centre.

Alur satu pesanan (satu tab baru): tab Belum Bayar -> cari No. Pesanan -> klik ikon chat di kartu
pesanan -> minichat terbuka -> putuskan -> ketik -> Enter -> verifikasi.

Pencegahan pesan ganda / salah kirim (di atas send_log.json milik runner):
  1. Pesanan dicari lagi tepat sebelum chat dibuka. Sudah tidak Belum Bayar -> tidak dikirim.
  2. IDENTITAS dibuktikan dari jaringan, bukan tampilan: request & respons `conversation/redirection`
     harus memuat buyer_user_id pesanan dan shop_id toko aktif; riwayat harus milik percakapan itu;
     nama di header minichat harus sama dengan username pembeli.
  3. RIWAYAT harus cukup jauh ke belakang (sampai sebelum pesanan dibuat dan minimal 24 jam).
     Bila tidak, tidak dikirim.
  4. Pemeriksaan (dry-run & rekonsiliasi) memblokir request kirim di level browser.
  5. 'mencoba' dicatat sebelum mengetik; isi kotak ketik harus sama persis sebelum Enter.
  6. "Terkirim" hanya bila respons server atas request kirim memuat pembeli dan teks yang benar.

Opsi "satu tab" (performa.satu_tab_shopee, bawaan mati): tab daftar pesanan dipakai ulang antar pesanan.
Semua pemeriksaan di atas tetap berlaku. Gagal apa pun SEBELUM mengetik di tab lama diulang di tab baru.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, NamedTuple
from urllib.parse import parse_qs, urlparse

from .. import batas_pesanan, logs, macet, metrik, performa
from ..browser import kunci_tab
from ..chat import (BATAL_SEBELUM_ENTER, BELUM_KETIK, DITOLAK_TETAP, PANJANG_KUNCI, PERLU_KIRIM, SUDAH_ADA,
                    SUDAH_DIHUBUNGI, TAK_LAYAK, TERKIRIM, TIDAK_PASTI, _ringkas_error, _tutup_tab)
from ..config import PESAN_DEFAULT
from . import sesi
from .config import BATAS_RIWAYAT, BLOKIR_KIRIM, TAB_BELUM_BAYAR, URL_BELUM_BAYAR

WIB = timezone(timedelta(hours=7))
MARGIN_AWAL_HARI = 2 * 3600
JENDELA_BARU_DIKIRIM = 24 * 3600

MAKS_PAKAI_TAB = 30  # tab lama diganti setelah sekian pesanan supaya halaman tidak membengkak
_HASIL_BERSIH = (PERLU_KIRIM, SUDAH_ADA, SUDAH_DIHUBUNGI, TAK_LAYAK, TERKIRIM)  # keadaan tab diketahui

T_CARI = "api/v3/order/search_order_list_index"
T_REDIRECT = "mini/conversation/redirection"
T_RIWAYAT = "/messages?shop_id="
T_KIRIM = "mini/messages?"
SEL_INPUT = ('css:textarea[placeholder="Tulis pesan"]', "css:#shopee-chat-content-container textarea")

_JS_FOKUS = "return document.activeElement === this;"
_JS_HEADER = r"""
let e = this, d = null;
while (e && !d) { e = e.parentElement; d = e && e.querySelector('.shopee-react-dropdown'); }
return d ? (d.innerText || '').trim() : '';
"""


class Ditolak(Exception):
    """Pemeriksaan tidak lolos sebelum mengetik: aman, tidak ada yang dikirim."""


class DitolakTetap(Ditolak):
    """Ditolak dengan alasan yang akan sama pada percobaan berikutnya (tidak ada gunanya diulang)."""


class TabHilang(Exception):
    """Koneksi ke tab terputus (pendengar jaringan DrissionPage berhenti)."""


# Alasan dari periksa_percakapan yang berasal dari data pembeli, bukan dari keadaan halaman.
ALASAN_TETAP = ("nama pembeli percakapan tidak cocok", "chat dengan pembeli ini diblokir/dibatasi")


class Batas(NamedTuple):
    """Lama menunggu (detik). Tab yang dipakai ulang sudah termuat, jadi gagal cepat."""
    kolom: float
    hasil_cari: float
    kartu: float
    buka_chat: float
    riwayat: float
    kotak: float
    header: float


BATAS_BARU = Batas(30, 20, 20, 25, 25, 10, 10)
BATAS_LAMA = Batas(5, 8, 8, 10, 10, 5, 5)


# ---------------------------------------------------------------- keputusan (fungsi murni)
def _normal(teks) -> str:
    return re.sub(r"\s+", " ", str(teks or "")).strip()


def kunci_pesan(pesan: str) -> set[str]:
    """Awalan teks yang dikenali sebagai follow-up: template aktif dan template bawaan."""
    return {k for k in (_normal(t)[:PANJANG_KUNCI].casefold() for t in (pesan, PESAN_DEFAULT)) if k}


def awal_hari_pesanan(order_sn: str) -> float | None:
    """No. Pesanan Shopee diawali tanggal pesan (YYMMDD, WIB)."""
    try:
        tgl = datetime.strptime(str(order_sn)[:6], "%y%m%d").replace(tzinfo=WIB)
    except ValueError:
        return None
    return tgl.timestamp() - MARGIN_AWAL_HARI


def batas_waktu(order_sn: str, sekarang: float) -> float | None:
    """Follow-up sejak waktu ini dianggap 'baru saja'. None = tanggal pesanan tidak diketahui."""
    awal = awal_hari_pesanan(order_sn)
    return None if awal is None or awal > sekarang + 86400 else min(awal, sekarang - JENDELA_BARU_DIKIRIM)


def _waktu(m: dict) -> float:
    try:
        return float(m["created_timestamp"])
    except (KeyError, TypeError, ValueError):
        return float("inf")  # waktu tidak diketahui dianggap baru (condong tidak kirim)


def _dari_toko(m: dict, shop_id: str) -> bool:
    return str(m.get("from_shop_id")) == str(shop_id)


def _id_sumber(m: dict) -> str:
    return str((m.get("source_content") or {}).get("order_id") or "")


def cari_fu(riwayat: list[dict], pesanan: dict, pesan: str, sekarang: float) -> str | None:
    """SUDAH_ADA = follow-up untuk pesanan INI terbukti ada.
    SUDAH_DIHUBUNGI = jangan kirim: pembeli baru saja menerima follow-up, atau kartu pesanan ini sudah
    dikirim toko. None = belum pernah, boleh kirim (bila riwayat cukup)."""
    oid = str(pesanan["id_angka"])
    batas = batas_waktu(pesanan["order_id"], sekarang)
    kunci = kunci_pesan(pesan)
    dihubungi = False
    for m in riwayat:
        if not _dari_toko(m, pesanan["shop_id"]):
            continue
        isi = m.get("content") or {}
        if m.get("type") == "text":
            teks = _normal(isi.get("text")).casefold()
            if any(k in teks for k in kunci):
                if _id_sumber(m) == oid:
                    return SUDAH_ADA
                if batas is None or _waktu(m) >= batas:
                    dihubungi = True
        elif m.get("type") == "order" and str(isi.get("order_id")) == oid:
            dihubungi = True
    return SUDAH_DIHUBUNGI if dihubungi else None


def riwayat_cukup(riwayat: list[dict], pesanan: dict, sekarang: float) -> bool:
    """True bila semua pesan sejak batas waktu pasti sudah termasuk."""
    if len(riwayat) < BATAS_RIWAYAT:
        return True
    batas = batas_waktu(pesanan["order_id"], sekarang)
    return batas is not None and min(_waktu(m) for m in riwayat) < batas


def periksa_percakapan(permintaan, jawaban, pesanan: dict) -> str | None:
    """None bila respons redirection terbukti membuka percakapan pembeli pesanan ini."""
    pembeli, toko = str(pesanan["id_pembeli"]), str(pesanan["shop_id"])
    if not isinstance(permintaan, dict) or str(permintaan.get("user_id")) != pembeli \
            or str(permintaan.get("shop_id")) != toko:
        return "permintaan buka chat bukan untuk pembeli/toko pesanan ini"
    if not isinstance(jawaban, dict) or not jawaban.get("id"):
        return "respons buka chat tidak berisi percakapan"
    if str(jawaban.get("to_id")) != pembeli or str(jawaban.get("shop_id")) != toko:
        return "percakapan yang dibuka bukan milik pembeli pesanan ini"
    if jawaban.get("to_name") and jawaban["to_name"] != pesanan["pembeli"]:
        return "nama pembeli percakapan tidak cocok"
    if jawaban.get("is_blocked") or jawaban.get("msg_limited"):
        return "chat dengan pembeli ini diblokir/dibatasi"
    return None


def periksa_riwayat(riwayat, percakapan: str, pesanan: dict) -> str | None:
    if not isinstance(riwayat, list):
        return "riwayat chat tidak terbaca"
    pembeli = str(pesanan["id_pembeli"])
    for m in riwayat:
        if not isinstance(m, dict) or str(m.get("conversation_id")) != percakapan \
                or pembeli not in (str(m.get("from_id")), str(m.get("to_id"))):
            return "riwayat berisi pesan dari percakapan lain"
    return None


# ---------------------------------------------------------------- browser
class Penyadap:
    """Antrean paket jaringan satu tab; paket yang belum cocok disimpan untuk dicari lagi."""

    def __init__(self, tab, jam: Callable = None):
        self.tab, self.jam, self.simpan = tab, jam, []
        tab.listen.start([T_CARI, T_REDIRECT, T_RIWAYAT, T_KIRIM])

    def tunggu(self, cocok: Callable, batas: float):
        jam = self.jam or time.monotonic
        selesai = jam() + batas
        while True:
            for p in self.simpan:
                if cocok(p):
                    self.simpan.remove(p)
                    return p
            sisa = selesai - jam()
            if sisa <= 0:
                return None
            try:
                p = self.tab.listen.wait(timeout=min(sisa, 1.0), raise_err=False)
            except UnboundLocalError as e:  # DrissionPage: pendengar sudah berhenti karena tab/koneksi hilang
                raise TabHilang("koneksi ke tab terputus") from e
            if p:
                self.simpan.append(p)

    def bersihkan(self) -> None:
        self.simpan.clear()
        self.tab.listen.clear()


def _jawaban(paket):
    try:
        return paket.response.body
    except AttributeError:  # request gagal/diblokir: tidak ada respons
        return None


def _permintaan(paket):
    try:
        return paket.request.postData
    except AttributeError:
        return None


def _cari_input(tab, tunggu: float = 10.0):
    batas = time.monotonic() + tunggu
    while True:
        for sel in SEL_INPUT:
            try:
                el = tab.ele(sel, timeout=1)
            except KeyError:  # bug DrissionPage saat halaman berpindah ('searchId')
                continue
            if el:
                return el
        if time.monotonic() >= batas:
            return None
        time.sleep(0.3)


def _header(box) -> str:
    try:
        return box.run_js(_JS_HEADER) or ""
    except Exception:
        return ""


def _tunggu_header(box, pembeli: str, tunggu: float = 10.0) -> bool:
    batas = time.monotonic() + tunggu
    while True:
        if _header(box) == pembeli:
            return True
        if time.monotonic() >= batas:
            return False
        time.sleep(0.5)


def _kartu_pesanan(tab, pesanan: dict, tunggu: float = 20.0):
    """Tombol chat pada SATU kartu yang nomor pesanan dan pembelinya persis cocok."""
    batas = time.monotonic() + tunggu
    while True:
        try:
            cocok = []
            for kepala in tab.eles('css:[data-testid="order-card-header"]', timeout=1):
                sn = kepala.ele("css:.order-sn", timeout=0)
                nama = kepala.ele("css:.buyer-username", timeout=0)
                if sn and nama and sn.text.split()[-1:] == [pesanan["order_id"]] \
                        and nama.text.strip() == pesanan["pembeli"]:
                    cocok.append(kepala.ele('css:[data-testid="buyer-chat-action"]', timeout=0))
            if len(cocok) == 1 and cocok[0]:
                return cocok[0]
        except Exception:  # daftar sedang dirender ulang
            pass
        if time.monotonic() >= batas:
            return None
        time.sleep(0.5)


# Hanya popup tur (punya penanda langkah "1/2"), supaya tidak pernah menekan "OK" dialog lain.
_JS_TUTUP_TUR = r"""
const p = [...document.querySelectorAll('.eds-popover__content')]
  .find(e => e.offsetParent && /(^|\s)\d\s*\/\s*\d(\s|$)/.test(e.innerText) && e.querySelector('button'));
if (!p) return false;
const b = [...p.querySelectorAll('button')]
  .find(x => /^(berikutnya|ok|oke|selesai|mengerti|next|got it)$/i.test(x.innerText.trim()));
if (!b) return false;
b.click();
return true;
"""


def _tutup_tur(tab) -> None:
    for _ in range(6):
        if tab.run_js(_JS_TUTUP_TUR) is not True:
            return
        time.sleep(1.5)


def _muatan_daftar(p) -> bool:
    isi = _permintaan(p)
    return T_CARI in p.url and isinstance(isi, dict) and not isi.get("search_param")


_JS_DAFTAR_TAMPIL = "return document.querySelectorAll('[data-testid=\"order-card-header\"]').length"


def _tunggu_daftar_terender(tab, maks: float = 2.0) -> None:
    """Menunggu KEJADIAN (kartu pesanan pertama tampil), bukan jeda tetap 2 dtk. Daftar kosong tidak punya kartu,
    jadi batasnya tetap `maks`: kasus itu sama lambatnya dengan sebelumnya. Sesudah kartu tampil, 0,3 dtk
    untuk render yang tersisa."""
    batas = time.monotonic() + maks
    while time.monotonic() < batas:
        try:
            if tab.run_js(_JS_DAFTAR_TAMPIL, timeout=2):
                time.sleep(0.3)
                return
        except Exception:
            pass
        time.sleep(0.15)


def _pastikan_belum_bayar(tab, sadap: Penyadap) -> None:
    """Buktikan dari request bahwa halaman memuat tab Belum Bayar. Tampilan tidak bisa dipercaya:
    tur onboarding Seller Centre memaksa halaman ke tab 'Semua' (dan tab yang tampak aktif bisa
    berbeda dengan yang diminta). Tur diselesaikan, lalu halaman dimuat ulang."""
    for percobaan in (1, 2):
        paket = sadap.tunggu(_muatan_daftar, 30)
        if paket and _permintaan(paket).get("order_list_tab") == TAB_BELUM_BAYAR:
            _tunggu_daftar_terender(tab)  # biarkan daftar awal tampil supaya tidak menimpa hasil pencarian
            return
        if sesi.di_halaman_login(tab.url):
            raise Ditolak(sesi.PESAN_SESI_HABIS)
        if percobaan == 1:
            time.sleep(2)
            _tutup_tur(tab)
            sadap.bersihkan()
            tab.get(URL_BELUM_BAYAR)
    raise Ditolak("halaman pesanan tidak terbuka di tab Belum Bayar")


def _cari_pesanan(tab, sadap: Penyadap, pesanan: dict, sudah_dimuat: bool = False,
                  batas: Batas = BATAS_BARU, terverifikasi: bool = False) -> str | None:
    """Cari No. Pesanan di tab Belum Bayar. TAK_LAYAK bila server menyatakan sudah tidak ada.
    `sudah_dimuat` = tab dipakai ulang: tidak ada muatan awal yang ditunggu; request pencariannya
    sendiri tetap wajib berasal dari tab Belum Bayar. `terverifikasi` = tab siap: halaman sudah dirender dan
    terbukti memuat tab Belum Bayar (`_pastikan_belum_bayar`) ketika disiapkan di dalam jeda."""
    with metrik.fase("tunggu_kolom_cari"):  # halaman SPA harus selesai dirender sebelum kolom ada
        kolom = tab.ele('css:[data-testid="order-list-search-input"] input', timeout=batas.kolom)
    if not kolom:
        if sesi.di_halaman_login(tab.url):
            raise Ditolak(sesi.PESAN_SESI_HABIS)
        raise Ditolak("kolom pencarian pesanan tidak ditemukan")
    if not (sudah_dimuat or terverifikasi):
        with metrik.fase("pastikan_belum_bayar"):
            _pastikan_belum_bayar(tab, sadap)
    kolom = tab.ele('css:[data-testid="order-list-search-input"] input',
                    timeout=min(10, batas.kolom))  # bisa dirender ulang
    if not kolom:
        raise Ditolak("kolom pencarian pesanan tidak ditemukan")
    sadap.bersihkan()
    with metrik.fase("ketik_cari"):
        kolom.input(pesanan["order_id"], clear=True)
        time.sleep(0.3)
        tombol = tab.ele('css:[data-testid="order-list-search"]', timeout=5)
        if not tombol:
            raise Ditolak("tombol cari pesanan tidak ditemukan")
        tombol.click(by_js=True)

    def hasil_cari(p):
        isi = _permintaan(p)
        return T_CARI in p.url and isinstance(isi, dict) \
            and (isi.get("search_param") or {}).get("keyword") == pesanan["order_id"]

    with metrik.fase("tunggu_hasil_cari"):
        paket = sadap.tunggu(hasil_cari, batas.hasil_cari)
    # WAJIB: pencarian di tab lain juga menemukan pesanan yang sudah dibayar
    if paket and _permintaan(paket).get("order_list_tab") != TAB_BELUM_BAYAR:
        raise Ditolak("pencarian tidak berjalan di tab Belum Bayar")
    jawab = _jawaban(paket) if paket else None
    if not isinstance(jawab, dict) or jawab.get("code") != 0:
        raise Ditolak("hasil pencarian pesanan tidak diterima")
    ids = [e.get("order_id") for e in (jawab.get("data") or {}).get("index_list") or []]
    if pesanan["id_angka"] not in ids:
        return TAK_LAYAK
    return None


def _periksa(tab, sadap: Penyadap, pesanan: dict, pesan: str, sudah_dimuat: bool = False,
             terverifikasi: bool = False):
    """Return (keputusan, kotak input, id percakapan). Keputusan: PERLU_KIRIM / SUDAH_ADA /
    SUDAH_DIHUBUNGI / TAK_LAYAK. Raise Ditolak bila tidak bisa diverifikasi."""
    batas = BATAS_LAMA if sudah_dimuat else BATAS_BARU
    with metrik.fase("cari_pesanan"):
        tak_layak = _cari_pesanan(tab, sadap, pesanan, sudah_dimuat, batas, terverifikasi)
    if tak_layak:
        print("   - pesanan sudah tidak berstatus Belum Bayar, tidak dikirim")
        return TAK_LAYAK, None, None
    with metrik.fase("kartu_pesanan"):
        tombol = _kartu_pesanan(tab, pesanan, batas.kartu)
    if not tombol:
        raise Ditolak("kartu pesanan dengan nomor & pembeli yang cocok tidak ditemukan")
    sadap.bersihkan()
    tombol.click(by_js=True)

    pembeli = str(pesanan["id_pembeli"])
    with metrik.fase("buka_minichat"):
        paket = sadap.tunggu(lambda p: T_REDIRECT in p.url and isinstance(_permintaan(p), dict)
                             and str(_permintaan(p).get("user_id")) == pembeli, batas.buka_chat)
    if not paket:
        raise Ditolak("minichat tidak merespons klik tombol chat")
    jawab = _jawaban(paket)
    alasan = periksa_percakapan(_permintaan(paket), jawab, pesanan)
    if alasan:
        raise (DitolakTetap if alasan in ALASAN_TETAP else Ditolak)(alasan)
    percakapan = str(jawab["id"])

    def riwayat_ini(p):
        alamat = urlparse(p.url)
        q = parse_qs(alamat.query)
        return alamat.path.endswith(f"/mini/conversations/{percakapan}/messages") \
            and q.get("shop_id") == [str(pesanan["shop_id"])] and q.get("offset") == ["0"]

    with metrik.fase("tunggu_riwayat"):
        paket = sadap.tunggu(riwayat_ini, batas.riwayat)
    if not paket:
        raise Ditolak("riwayat chat tidak termuat")
    riwayat = _jawaban(paket)
    alasan = periksa_riwayat(riwayat, percakapan, pesanan)
    if alasan:
        raise Ditolak(alasan)

    with metrik.fase("cari_input"):
        box = _cari_input(tab, batas.kotak)
    if not box:
        _diagnosa_kotak(tab, pesanan)
        raise Ditolak("kotak input chat tidak ditemukan")
    with metrik.fase("tunggu_header"):
        header_cocok = _tunggu_header(box, pesanan["pembeli"], batas.header)
    if not header_cocok:
        raise Ditolak("nama di header minichat bukan pembeli pesanan ini")

    sekarang = time.time()
    keputusan = cari_fu(riwayat, pesanan, pesan, sekarang)
    if keputusan:
        return keputusan, box, percakapan
    if not riwayat_cukup(riwayat, pesanan, sekarang):
        raise Ditolak("riwayat chat terlalu panjang, tidak bisa memastikan pesan belum pernah dikirim")
    return PERLU_KIRIM, box, percakapan


def _diagnosa_kotak(tab, pesanan: dict) -> None:
    """Penyebab kotak chat tidak muncul belum diketahui: simpan URL + tangkapan layar di data/log (lokal saja,
    ikut terhapus seperti log harian). Kegagalan di sini tidak boleh mengubah hasil pesanan."""
    try:
        folder = logs.LOG_DIR / "diagnostik"
        nama = f"kotak-chat-{pesanan['order_id']}-{time.strftime('%Y%m%d-%H%M%S')}.jpg"
        folder.mkdir(parents=True, exist_ok=True)
        logs.log.warning("kotak chat tidak ditemukan: pesanan %s, url %s, gambar %s", pesanan["order_id"],
                         tab.url, folder / nama)
        tab.get_screenshot(path=str(folder), name=nama)
    except Exception as e:
        logs.galat("diagnostik kotak chat", e)


def _buka(browser, hanya_baca: bool):
    with metrik.fase("tab_baru"):
        tab = sesi.tab_baru(browser, BLOKIR_KIRIM if hanya_baca else None)
    try:
        with metrik.fase("muat_daftar_pesanan"):
            sadap = Penyadap(tab)
            tab.get(URL_BELUM_BAYAR)
    except Exception:
        with kunci_tab(browser):
            tab.close()
        raise
    return tab, sadap


class TabKerja:
    """Satu tab daftar pesanan beserta penyadapnya."""

    def __init__(self, tab, sadap: Penyadap, hanya_baca: bool):
        self.tab, self.sadap, self.hanya_baca = tab, sadap, hanya_baca
        self.dipakai, self.pembeli = 0, None
        self.terverifikasi, self.dimuat_pada = False, 0.0

    def cocok(self, pesanan: dict, hanya_baca: bool) -> bool:
        # Mode harus sama: tab baca (kirim diblokir) tidak boleh tertukar dengan tab kirim.
        # Pembeli yang sama berturut-turut: minichat-nya sudah terbuka dan tidak memuat ulang riwayat.
        return self.hanya_baca == hanya_baca and self.dipakai < MAKS_PAKAI_TAB \
            and self.pembeli != pesanan["id_pembeli"]


_ram_ditunda = False


def ram_cukup() -> bool:
    """Pengaman opsi satu tab: RAM bebas harus cukup. Tidak terbaca dianggap tidak cukup."""
    global _ram_ditunda
    minimal = performa.satu_tab_ram_min_mb()
    if minimal <= 0:
        return True
    ada = performa.ram_tersedia_mb()
    cukup = ada is not None and ada >= minimal
    if not cukup:
        metrik.tandai(satu_tab_ditunda_ram=ada)
    if not cukup and not _ram_ditunda:  # hanya saat keadaan berubah, supaya log tidak penuh
        _ram_ditunda = True
        print(f"   - satu tab ditunda: RAM bebas {ada} MB < {minimal:g} MB, pakai tab baru")
    elif cukup and _ram_ditunda:
        _ram_ditunda = False
        print(f"   - satu tab dipakai lagi: RAM bebas {ada} MB")
    return cukup


def lupakan_tab(browser) -> None:
    """Dipanggil sebelum Chrome ditutup: tab simpanan tidak boleh terbawa ke sesi berikutnya."""
    browser._tab_daftar = None
    browser._tab_siap = None


# Keadaan halaman daftar pesanan: kolom/tombol cari ada, tidak tertutup popup. Hasilnya JSON.
_JS_KESEHATAN = r"""
const tampil = e => e.offsetParent !== null;
return JSON.stringify({
  vis: document.visibilityState,
  kolom: [...document.querySelectorAll('[data-testid="order-list-search-input"] input')].filter(tampil).length,
  tombol: [...document.querySelectorAll('[data-testid="order-list-search"]')].filter(tampil).length,
  popup: [...document.querySelectorAll('.eds-modal__content,.eds-popover__content')].filter(tampil)
    .slice(0, 3).map(e => ({kelas: e.className.toString().slice(0, 40), panjang: (e.innerText || '').length,
                            awal: (e.innerText || '').trim().slice(0, 30)}))
});
"""


def _kesehatan(tab) -> dict:
    try:
        d = json.loads(tab.run_js(_JS_KESEHATAN, timeout=3))
    except Exception as e:
        return {"galat": _ringkas_error(e)}
    return d if isinstance(d, dict) else {"galat": "bentuk tidak dikenal"}


def _tab_sehat(tab) -> str | None:
    """Alasan tab lama tidak boleh dipakai, atau None bila sehat. Murah (satu panggilan, maks. 3 dtk)."""
    d = _kesehatan(tab)
    if d.get("galat"):
        return f"tab tidak merespons ({d['galat']})"
    if d.get("vis") != "visible":
        return f"tab tidak terlihat ({d.get('vis')})"
    if not d.get("kolom") or not d.get("tombol"):
        return "kolom/tombol cari tidak tampil"
    if d.get("popup"):
        return "ada popup di atas halaman"
    return None


def _diagnosis(kerja: TabKerja) -> dict:
    """Keadaan tab lama saat gagal, untuk metrik. Tidak memuat nama pembeli; teks popup dipotong 30 karakter."""
    d = _kesehatan(kerja.tab)
    try:
        d["jalur"] = urlparse(kerja.tab.url or "").path[:60]
    except Exception:
        pass
    d.update(pakai_ke=kerja.dipakai, ram_mb=performa.ram_tersedia_mb())
    return d


def siapkan_tab(browser, berikutnya: dict | None, hanya_baca: bool) -> None:
    """Dipanggil runner di dalam jeda: muat tab daftar pesanan lebih dulu untuk pesanan berikutnya.
    Tab ini dipakai SEKALI (tanpa keadaan yang terbawa) lalu ditutup. Gagal = diam-diam dilewati; pesanan
    berikutnya membuka tab sendiri seperti biasa."""
    if not performa.tab_siap_shopee():
        return
    if not ram_cukup():
        metrik.tab_siap_dilewati("ram", ram_mb=performa.ram_tersedia_mb())
        return
    _buang_tab_siap(browser)
    try:
        mulai = time.monotonic()
        kerja = TabKerja(*_buka(browser, hanya_baca), hanya_baca)
        browser._tab_siap = kerja
        # Yang paling lama ada SESUDAH halaman terbuka: SPA merender kolom cari (~10 dtk). Selesaikan di sini.
        if not kerja.tab.ele('css:[data-testid="order-list-search-input"] input', timeout=BATAS_BARU.kolom):
            raise Ditolak("kolom pencarian pesanan tidak muncul")
        _pastikan_belum_bayar(kerja.tab, kerja.sadap)
        kerja.terverifikasi, kerja.dimuat_pada = True, time.monotonic()
        metrik.catat("tab_siap", hanya_baca=hanya_baca, detik=round(time.monotonic() - mulai, 2))
    except Exception as e:
        _buang_tab_siap(browser)  # setengah siap = tidak dipakai; pesanan berikutnya membuka tab sendiri
        metrik.tab_siap_dilewati("gagal", error=_ringkas_error(e))
        logs.galat("menyiapkan tab Shopee di jeda", e)


def _buang_tab_siap(browser) -> None:
    siap = getattr(browser, "_tab_siap", None)
    browser._tab_siap = None
    if siap:
        _tutup_tab(siap.tab, None)


def _ambil_tab_siap(browser, hanya_baca: bool) -> TabKerja | None:
    siap = getattr(browser, "_tab_siap", None)
    if not siap:
        return None
    browser._tab_siap = None
    if siap.hanya_baca != hanya_baca or not siap.terverifikasi:  # mode tidak boleh tertukar
        _tutup_tab(siap.tab, None)
        return None
    metrik.tandai(tab_siap=True, umur_tab_siap=round(time.monotonic() - siap.dimuat_pada, 1))
    return siap


def _ambil_tab(browser, pesanan: dict, hanya_baca: bool, satu_tab: bool) -> TabKerja:
    simpanan = getattr(browser, "_tab_daftar", None)
    if simpanan:
        browser._tab_daftar = None  # dikembalikan oleh _lepas_tab hanya bila hasilnya bersih
        if satu_tab and simpanan.cocok(pesanan, hanya_baca):
            alasan = _tab_sehat(simpanan.tab)
            if not alasan:
                metrik.tandai(tab_dipakai_ulang=True)
                return simpanan
            _tab_lama_gagal(alasan, simpanan)  # diganti sebelum dipakai: murah, tidak menunggu batas waktu
        _tutup_tab(simpanan.tab, None)
        _buang_tab_siap(browser)
    kerja = _ambil_tab_siap(browser, hanya_baca) or TabKerja(*_buka(browser, hanya_baca), hanya_baca)
    batas_pesanan.pakai(kerja.tab)
    return kerja


def _lepas_tab(browser, kerja: TabKerja, pesanan: dict, simpan: bool,
               sebelum_tutup: Callable[[], object] | None) -> None:
    if not simpan:
        _tutup_tab(kerja.tab, sebelum_tutup)
        return
    try:
        if sebelum_tutup:  # menunggu captcha, sama seperti sebelum menutup tab
            sebelum_tutup()
    except Exception:
        _tutup_tab(kerja.tab, None)
        return
    kerja.dipakai += 1
    kerja.pembeli = pesanan["id_pembeli"]
    browser._tab_daftar = kerja


def _tab_lama_gagal(alasan: str, kerja: TabKerja | None = None) -> None:
    print(f"   ! gagal di tab lama ({alasan}), diulang di tab baru")
    metrik.tandai(gagal_tab_lama=alasan)
    if kerja:
        metrik.tandai(diag_tab_lama=_diagnosis(kerja))


def periksa_lewat_ui(browser, pesanan: dict, pesan: str, percobaan: int = 2,
                     sebelum_tutup: Callable[[], object] | None = None, pakai_ulang: bool = True) -> str:
    """Hanya membaca: request kirim diblokir di level browser, tidak mengetik, tidak menulis log."""
    satu_tab = pakai_ulang and performa.satu_tab_shopee() and ram_cukup()
    ke = 1
    while ke <= percobaan:
        kerja, lama, simpan = None, False, False
        try:
            kerja = _ambil_tab(browser, pesanan, True, satu_tab)
            lama = kerja.dipakai > 0
            hasil = _periksa(kerja.tab, kerja.sadap, pesanan, pesan.strip(), sudah_dimuat=lama,
                             terverifikasi=kerja.terverifikasi)[0]
            simpan = satu_tab and hasil in _HASIL_BERSIH and ram_cukup()  # RAM bisa turun selama pesanan ini
            return hasil
        except Ditolak as e:
            if batas_pesanan.lewat():
                return BELUM_KETIK
            if lama:
                _tab_lama_gagal(str(e), kerja)
                continue
            print(f"   ! {e}")
            metrik.tandai(alasan_gagal=str(e), percobaan=ke)
            return DITOLAK_TETAP if isinstance(e, DitolakTetap) else BELUM_KETIK
        except Exception as e:
            if batas_pesanan.lewat():  # tab ditutup penjaga: jangan diulang
                return BELUM_KETIK
            if lama:
                _tab_lama_gagal(_ringkas_error(e), kerja)
                continue
            metrik.tandai(error=_ringkas_error(e), percobaan=ke)
            print(f"   ! error browser saat cek chat ({_ringkas_error(e)}), percobaan {ke}/{percobaan}")
            logs.galat(f"cek chat Shopee {pesanan['order_id']} percobaan {ke}/{percobaan}", e)
            ke += 1
        finally:
            if kerja:
                _lepas_tab(browser, kerja, pesanan, simpan, sebelum_tutup)
    return BELUM_KETIK


def kirim_lewat_ui(browser, pesanan: dict, pesan: str, sebelum_ketik: Callable[[], None],
                   percobaan: int = 2, sebelum_tutup: Callable[[], object] | None = None) -> str:
    """Error teknis sebelum mengetik diulang (aman) lalu BELUM_KETIK; setelah mengetik -> TIDAK_PASTI
    dan tidak pernah dikirim ulang otomatis. Bila Enter sudah ditekan tetapi respons server tidak
    tertangkap, chat dibuka lagi HANYA UNTUK DIBACA: TERKIRIM bila pesan untuk pesanan ini terbukti ada."""
    dicatat, ditekan = [], []
    hasil = _coba_kirim(browser, pesanan, pesan, sebelum_ketik, dicatat, ditekan, percobaan, sebelum_tutup)
    if hasil == TIDAK_PASTI and ditekan:
        print("   - memastikan lewat riwayat chat (hanya membaca)")
        metrik.tandai(konfirmasi_riwayat=True)
        time.sleep(3)
        if periksa_lewat_ui(browser, pesanan, pesan, percobaan=1, sebelum_tutup=sebelum_tutup,
                            pakai_ulang=False) == SUDAH_ADA:
            return TERKIRIM
    return hasil


def _coba_kirim(browser, pesanan: dict, pesan: str, sebelum_ketik: Callable[[], None], dicatat: list,
                ditekan: list, percobaan: int, sebelum_tutup: Callable[[], object] | None) -> str:
    def tandai():
        sebelum_ketik()
        dicatat.append(1)

    satu_tab = performa.satu_tab_shopee() and ram_cukup()
    ke = 1
    while ke <= percobaan:
        kerja, lama, simpan = None, False, False
        try:
            kerja = _ambil_tab(browser, pesanan, False, satu_tab)
            lama = kerja.dipakai > 0
            hasil = _kirim(kerja.tab, kerja.sadap, pesanan, pesan.strip(), tandai, ditekan, sudah_dimuat=lama,
                           terverifikasi=kerja.terverifikasi)
            if lama and hasil == BELUM_KETIK and not dicatat and not batas_pesanan.lewat():
                _tab_lama_gagal("kotak chat tidak siap", kerja)
                continue
            simpan = satu_tab and hasil in _HASIL_BERSIH and ram_cukup()  # RAM bisa turun selama pesanan ini
            return hasil
        except Ditolak as e:
            if not dicatat and batas_pesanan.lewat():
                return BELUM_KETIK
            if lama and not dicatat:
                _tab_lama_gagal(str(e), kerja)
                continue
            print(f"   ! {e}, tidak dikirim")
            metrik.tandai(alasan_gagal=str(e), percobaan=ke)
            if dicatat:
                return TIDAK_PASTI if ditekan else BATAL_SEBELUM_ENTER
            return DITOLAK_TETAP if isinstance(e, DitolakTetap) else BELUM_KETIK
        except Exception as e:
            if not dicatat and batas_pesanan.lewat():  # tab ditutup penjaga sebelum mengetik: aman, jangan diulang
                return BELUM_KETIK
            if lama and not dicatat:
                _tab_lama_gagal(_ringkas_error(e), kerja)
                continue
            metrik.tandai(error=_ringkas_error(e), percobaan=ke, sudah_mengetik=bool(dicatat))
            print(f"   ! error browser saat kirim ({_ringkas_error(e)})")
            logs.galat(f"kirim Shopee {pesanan['order_id']} percobaan {ke}/{percobaan} "
                       f"(sudah mengetik: {bool(dicatat)})", e)
            if dicatat:  # hanya Enter yang mengirim: bila belum ditekan, pesan pasti belum terkirim
                return TIDAK_PASTI if ditekan else BATAL_SEBELUM_ENTER
            print(f"   percobaan {ke}/{percobaan}")
            ke += 1
        finally:
            if kerja:
                _lepas_tab(browser, kerja, pesanan, simpan, sebelum_tutup)
    return BELUM_KETIK


def _siap_diketik(box) -> bool:
    for _ in range(10):
        try:
            box.click()  # hanya memfokuskan, tidak mengirim
            return True
        except Exception as e:
            print(f"   ! kotak input belum bisa diklik ({' '.join(str(e).split())[:60]}), coba lagi")
            time.sleep(0.5)
    return False


def _berfokus(box) -> bool:
    """Enter masuk ke elemen yang berfokus, jadi harus terbukti kotak chat ini."""
    try:
        return box.run_js(_JS_FOKUS) is True
    except Exception:
        return False


def _kosongkan(box) -> None:
    try:
        box.clear()
    except Exception:
        pass


def _kirim(tab, sadap: Penyadap, pesanan: dict, pesan: str, sebelum_ketik: Callable[[], None],
           ditekan: list, sudah_dimuat: bool = False, terverifikasi: bool = False) -> str:
    keputusan, box, percakapan = _periksa(tab, sadap, pesanan, pesan, sudah_dimuat, terverifikasi)
    if keputusan != PERLU_KIRIM:
        return keputusan
    try:
        tab.set.activate()  # tab di latar bisa belum punya layout
    except Exception:
        pass
    with metrik.fase("siap_diketik"):
        siap = _siap_diketik(box)
    if not siap:
        print("   ! kotak input chat tidak bisa diklik, tidak dikirim (aman dicoba lagi)")
        return BELUM_KETIK
    if _header(box) != pesanan["pembeli"]:
        print("   ! minichat berpindah percakapan, tidak dikirim")
        return BELUM_KETIK

    sadap.bersihkan()
    if not batas_pesanan.titik_tanpa_balik():  # melewati batas waktu: tab sedang ditutup penjaga
        return BELUM_KETIK
    sebelum_ketik()  # titik tanpa jalan kembali: mulai dari sini pesanan dianggap sudah dicoba
    with metrik.fase("ketik"):
        box.input(pesan, clear=True)
        time.sleep(0.5)
        sesuai = _normal(box.value) == _normal(pesan) and _header(box) == pesanan["pembeli"] and _berfokus(box)
        if sesuai:
            ditekan.append(1)
            tab.actions.key_down("ENTER").key_up("ENTER")
            macet.detak()  # sudah terkirim: jangan biarkan penjaga mematikan Chrome di tengah verifikasi
    if not sesuai:
        _kosongkan(box)
        print("   ! isi kotak ketik / fokus / percakapan tidak sesuai, Enter TIDAK ditekan")
        metrik.tandai(alasan_gagal="isi kotak/fokus/percakapan tidak sesuai sebelum Enter")
        return BATAL_SEBELUM_ENTER
    with metrik.fase("verifikasi_kirim"):
        return verifikasi_kirim(sadap, pesanan, percakapan, pesan, bisa_dipastikan=ditekan)


def verifikasi_kirim(sadap: Penyadap, pesanan: dict, percakapan: str, pesan: str, batas: float = 30.0,
                     bisa_dipastikan: list | None = None) -> str:
    """TERKIRIM hanya bila server menjawab request kirim TEKS kita dengan pembeli yang benar.
    (Shopee mengirim kartu pesanan lebih dulu sebagai request terpisah; itu bukan bukti.)"""
    pembeli = str(pesanan["id_pembeli"])
    jam = sadap.jam or time.monotonic
    selesai = jam() + batas
    while True:
        paket = sadap.tunggu(lambda p: T_KIRIM in p.url and getattr(p, "method", "") == "POST",
                             max(0.0, selesai - jam()))
        if not paket:
            print("   ! respons pengiriman tidak diterima")
            return TIDAK_PASTI
        isi = _permintaan(paket)
        if not isinstance(isi, dict):
            continue
        if str(isi.get("to_id")) != pembeli:
            logs.log.error("PERIKSA SEGERA: pesan untuk pesanan %s terkirim ke user_id lain", pesanan["order_id"])
            print("   !! PERIKSA SEGERA: request kirim menuju pembeli lain")
            if bisa_dipastikan is not None:
                bisa_dipastikan.clear()  # harus dicek manusia, jangan "diluluskan" lewat riwayat
            return TIDAK_PASTI
        if isi.get("type") != "text":
            continue
        jawab = _jawaban(paket)
        if str(isi.get("conversation_id")) == percakapan \
                and _normal((isi.get("content") or {}).get("text")) == _normal(pesan) \
                and isinstance(jawab, dict) and jawab.get("id") and str(jawab.get("to_id")) == pembeli \
                and jawab.get("type") == "text":
            return TERKIRIM
        print(f"   ! server tidak mengonfirmasi pesan: {str(jawab)[:150]}")
        return TIDAK_PASTI
