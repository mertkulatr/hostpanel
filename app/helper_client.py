import json
import os
import socket

SOCK = os.environ.get("HP_SOCK", "/run/hostpanel/helper.sock")


def call(_action, _timeout=130, **params):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(_timeout)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": params}) + "\n").encode())
        line = s.makefile("rb").readline()
    if not line:
        raise RuntimeError("helper yanit vermedi")
    r = json.loads(line)
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


def stream(_action, _timeout=300, **params):
    """Helper'dan ham veri akışı. Hata ilk yanıtta gelirse RuntimeError; sonrası parça parça okunur, diske yazılmaz."""
    s = socket.socket(socket.AF_UNIX)
    try:
        s.settimeout(_timeout)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": params}) + "\n").encode())
        f = s.makefile("rb", 256 * 1024)
        line = f.readline()
        r = json.loads(line) if line else {"ok": False, "error": "helper yanit vermedi"}
        if not r["ok"]:
            raise RuntimeError(r["error"])
    except BaseException:
        s.close()
        raise

    def gen():
        try:
            while part := f.read1(256 * 1024):
                yield part
        finally:
            f.close()
            s.close()
    return gen()
