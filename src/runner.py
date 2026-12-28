"""Menjalankan FU untuk satu toko."""

from __future__ import annotations

import msvcrt
import os
import random
import threading
import time
from contextlib import contextmanager
from typing import Callable

from DrissionPage import Chromium

from . import batas_pesanan, chat, jendela, logs, metrik, performa
from .browser import buka_chromium, opsi_browser, tunggu_port_bebas
from .captcha import PESAN_MENYERAH, Pemantau
from .config import BASE_URL, JEDA_MAX, JEDA_MIN, NAMA_MARKETPLACE
from .macet import Macet, PenjagaMacet
from .orders import ambil_pesanan_belum_bayar
from .send_log import LogKirim
from .stores import Toko, baca_cookies, periksa_identitas


@contextmanager
def _kunci(toko: Toko):
    """Satu proses per toko: cegah dua instans jalan bersamaan (bisa kirim ganda).
    Yang mengunci adalah kunci berkas milik OS, bukan keberadaan run.lock: Windows melepasnya sendiri
    bila program mati/ditutup paksa, jadi sisa run.lock tidak memblokir run berikutnya."""
    fd = os.open(toko.lock_file, os.O_CREAT | os.O_RDWR)
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        os.close(fd)
        raise RuntimeError(f"{toko.lock_file} terkunci: program lain sedang jalan untuk toko ini. "
                           "Tutup program itu dulu.")
    try:
        yield
    finally:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)  # posisi berkas tetap 0, sama dengan saat mengunci
        os.close(fd)
        try:
            toko.lock_file.unlink(missing_ok=True)
        except OSError:  # keburu dibuka proses lain; berkas sisa tidak berbahaya
            pass


def _buka_browser(toko: Toko) -> Chromium:
    # Profil Chrome terpisah per toko supaya sesi/cookie toko lain tidak tercampur.
    co = jendela.siapkan_opsi(opsi_browser(toko.profile_dir))
    fokus_user = jendela.jendela_aktif()
    browser = buka_chromium(co, Chromium)
    tab = browser.latest_tab
    jendela.sembunyikan(browser, tab)  # argumen posisi diabaikan bila Chrome memulihkan jendela maximized
    jendela.kembalikan_fokus(browser, fokus_user)
    tab.get(BASE_URL)
    tab.set.cookies(baca_cookies(toko))
    return browser


MAKS_GAGAL_BERUNTUN = 3
# Pesanan yang gagal dicek (kotak chat tidak ketemu) sebanyak ini lintas run dibekukan sebagai ditolak_tetap.
# Data metrik 1-18 Des: 13 pesanan gagal >= 2x dan tak satu pun akhirnya terkirim; tiap percobaan ~45 dtk.
MAKS_GAGAL_PER_PESANAN = 3
MAKS_ULANG = 2  # berapa kali satu toko diulang dengan Chrome baru setelah macet

Hook = Callable[[dict], None]


def _emit(hook: Hook | None, **ev) -> None:
    if hook:
        hook(ev)


def _jeda(stop: threading.Event | None, selama: Callable[[], object] | None = None) -> None:
    """Jeda acak antar pesanan. `selama` = pekerjaan persiapan yang dikerjakan DI DALAM jeda (mis. memuat tab
    pesanan berikutnya): total jeda tidak bertambah, tetapi memanjang bila persiapan lebih lama dari jedanya."""
    # data/performa.json / env / CLI boleh menggantinya; tanpa itu tetap JEDA_MIN..JEDA_MAX di modul ini
    lo, hi = performa.jeda((JEDA_MIN, JEDA_MAX))
    detik = random.uniform(lo, hi)
    with metrik.jeda_tercatat(detik):
        mulai = time.monotonic()
        if selama and not (stop and stop.is_set()):
            try:
                selama()
            except Exception as e:  # persiapan gagal tidak boleh menggagalkan toko
                logs.galat("persiapan di dalam jeda", e)
        sisa = detik - (time.monotonic() - mulai)
        if sisa > 0:
            if stop:
                stop.wait(sisa)  # langsung bangun bila user menekan Hentikan
            else:
                time.sleep(sisa)


def jalankan_toko(toko: Toko, kirim: bool, limit: int, pesan: str,
                  hook: Hook | None = None, stop: threading.Event | None = None,
                  abaikan_log: bool = False) -> None:
    """`hook(event)` dipanggil untuk melaporkan progres (dipakai UI web); `stop` menghentikan run
    setelah pesanan yang sedang diproses selesai. Event: target, proses, hasil, selesai."""
    if abaikan_log and kirim:  # pengaman keras: log kirim adalah satu-satunya pencegah pesan ganda
        raise ValueError("abaikan_log hanya boleh untuk dry-run (tanpa kirim)")
    print(f"\n=== {toko.nama} ===")
    metrik.atur_konteks(toko.platform, toko.nama)
    metrik.catat("toko_mulai", **metrik.konteks(), kirim=kirim, limit=limit, konfig=performa.ringkasan())
    if not toko.siap():
        print(f"[lewati] {toko.alasan_belum_siap}")
        _emit(hook, t="selesai", berhenti=toko.alasan_belum_siap)
        return

    toko.dir.mkdir(parents=True, exist_ok=True)
    with _kunci(toko):
        for ke in range(MAKS_ULANG + 1):
            mulai_sesi = time.monotonic()
            try:
                _satu_sesi(toko, kirim, limit, pesan, hook, stop, abaikan_log)
                metrik.catat("toko", **metrik.konteks(), percobaan=ke + 1, hasil="ok",
                             durasi=round(time.monotonic() - mulai_sesi, 2))
                return
            except Macet as e:
                metrik.catat("toko", **metrik.konteks(), percobaan=ke + 1, hasil="macet",
                             durasi=round(time.monotonic() - mulai_sesi, 2))
                if stop and stop.is_set():
                    _emit(hook, t="selesai", berhenti="Dihentikan pengguna")
                    return
                # dengan limit (uji lewat CLI) tidak diulang: pengulangan bisa mengirim melebihi limit
                if limit or ke >= MAKS_ULANG:
                    raise RuntimeError(f"Chrome bot macet {ke + 1}x, toko dihentikan. Jalankan lagi nanti.") from e
                print(f"[fu] mengulang toko dengan Chrome baru ({ke + 1}/{MAKS_ULANG}); "
                      "pesanan yang sudah tercatat di log tidak dikirim ulang")
                _emit(hook, t="ulang")
            except BaseException as e:
                metrik.catat("toko", **metrik.konteks(), percobaan=ke + 1, hasil=f"error:{type(e).__name__}",
                             durasi=round(time.monotonic() - mulai_sesi, 2), alasan=" ".join(str(e).split())[:200])
                raise


def _satu_sesi(toko: Toko, kirim: bool, limit: int, pesan: str,
               hook: Hook | None, stop: threading.Event | None, abaikan_log: bool = False) -> None:
    log = LogKirim(toko)
    shopee = None
    if toko.platform == "shopee":  # impor lambat: modul Shopee hanya dimuat saat dipakai
        from .shopee import captcha as captcha_shopee, runner as shopee
    obrolan = shopee.obrolan if shopee else chat
    fokus_user = jendela.jendela_aktif()
    with metrik.waktu_toko("buka_browser"):
        browser = shopee.buka_browser(toko) if shopee else _buka_browser(toko)
    opsi_pemantau = {"cek": captcha_shopee.tab_bercaptcha} if shopee else {}
    # beri tahu bila captcha menahan proses
    pemantau = Pemantau(browser, toko.nama, hook, marketplace=NAMA_MARKETPLACE[toko.platform],
                        **opsi_pemantau).__enter__()
    penjaga = jendela.PenjagaFokus(browser, lambda: not pemantau.tampil, fokus_user).__enter__()
    anti_macet = PenjagaMacet(browser, toko.nama,
                              ditunda=lambda: pemantau.tampil and not pemantau.menyerah).__enter__()
    batas = performa.batas_pesanan()
    penjaga_pesanan = batas_pesanan.BatasPesanan(
        browser, toko.nama, batas, ditunda=lambda: pemantau.tampil and not pemantau.menyerah).__enter__() \
        if batas > 0 else None

    def tahan_captcha() -> bool:
        return pemantau.tunggu_selesai(stop)

    try:
        with metrik.waktu_toko("ambil_pesanan"):
            if shopee:
                belum = shopee.ambil_pesanan(browser, toko, tahan_captcha)
            else:
                seller_id, belum = ambil_pesanan_belum_bayar(browser.latest_tab, tunggu_captcha=tahan_captcha)
                periksa_identitas(toko, seller_id)
        metrik.catat("toko_daftar", **metrik.konteks(), belum_bayar=len(belum))

        if kirim:
            with metrik.waktu_toko("rekonsiliasi"):
                _rekonsiliasi(browser, belum, log, pesan, stop, tahan_captcha, anti_macet.detak, obrolan)
        # abaikan_log (hanya uji baca/benchmark, tak pernah dengan kirim): semua pesanan jadi bahan cek baca-saja
        target = list(belum) if abaikan_log else [o for o in belum if o["order_id"] not in log]
        target = log.urutkan_gagal_belakang(target)
        print(f"[fu] belum bayar: {len(belum)} | sudah di-FU (log): {len(belum) - len(target)} | target: {len(target)}")
        if limit:
            target = target[:limit]
        for o in target:
            print(f" - {o['order_id']}  {o['pembeli']}  {o['total']}")
        if not kirim:
            _dry_run(browser, target, pesan, tahan_captcha, anti_macet.detak, obrolan)
            print("[fu] DRY-RUN, tidak ada yang dikirim. Tambah --kirim untuk mengirim.")
            tahan_captcha()
            return

        _emit(hook, t="target", belum=len(belum), skip=len(belum) - len([o for o in belum if o["order_id"] not in log]),
              total=len(target))
        with metrik.waktu_toko("kirim", target=len(target)):
            _, berhenti = _kirim_semua(browser, target, log, pesan, hook, stop, pemantau, anti_macet, obrolan)
        _emit(hook, t="selesai", berhenti=berhenti)
    except Exception as e:
        if anti_macet.macet:  # Chrome sudah dimatikan; error apa pun sesudahnya hanya akibatnya
            raise Macet("sesi Chrome macet") from e
        tahan_captcha()  # jangan tutup Chrome selagi user menyelesaikan captcha
        raise
    else:
        tahan_captcha()
    finally:
        if penjaga_pesanan:
            penjaga_pesanan.__exit__(None, None, None)
        penjaga.__exit__(None, None, None)
        pemantau.__exit__(None, None, None)
        anti_macet.detak()
        try:
            with metrik.waktu_toko("tutup_browser"):
                if shopee:  # masih dijaga: menutup Chrome pun bisa macet
                    shopee.tutup_browser(browser)
                else:
                    browser.quit()
        except Exception as e:
            logs.galat(f"menutup Chrome {toko.nama}", e)
        finally:
            anti_macet.__exit__(None, None, None)
            with metrik.waktu_toko("tunggu_port_bebas"):
                tunggu_port_bebas(getattr(browser, "address", ""))  # toko berikutnya memakai port yang sama


_KEPUTUSAN = {
    chat.PERLU_KIRIM: "PERLU KIRIM (pesan belum ada di chat)",
    chat.SUDAH_ADA: "TIDAK PERLU KIRIM (pesan yang sama sudah ada di chat)",
    chat.BELUM_KETIK: "TIDAK BISA DICEK (kotak input chat tidak ditemukan)",
    chat.SUDAH_DIHUBUNGI: "TIDAK PERLU KIRIM (pembeli sudah dihubungi)",
    chat.TAK_LAYAK: "DILEWATI (sudah tidak Belum Bayar)",
    chat.DITOLAK_TETAP: "DILEWATI (percakapan ditolak tetap, cek manual)",
}


def _dry_run(browser, target: list[dict], pesan: str,
             sebelum_tutup: Callable[[], object] | None = None,
             detak: Callable[[], None] = lambda: None, obrolan=None) -> None:
    """Buka chat tiap pesanan dan putuskan perlu dikirim atau tidak. Tidak mengetik & tidak menulis log."""
    obrolan = obrolan or chat
    ringkas = {}
    for n, o in enumerate(target, 1):
        detak()
        oid = o["order_id"]
        if not o["chat_link"]:
            hasil, teks = "tanpa_link", "DILEWATI (tidak ada link chat)"
        else:
            metrik.mulai_order(oid, n, len(target))
            batas_pesanan.mulai()
            try:
                hasil = obrolan.periksa_lewat_ui(browser, o, pesan, sebelum_tutup=sebelum_tutup)
            finally:
                batas_pesanan.selesai()
            metrik.selesai_order(hasil, mode="dry")
            teks = _KEPUTUSAN[hasil]
        ringkas[hasil] = ringkas.get(hasil, 0) + 1
        print(f"[{n}/{len(target)}] {oid}: {teks}")
        if n < len(target):
            siapkan = getattr(obrolan, "siapkan_tab", None)
            if siapkan:
                try:
                    siapkan(browser, target[n], True)
                except Exception as e:
                    logs.galat("persiapan tab dry-run", e)
            time.sleep(1)
    print(f"[fu] hasil cek: {ringkas}")


def _rekonsiliasi(browser, belum: list[dict], log: LogKirim, pesan: str,
                  stop: threading.Event | None = None,
                  sebelum_tutup: Callable[[], object] | None = None,
                  detak: Callable[[], None] = lambda: None, obrolan=None) -> int:
    """Pesanan berstatus 'mencoba'/'tidak_pasti' (verifikasi sempat gagal) dicek ulang: bila pesan kita
    ternyata sudah ada di chat, status diubah jadi 'terkirim'. Hanya membaca chat, tidak pernah mengetik."""
    obrolan = obrolan or chat
    diperbaiki = 0
    for o in belum:
        detak()
        if stop and stop.is_set():
            break
        oid = o["order_id"]
        if oid not in log or log.status(oid) not in ("mencoba", "tidak_pasti") or not o["chat_link"]:
            continue
        if obrolan.periksa_lewat_ui(browser, o, pesan, sebelum_tutup=sebelum_tutup) == chat.SUDAH_ADA:
            log.ubah_status(oid, "terkirim")
            diperbaiki += 1
            print(f"[fu] {oid}: pesan ternyata sudah terkirim, status diperbarui")
    return diperbaiki


def _kirim_semua(browser, target: list[dict], log: LogKirim, pesan: str,
                 hook: Hook | None = None, stop: threading.Event | None = None,
                 pemantau: Pemantau | None = None,
                 anti_macet: PenjagaMacet | None = None, obrolan=None) -> tuple[int, str | None]:
    """Return (jumlah terkirim, alasan berhenti atau None)."""
    obrolan = obrolan or chat
    terkirim = 0
    berhenti = None
    gagal_beruntun = 0

    def tahan_captcha() -> bool:
        return bool(pemantau) and pemantau.tunggu_selesai(stop)

    def cek_macet() -> None:
        if anti_macet and anti_macet.macet:
            raise Macet("sesi Chrome macet")

    for n, o in enumerate(target, 1):
        cek_macet()
        if anti_macet:
            anti_macet.detak()
        oid = o["order_id"]
        tahan_captcha()
        if pemantau and pemantau.menyerah:
            berhenti = PESAN_MENYERAH
            break
        if stop and stop.is_set():
            berhenti = "Dihentikan pengguna"
            break
        if oid in log:  # jaga-jaga duplikat dalam satu run
            continue
        if not o["chat_link"]:
            print(f"[{n}/{len(target)}] {oid} dilewati: tidak ada link chat")
            _emit(hook, t="hasil", no=oid, status="dilewati")
            continue

        # dicatat SEBELUM mengetik: bila program mati di tengah, order ini tetap dianggap sudah dicoba
        def catat_mencoba(oid=oid, o=o):
            log.catat(oid, "mencoba", o["pembeli"])

        _emit(hook, t="proses", no=oid)
        captcha_awal = pemantau.jumlah_muncul if pemantau else 0
        metrik.mulai_order(oid, n, len(target))
        metrik.tandai(ram_mb=performa.ram_tersedia_mb())  # untuk mencocokkan pesanan lambat dengan kurang RAM
        batas_pesanan.mulai()
        try:
            hasil = obrolan.kirim_lewat_ui(browser, o, pesan, catat_mencoba, sebelum_tutup=tahan_captcha)
        finally:
            batas_pesanan.selesai()
        kena_captcha = bool(pemantau) and (pemantau.tampil or pemantau.jumlah_muncul != captcha_awal)
        metrik.selesai_order(hasil, captcha=kena_captcha)
        print(f"[{n}/{len(target)}] {oid} {o['pembeli']}: {hasil.upper()}")
        if hasil == chat.BELUM_KETIK:
            cek_macet()  # belum ada yang diketik: pesanan ini dicoba lagi di sesi baru
            if not kena_captcha and not (stop and stop.is_set()):
                gagal_ke = log.catat_gagal(oid)
                if gagal_ke >= MAKS_GAGAL_PER_PESANAN:  # alasannya hampir pasti sama lagi: berhenti membuang waktu
                    log.catat(oid, "ditolak_tetap", o["pembeli"])
                    log.hapus_gagal(oid)
                    print(f"[fu] {oid} gagal dicek {gagal_ke}x berturut-turut lintas run: dicatat 'ditolak_tetap'. "
                          "Cek chat pembeli secara manual; hapus catatannya di send_log.json bila ingin dicoba lagi.")
                    _emit(hook, t="hasil", no=oid, status="perlu_dicek")
                    gagal_beruntun += 1
                    if gagal_beruntun >= MAKS_GAGAL_BERUNTUN:
                        berhenti = "Kotak chat tidak ditemukan/tidak bisa diklik, coba lagi atau cek selector"
                        break
                    continue

        if hasil == chat.TERKIRIM:
            log.ubah_status(oid, "terkirim")
            log.hapus_gagal(oid)
            terkirim += 1
            gagal_beruntun = 0
            _emit(hook, t="hasil", no=oid, status="terkirim")
        elif hasil in (chat.SUDAH_ADA, chat.SUDAH_DIHUBUNGI):
            log.catat(oid, "sudah_ada_di_chat", o["pembeli"])
            _emit(hook, t="hasil", no=oid, status="dilewati")
            continue  # tidak mengirim apa pun, tak perlu jeda
        elif hasil == chat.TAK_LAYAK:  # keadaan wajar (mis. baru saja dibayar), bukan kegagalan
            _emit(hook, t="hasil", no=oid, status="dilewati")
            continue
        elif hasil == chat.DITOLAK_TETAP:  # alasannya sama di run berikutnya: jangan diulang, tampilkan untuk dicek
            log.catat(oid, "ditolak_tetap", o["pembeli"])
            print(f"[fu] {oid} dicatat 'ditolak_tetap': cek chat pembeli secara manual. "
                  "Hapus catatannya di send_log.json bila ingin dicoba lagi.")
            _emit(hook, t="hasil", no=oid, status="dilewati")
            continue
        elif hasil == chat.TIDAK_PASTI:
            log.ubah_status(oid, "tidak_pasti")
            print("[fu] BERHENTI: pengiriman tidak terverifikasi. Cek chat order ini manual; "
                  "order tetap di log sehingga TIDAK akan dikirim ulang.")
            _emit(hook, t="hasil", no=oid, status="perlu_dicek")
            cek_macet()  # tercatat di log (tidak dikirim ulang), pesanan lain dilanjutkan di sesi baru
            berhenti = f"Cek chat pesanan {oid} secara manual"
            break
        else:
            if hasil == chat.BATAL_SEBELUM_ENTER and log.hapus_percobaan(oid):
                print(f"[fu] {oid}: Enter tidak pernah ditekan, pesan pasti belum terkirim; "
                      "dicoba lagi pada run berikutnya")
            _emit(hook, t="hasil", no=oid, status="dilewati")
            if not kena_captcha:  # gagal karena captcha bukan tanda selector/sesi bermasalah
                gagal_beruntun += 1
            # Gagal sesekali (halaman lambat/berpindah) wajar dan aman dilewati; gagal beruntun dari awal
            # berarti kemungkinan selector salah atau sesi bermasalah.
            if gagal_beruntun >= MAKS_GAGAL_BERUNTUN:
                print(f"[fu] {gagal_beruntun} pesanan gagal beruntun - berhenti agar selector/sesi dicek dulu.")
                berhenti = "Kotak chat tidak ditemukan/tidak bisa diklik, coba lagi atau cek selector"
                break
        siapkan = getattr(obrolan, "siapkan_tab", None)
        berikut = next((x for x in target[n:] if x["order_id"] not in log and x["chat_link"]), None)
        _jeda(stop, (lambda: siapkan(browser, berikut, False)) if siapkan and berikut else None)
    cek_macet()
    if not berhenti and pemantau and pemantau.menyerah:
        berhenti = PESAN_MENYERAH
    print(f"[fu] selesai, terkirim {terkirim}")
    return terkirim, berhenti
