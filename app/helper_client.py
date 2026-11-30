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
