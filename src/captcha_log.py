"""Catatan kemunculan captcha (telemetri) + laporan frekuensi dan ritme.

Setiap kemunculan ditulis sebagai satu baris JSON ke data/log/captcha.jsonl:
  {"ts": ..., "waktu": "...", "toko": ..., "kejadian": "muncul" | "hilang", ...}
"hilang" memuat durasi_dtk (berapa lama captcha tampil sampai user menyelesaikannya) dan
selang_dari_sebelumnya_dtk (jarak dari kemunculan sebelumnya pada toko yang sama = ritme).
Mencatat tidak pernah boleh mengganggu program: semua galat tulis ditelan.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter, defaultdict

from .config import ROOT

BERKAS = ROOT / "data" / "log" / "captcha.jsonl"
_kunci = threading.Lock()
_terakhir_muncul: dict[str, float] = {}


def catat(kejadian: str, toko: str, **data) -> dict:
    now = time.time()
    rec = {"ts": round(now, 3), "waktu": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
           "toko": toko, "kejadian": kejadian, **data}
    try:
        with _kunci:
            BERKAS.parent.mkdir(parents=True, exist_ok=True)
            with open(BERKAS, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return rec


def catat_muncul(toko: str, **data) -> float:
    """Catat kemunculan; return timestamp-nya (untuk menghitung durasi saat hilang)."""
    now = time.time()
    sebelumnya = _terakhir_muncul.get(toko)
    if sebelumnya is not None:
        data["selang_dari_sebelumnya_dtk"] = round(now - sebelumnya, 1)
    _terakhir_muncul[toko] = now
    catat("muncul", toko, **data)
    return now


def catat_hilang(toko: str, sejak: float, **data) -> None:
    catat("hilang", toko, durasi_dtk=round(time.time() - sejak, 1), **data)


def baca() -> list[dict]:
    if not BERKAS.exists():
        return []
    out = []
    for baris in BERKAS.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(baris))
        except ValueError:
            pass
    return out


def laporan() -> str:
    rec = baca()
    muncul = [r for r in rec if r.get("kejadian") == "muncul"]
    hilang = [r for r in rec if r.get("kejadian") == "hilang"]
    if not muncul:
        return "Belum ada data kemunculan captcha."
    baris = [f"Total kemunculan captcha: {len(muncul)} ({muncul[0]['waktu']} s/d {muncul[-1]['waktu']})"]

    per_toko = Counter(r["toko"] for r in muncul)
    baris.append("Per toko: " + ", ".join(f"{t}={n}" for t, n in per_toko.most_common()))

    per_jam = Counter(r["waktu"][11:13] for r in muncul)
    baris.append("Per jam: " + ", ".join(f"{j}:00={n}" for j, n in sorted(per_jam.items())))

    selang = [r["selang_dari_sebelumnya_dtk"] for r in muncul if "selang_dari_sebelumnya_dtk" in r]
    if selang:
        selang.sort()
        baris.append(f"Ritme (selang antar kemunculan per toko): min={selang[0]:.0f}s "
                     f"median={selang[len(selang) // 2]:.0f}s maks={selang[-1]:.0f}s")

    durasi = sorted(r["durasi_dtk"] for r in hilang if "durasi_dtk" in r)
    if durasi:
        baris.append(f"Lama captcha tampil sampai hilang: min={durasi[0]:.0f}s "
                     f"median={durasi[len(durasi) // 2]:.0f}s maks={durasi[-1]:.0f}s")

    per_hari: dict[str, int] = defaultdict(int)
    for r in muncul:
        per_hari[r["waktu"][:10]] += 1
    baris.append("Per hari: " + ", ".join(f"{d}={n}" for d, n in sorted(per_hari.items())))
    return "\n".join(baris)
