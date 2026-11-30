#!/usr/bin/python3
"""Komut satırından helper'a istek gönderir (root). Örn: hpctl.py backup_scheduled"""
import json
import os
import socket
import sys

SOCK = os.environ.get("HP_SOCK", "/run/hostpanel/helper.sock")


def call(_action, **params):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(120)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": params}) + "\n").encode())
        return json.loads(s.makefile("rb").readline())


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("kullanim: hpctl.py ISLEM [json-parametreler]")
    params = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    r = call(sys.argv[1], **params)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    sys.exit(0 if r.get("ok") else 1)
