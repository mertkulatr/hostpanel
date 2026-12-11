"""Kaynak kullanım geçmişi: 5 dakikada bir CPU, bellek, disk, yük ve ağ trafiği örneği alınır;
son 7 gün saklanır (metrics.json). Genel bakış ve Sistem sayfasındaki grafikler buradan çizilir."""
import json
import os
import threading
import time
import traceback
from pathlib import Path

from hp_core import STATE_ROOT, HelperError, atomic

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
FILE = CONF_DIR / "metrics.json"
STEP = int(os.environ.get("HP_METRICS_STEP", "300"))
KEEP = 7 * 86400
RANGES = {"24h": 86400, "7d": 7 * 86400}
_LOCK = threading.Lock()
_PREV = {}


def _cpu():
    with open("/proc/stat") as f:
        parts = [int(x) for x in f.readline().split()[1:]]
    return parts[3] + (parts[4] if len(parts) > 4 else 0), sum(parts)


def _net():
    rx = tx = 0
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            name, data = line.split(":", 1)
            name = name.strip()
            if name == "lo" or name.startswith(("docker", "br-", "veth", "lxdbr", "virbr")):
                continue
            v = data.split()
            rx += int(v[0])
            tx += int(v[8])
    return rx, tx


def _mem_pct():
    m = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            m[k] = int(v.split()[0])
    tot = m.get("MemTotal", 0)
    return round(100.0 * (tot - m.get("MemAvailable", 0)) / tot, 1) if tot else 0.0


def sample():
    """Bir örnek döndürür; CPU ve ağ bir önceki örneğe göre hesaplanır."""
    now = time.time()
    idle, total = _cpu()
    rx, tx = _net()
    prev = dict(_PREV)
    _PREV.update(t=now, idle=idle, total=total, rx=rx, tx=tx)
    if not prev or now - prev["t"] < 1:
        # ilk örnek: kısa bir ölçümle CPU'yu hesapla
        time.sleep(0.5)
        i2, t2 = _cpu()
        cpu = 0.0 if t2 == total else 100.0 * (1 - (i2 - idle) / (t2 - total))
        rxr = txr = 0
    else:
        dt_tot = total - prev["total"]
        cpu = 0.0 if dt_tot <= 0 else 100.0 * (1 - (idle - prev["idle"]) / dt_tot)
        el = now - prev["t"]
        rxr = max(0, (rx - prev["rx"]) / el)
        txr = max(0, (tx - prev["tx"]) / el)
    d = os.statvfs("/")
    disk = 100.0 * (1 - d.f_bavail / d.f_blocks) if d.f_blocks else 0
    return {"t": int(now), "cpu": round(max(0.0, min(100.0, cpu)), 1), "mem": _mem_pct(),
            "disk": round(disk, 1), "load": round(os.getloadavg()[0], 2),
            "rx": int(rxr), "tx": int(txr)}


def _load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return []


def record():
    s = sample()
    with _LOCK:
        data = [x for x in _load() if x.get("t", 0) > s["t"] - KEEP]
        data.append(s)
        atomic(FILE, json.dumps(data, separators=(",", ":")), 0o600)
    return s


def loop():
    while True:
        try:
            record()
        except Exception:  # noqa: BLE001 - örnekleme hatası helper'ı durdurmasın
            traceback.print_exc()
        time.sleep(STEP - (time.time() % STEP) if STEP >= 60 else STEP)


def a_metrics_get(p):
    rng = p.get("range", "24h")
    if rng not in RANGES:
        raise HelperError("gecersiz aralik")
    span = RANGES[rng]
    now = int(time.time())
    with _LOCK:
        pts = [x for x in _load() if x["t"] > now - span]
    # en fazla ~150 nokta: kovalara böl, her kovada ortalama (cpu/ağ) ve en yüksek (cpu_max)
    buckets = 144 if rng == "24h" else 168
    size = span / buckets
    bins = [[] for _ in range(buckets)]
    start = now - span
    for x in pts:
        bins[min(buckets - 1, max(0, int((x["t"] - start) / size)))].append(x)
    out = []
    for i, b in enumerate(bins):
        hi = start + (i + 1) * size
        if not b:
            out.append(None)
            continue
        avg = lambda k: round(sum(x[k] for x in b) / len(b), 2)  # noqa: E731
        out.append({"t": int(hi), "cpu": avg("cpu"), "cpu_max": max(x["cpu"] for x in b), "mem": avg("mem"),
                    "disk": avg("disk"), "load": avg("load"), "rx": avg("rx"), "tx": avg("tx")})
    have = [x for x in out if x]
    summary = {}
    if have:
        for k in ("cpu", "mem", "disk", "load", "rx", "tx"):
            vals = [x[k] for x in have]
            summary[k] = {"avg": round(sum(vals) / len(vals), 1), "max": round(max(vals), 1),
                          "last": vals[-1]}
    return {"range": rng, "start": now - span, "end": now, "points": out, "summary": summary,
            "samples": len(pts), "step": STEP}


def a_metrics_sample(p):
    return record()


ACTIONS = {
    "metrics_get": (a_metrics_get, "free"),
    "metrics_sample": (a_metrics_sample, "free"),
}
