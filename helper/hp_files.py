"""Dosya yöneticisi: işlemleri site kullanıcısı yetkisiyle fileworker.py'ye devreder."""
import json
import os
import subprocess

from hp_core import (
    HELPER_DIR, WEB_ROOT, HelperError, check_domain, load, site_ids, spool_create,
    spool_open_read, spool_unlink,
)
from hp_sites import du_forget

WORKER = str(HELPER_DIR / "fileworker.py")
TEXT_OPS = {"list", "read", "mkdir", "touch", "rename", "move", "copy", "delete", "chmod",
            "extract", "compress", "search"}


def worker(st, req, stdin=None, stdout=None, timeout=300):
    uid, gid = site_ids(st)
    base = str(WEB_ROOT / st["domain"])
    env = {"HP_REQ": json.dumps(req), "HP_BASE": base, "PATH": "/usr/bin:/bin",
           "HOME": base, "LANG": "C.UTF-8"}
    try:
        r = subprocess.run(["/usr/bin/python3", "-I", WORKER], env=env, cwd="/",
                           user=uid, group=gid, extra_groups=[], umask=0o022,
                           stdin=stdin if stdin is not None else subprocess.DEVNULL,
                           stdout=stdout if stdout is not None else subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise HelperError("dosya islemi zaman asimina ugradi")
    err = r.stderr.decode("utf-8", "replace")
    idx = err.rfind("HPRESULT:")
    if idx < 0:
        raise HelperError("dosya isci hatasi: " + err[-300:])
    res = json.loads(err[idx + 9:])
    if not res["ok"]:
        raise HelperError(res["error"])
    return res["data"]


def _site(p):
    d = check_domain(p.get("domain"))
    return load(d)


def a_file_op(p):
    st = _site(p)
    op = p.get("op")
    if op not in TEXT_OPS:
        raise HelperError("gecersiz islem")
    req = {k: v for k, v in p.items() if k not in ("domain",)}
    res = worker(st, req)
    if op not in ("list", "read", "search"):
        du_forget(WEB_ROOT / st["domain"])
    return res


def a_file_write(p):
    st = _site(p)
    content = p.get("content")
    if not isinstance(content, str):
        raise HelperError("gecersiz icerik")
    r, w = os.pipe()
    data = content.encode("utf-8")
    # küçük metin dosyaları: içerik bir boruyla aktarılır
    import threading

    def feed():
        with os.fdopen(w, "wb") as f:
            try:
                f.write(data)
            except BrokenPipeError:
                pass
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    try:
        res = worker(st, {"op": "write", "path": p.get("path")}, stdin=r)
    finally:
        os.close(r)
        t.join(5)
    return res


def a_file_upload(p):
    st = _site(p)
    token = p.get("token")
    fd = spool_open_read(token)
    try:
        res = worker(st, {"op": "upload", "dir": p.get("dir", ""), "name": p.get("name"),
                          "overwrite": p.get("overwrite") is True}, stdin=fd, timeout=900)
    finally:
        os.close(fd)
        spool_unlink(token)
    du_forget(WEB_ROOT / st["domain"])
    return res


def a_file_download(p):
    st = _site(p)
    token, fd = spool_create()
    try:
        worker(st, {"op": "download", "path": p.get("path")}, stdout=fd, timeout=900)
    except Exception:
        os.close(fd)
        spool_unlink(token)
        raise
    os.close(fd)
    return {"token": token, "name": os.path.basename(str(p.get("path", "")).rstrip("/")) or "dosya"}


ACTIONS = {
    "file_op": (a_file_op, "free"),
    "file_write": (a_file_write, "free"),
    "file_upload": (a_file_upload, "free"),
    "file_download": (a_file_download, "free"),
}
