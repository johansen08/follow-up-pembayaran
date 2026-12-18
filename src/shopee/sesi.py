"""Chrome & sesi Shopee Seller Centre: buka profil akun, pulihkan login, pindah sub toko.

Profil dan port dipakai bersama project balas-ulasan-otomatis, jadi sebelum membuka Chrome selalu
diperiksa bahwa profil itu sedang tidak dipakai. Chrome milik program lain tidak pernah diambil
alih maupun dimatikan. Bot tidak pernah mengetik username, sandi, atau OTP.
"""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

from DrissionPage import Chromium

from .. import jendela
from ..browser import kunci_tab, opsi_browser
from .config import BASE_URL, URL_PORTAL_TOKO
from .toko import TokoShopee

_PENANDA_URL_LOGIN = ("/account/signin", "/account/login", "/buyer/login", "/signin", "/login", "accountchooser")
PESAN_SESI_HABIS = "Sesi Shopee habis, klik Login pada kartu toko"
PERCOBAAN_PINDAH_TOKO = 3


def port_terpakai(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def profil_terkunci(profile_dir: Path) -> bool:
    """True bila ada Chrome yang sedang membuka profil ini (berkas 'lockfile' dikunci)."""
    lock = Path(profile_dir) / "lockfile"
    if not lock.exists():
        return False
    try:
        with open(lock, "r+b"):
            return False
    except OSError:
        return True


# 18 Des: sesudah Kimmioshop menutup Chrome akun2, profil itu masih terkunci sekitar 40 dtk; batas 20 dtk membuat
# dua toko berikutnya (lollysweet, Topikece) gagal dibuka dan terlewat satu run penuh.
BATAS_TUNGGU_BEBAS = 60.0  # detik


def pastikan_bebas(toko: TokoShopee, batas: float = BATAS_TUNGGU_BEBAS, tidur=time.sleep,
                   jam=time.monotonic) -> None:
    """Chrome yang baru ditutup (mis. sub toko sebelumnya, satu akun) bisa masih menahan 'lockfile'
    profil beberapa detik setelah port debug-nya lepas; beri waktu sebelum menyimpulkan dipakai program lain."""
    akhir = jam() + batas
    while port_terpakai(toko.port) or profil_terkunci(toko.profile_dir):
        if jam() >= akhir:
            raise RuntimeError(f"Chrome akun Shopee '{toko.akun}' sedang dipakai program lain (mis. balas ulasan). "
                               "Tutup program itu dulu.")
        tidur(0.5)


def siapkan_tab(tab) -> None:
    # Seller Centre memasang beforeunload ("Leave site?"); tanpa ini navigasi bisa macet.
    tab.set.auto_handle_alert(on_off=True, accept=True)


def buka_chrome(toko: TokoShopee) -> Chromium:
    """Chrome bot untuk profil akun, langsung disembunyikan di luar layar."""
    pastikan_bebas(toko)
    co = jendela.siapkan_opsi(opsi_browser(toko.profile_dir).set_local_port(toko.port))
    fokus_user = jendela.jendela_aktif()
    browser = Chromium(co)
    try:
        tab = browser.latest_tab
        jendela.sembunyikan(browser, tab)
        jendela.kembalikan_fokus(browser, fokus_user)
        siapkan_tab(tab)
    except Exception:
        tutup_chrome(browser)
        raise
    return browser


def tutup_chrome(browser) -> None:
    """quit() biasa kadang menyisakan Chrome yang menahan profil; force mematikan sisanya."""
    browser.quit(timeout=5, force=True)


def di_halaman_login(url: str) -> bool:
    jalur = (url or "").lower().split("?")[0]
    return any(p in jalur for p in _PENANDA_URL_LOGIN)


def _url(tab) -> str:
    try:
        return tab.url or ""
    except Exception:  # halaman sedang berpindah
        return ""


# Dengan label: hanya akun berlabel itu. Tanpa label: hanya bila pilihannya persis satu.
_JS_PILIH_AKUN = r"""
const label = (arguments[0] || "").trim().toLowerCase();
const semua = [...document.querySelectorAll("body *")].filter(e => e.offsetParent !== null && !e.firstElementChild);
const teks = e => (e.innerText || "").trim();
const akun = semua.filter(e => label ? teks(e).toLowerCase() === label : /^[^\s:]+:[^\s]+$/.test(teks(e)));
if (!akun.length || (!label && akun.length > 1)) return false;
akun[0].click();
return true;
"""


def pulihkan_login(tab, label_akun: str, tidur=time.sleep) -> bool:
    """Dari halaman login, masuk lewat akun yang SUDAH tersimpan di browser ini
    ('Log In dengan Akun Utama/Sub Akun' -> 'Pilih Akun'), tanpa mengetik apa pun."""
    try:
        if "accountchooser" not in _url(tab).lower():
            tombol = tab.ele('xpath://*[contains(normalize-space(.), "Akun Utama/Sub Akun")]'
                             '[not(.//*[contains(normalize-space(.), "Akun Utama/Sub Akun")])]', timeout=6)
            if not tombol:
                return False
            tombol.click(by_js=True)
            tidur(3)
        for _ in range(20):
            tidur(0.4)
            if tab.run_js(_JS_PILIH_AKUN, label_akun):
                break
        else:
            return False
        for _ in range(60):
            tidur(0.5)
            if not di_halaman_login(_url(tab)):
                return True
    except Exception as e:
        print(f"[shopee] pemulihan login otomatis gagal: {type(e).__name__}")
    return False


def buka_halaman(tab, url: str, toko: TokoShopee, tidur=time.sleep) -> None:
    """Muat `url`; bila dialihkan ke login, tunggu SSO lalu coba pulihkan. RuntimeError bila tetap login."""
    for percobaan in range(3):
        tab.get(url)
        tidur(1.5)
        for _ in range(8):  # SSO Shopee kerap mampir sebentar di halaman login
            if not di_halaman_login(_url(tab)):
                break
            tidur(0.5)
        if not di_halaman_login(_url(tab)):
            return
        if percobaan < 2:
            pulihkan_login(tab, toko.label_login, tidur)
    raise RuntimeError(PESAN_SESI_HABIS)


_JS_FETCH = """
return fetch(arguments[0], {method: arguments[1], credentials: 'include',
  headers: {'accept': 'application/json, text/plain, */*', 'content-type': 'application/json;charset=UTF-8'},
  body: arguments[2] || undefined}).then(async r => JSON.stringify({http: r.status, teks: await r.text()}));
"""


def panggil_api(tab, path: str, body: dict | None = None) -> dict:
    """fetch() di konteks halaman Seller Centre (cookie & tanda tangan anti-bot ikut otomatis).
    Hanya dipakai untuk MEMBACA data; pengiriman chat selalu lewat UI."""
    cds = next((c.get("value") for c in tab.cookies(all_info=True) if c.get("name") == "SPC_CDS"), None)
    if not cds:
        raise RuntimeError(f"cookie SPC_CDS tidak ada. {PESAN_SESI_HABIS}")
    url = f"{BASE_URL}{path}?SPC_CDS={cds}&SPC_CDS_VER=2"
    mentah = tab.run_js(_JS_FETCH, url, "GET" if body is None else "POST",
                        "" if body is None else json.dumps(body), timeout=30)
    try:
        hasil = json.loads(mentah)
        kode_http, teks = hasil["http"], hasil["teks"]
        data = json.loads(teks) if kode_http == 200 else None
    except (TypeError, ValueError, KeyError):
        raise RuntimeError(f"{path} gagal: respons tidak dikenali ({str(mentah)[:200]})")
    if kode_http != 200:
        raise RuntimeError(f"{path} gagal: HTTP {kode_http} {teks[:200]}")
    if not isinstance(data, dict) or data.get("code") != 0:
        raise RuntimeError(f"{path} gagal: {json.dumps(data, ensure_ascii=False)[:300]}")
    return data.get("data") or {}


def _normal(teks: str) -> str:
    return " ".join((teks or "").split()).casefold()


def info_toko_aktif(tab) -> dict:
    return panggil_api(tab, "/api/selleraccount/shop_info/")


def masuk_toko(tab, toko: TokoShopee, tidur=time.sleep, jam=time.monotonic) -> str:
    """Jadikan `toko` sebagai sub toko aktif dan kembalikan shop_id-nya. Toko aktif selalu
    DIBUKTIKAN dari API shop_info (nama harus sama dengan konfigurasi), bukan dari tampilan."""
    target = _normal(toko.nama)
    terakhir = None
    for percobaan in range(1, PERCOBAAN_PINDAH_TOKO + 1):
        buka_halaman(tab, URL_PORTAL_TOKO, toko, tidur)
        tombol = tab.ele(f'xpath://*[normalize-space(text())="{toko.username}"]'
                         '/ancestor::tr[1]//button[.//span[normalize-space(text())="Detail"]]', timeout=10)
        if tombol:
            tombol.click(by_js=True)
            batas = jam() + 20
            while jam() < batas:
                tidur(0.5)
                try:
                    info = info_toko_aktif(tab)
                except Exception:  # halaman sedang berpindah
                    continue
                terakhir = info.get("name")
                if _normal(terakhir) == target and info.get("shop_id"):
                    print(f"[shopee] masuk toko {terakhir} (shop_id {info['shop_id']})")
                    return str(info["shop_id"])
        print(f"[shopee] belum berhasil masuk toko {toko.username} ({percobaan}/{PERCOBAAN_PINDAH_TOKO})")
    raise RuntimeError(f"Gagal masuk toko '{toko.nama}' (toko aktif: {terakhir or 'tidak diketahui'}). "
                       "Cek nama & username toko di config.json")


def tab_baru(browser, blokir: list[str] | None = None):
    """Tab kosong yang siap pakai. `blokir` dipasang SEBELUM halaman apa pun dimuat."""
    with kunci_tab(browser):
        tab = browser.new_tab()
    try:
        siapkan_tab(tab)
        if blokir:
            tab.set.blocked_urls(blokir)
    except Exception:
        with kunci_tab(browser):
            tab.close()
        raise  # tanpa pemblokiran, tab tidak boleh dipakai
    return tab
