#!/usr/bin/python3 -I
"""Site kullanıcısı yetkisiyle çalışan dosya işçisi.

helper.py bunu setuid/setgid ile site kullanıcısına düşürerek çalıştırır. İstek HP_REQ
ortam değişkeninde JSON olarak gelir, ikili veri stdin/stdout üzerinden akar. Tüm yollar
site kökünün (HP_BASE) içinde kalmak zorundadır.
"""
import json
import os
import shutil
import stat
import sys
import tarfile
import zipfile

BASE = os.path.realpath(os.environ["HP_BASE"])
TEXT_LIMIT = 2 * 1024 * 1024


class Err(Exception):
    pass


def resolve(rel, must_exist=True):
    if not isinstance(rel, str) or "\x00" in rel or len(rel) > 4096:
        raise Err("gecersiz yol")
    full = os.path.realpath(os.path.join(BASE, rel.lstrip("/")))
    if full != BASE and not full.startswith(BASE + os.sep):
        raise Err("yol site dizini disinda")
    if must_exist and not os.path.lexists(full):
        raise Err("dosya bulunamadi")
    return full


def check_name(name):
    if not isinstance(name, str) or not name or name in (".", "..") or "/" in name \
            or "\x00" in name or len(name) > 255:
        raise Err("gecersiz dosya adi")
    return name


def rel_of(full):
    r = os.path.relpath(full, BASE)
    return "" if r == "." else r


PROTECTED_TOP = {"public_html", "logs", "tmp", "sessions"}


def check_top(full, what):
    """Sitenin çalışması için gereken ana klasörler taşınamaz, adı değiştirilemez, silinemez."""
    if os.path.dirname(full) == BASE and os.path.basename(full) in PROTECTED_TOP:
        raise Err(f"{os.path.basename(full)} {what}; site bu klasorle calisir")


def entry(full, name):
    st = os.lstat(full)
    if stat.S_ISLNK(st.st_mode):
        kind = "link"
    elif stat.S_ISDIR(st.st_mode):
        kind = "dir"
    else:
        kind = "file"
    return {"name": name, "type": kind, "size": st.st_size, "mtime": int(st.st_mtime),
            "mode": oct(st.st_mode & 0o7777)[2:].zfill(3)}


def op_list(r):
    full = resolve(r.get("path", ""))
    if not os.path.isdir(full):
        raise Err("dizin degil")
    items = []
    with os.scandir(full) as it:
        for e in it:
            try:
                items.append(entry(e.path, e.name))
            except OSError:
                pass
    items.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return {"path": rel_of(full), "items": items[:5000], "truncated": len(items) > 5000}


def op_read(r):
    full = resolve(r["path"])
    if not os.path.isfile(full):
        raise Err("dosya degil")
    if os.path.getsize(full) > TEXT_LIMIT:
        raise Err("dosya duzenleme icin cok buyuk (2 MB siniri)")
    with open(full, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Err("dosya metin degil (UTF-8 degil)")
    return {"path": rel_of(full), "content": text}


def op_write(r):
    full = resolve(r["path"], must_exist=False)
    parent = os.path.dirname(full)
    if not os.path.isdir(parent):
        raise Err("ust dizin yok")
    data = sys.stdin.buffer.read(TEXT_LIMIT + 1)
    if len(data) > TEXT_LIMIT:
        raise Err("icerik cok buyuk")
    new = not os.path.exists(full)
    mode = 0o644 if new else os.stat(full).st_mode & 0o777
    tmp = full + ".hp-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, full)
    return {"saved": rel_of(full), "new": new}


def op_upload(r):
    d = resolve(r.get("dir", ""))
    if not os.path.isdir(d):
        raise Err("hedef dizin degil")
    name = check_name(r["name"])
    full = os.path.join(d, name)
    if os.path.lexists(full) and not r.get("overwrite"):
        raise Err(f"{name} zaten var")
    if os.path.islink(full) or os.path.isdir(full):
        raise Err(f"{name} uzerine yazilamaz")
    new = not os.path.exists(full)
    tmp = full + ".hp-upload"
    with open(tmp, "wb") as f:
        shutil.copyfileobj(sys.stdin.buffer, f, 1024 * 1024)
    os.chmod(tmp, 0o644)
    os.replace(tmp, full)
    return {"uploaded": rel_of(full), "size": os.path.getsize(full), "new": new}


def op_download(r):
    full = resolve(r["path"])
    if not os.path.isfile(full):
        raise Err("dosya degil")
    with open(full, "rb") as f:
        shutil.copyfileobj(f, sys.stdout.buffer, 1024 * 1024)
    sys.stdout.buffer.flush()
    return None


def op_mkdir(r):
    d = resolve(r.get("dir", ""))
    full = os.path.join(d, check_name(r["name"]))
    os.mkdir(full, 0o755)
    return {"created": rel_of(full)}


def op_touch(r):
    d = resolve(r.get("dir", ""))
    full = os.path.join(d, check_name(r["name"]))
    fd = os.open(full, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    os.close(fd)
    return {"created": rel_of(full)}


def op_rename(r):
    full = resolve(r["path"])
    if full == BASE:
        raise Err("kok dizin yeniden adlandirilamaz")
    check_top(full, "yeniden adlandirilamaz")
    new = os.path.join(os.path.dirname(full), check_name(r["name"]))
    if os.path.lexists(new):
        raise Err("bu adla bir dosya zaten var")
    os.rename(full, new)
    return {"renamed": rel_of(new)}


def op_move(r):
    dest = resolve(r.get("dest", ""))
    if not os.path.isdir(dest):
        raise Err("hedef dizin degil")
    moved = []
    for p in r.get("paths", [])[:500]:
        full = resolve(p)
        if full == BASE:
            raise Err("kok dizin tasinamaz")
        check_top(full, "tasinamaz")
        target = os.path.join(dest, os.path.basename(full))
        if target == full or (target + os.sep).startswith(full + os.sep):
            raise Err("dizin kendi icine tasinamaz")
        if os.path.lexists(target):
            raise Err(f"{os.path.basename(full)} hedefte zaten var")
        shutil.move(full, target)
        moved.append(rel_of(target))
    return {"moved": moved}


def op_copy(r):
    dest = resolve(r.get("dest", ""))
    if not os.path.isdir(dest):
        raise Err("hedef dizin degil")
    done = []
    for p in r.get("paths", [])[:500]:
        full = resolve(p)
        base = os.path.basename(full) or "kopya"
        target = os.path.join(dest, base)
        n = 1
        while os.path.lexists(target):
            stem, ext = os.path.splitext(base)
            target = os.path.join(dest, f"{stem}-kopya{n if n > 1 else ''}{ext}")
            n += 1
        if os.path.isdir(full) and not os.path.islink(full):
            if (target + os.sep).startswith(full + os.sep):
                raise Err("dizin kendi icine kopyalanamaz")
            shutil.copytree(full, target, symlinks=True)
        else:
            shutil.copy2(full, target, follow_symlinks=False)
        done.append(rel_of(target))
    return {"copied": done}


def op_delete(r):
    deleted = []
    for p in r.get("paths", [])[:1000]:
        if not isinstance(p, str):
            raise Err("gecersiz yol")
        p = p.strip("/")
        # silinecek öğenin kendisi symlink ise hedefi değil linkin kendisi silinir
        parent = resolve(os.path.dirname(p))
        full = os.path.join(parent, check_name(os.path.basename(p)))
        check_top(full, "silinemez")
        if not os.path.lexists(full):
            continue
        if os.path.isdir(full) and not os.path.islink(full):
            shutil.rmtree(full)
        else:
            os.unlink(full)
        deleted.append(rel_of(full))
    return {"deleted": deleted}


def op_chmod(r):
    full = resolve(r["path"])
    mode = r.get("mode", "")
    if not isinstance(mode, str) or not mode.isdigit() or len(mode) not in (3, 4) \
            or any(c > "7" for c in mode):
        raise Err("gecersiz izin (orn. 644)")
    m = int(mode, 8)
    if m & 0o002:
        raise Err("herkese yazma izni (o+w) verilemez")
    os.chmod(full, m)
    return {"mode": mode}


def _safe_member(dest, name):
    target = os.path.realpath(os.path.join(dest, name))
    if target != dest and not target.startswith(dest + os.sep):
        raise Err(f"arsivde guvensiz yol: {name}")
    return target


def op_extract(r):
    full = resolve(r["path"])
    dest = resolve(r.get("dest", rel_of(os.path.dirname(full))))
    count = 0
    total = 0
    limit = 5 * 1024 ** 3
    low = full.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(full) as z:
            for info in z.infolist():
                _safe_member(dest, info.filename)
                total += info.file_size
                if total > limit:
                    raise Err("arsiv acildiginda 5 GB'i asiyor")
            for info in z.infolist():
                target = _safe_member(dest, info.filename)
                if info.is_dir():
                    os.makedirs(target, 0o755, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), 0o755, exist_ok=True)
                if os.path.islink(target):
                    os.unlink(target)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                mode = (info.external_attr >> 16) & 0o777
                os.chmod(target, (mode or 0o644) & 0o755 | 0o600)
                count += 1
    elif low.endswith((".tar.gz", ".tgz", ".tar", ".tar.bz2", ".tar.xz")):
        with tarfile.open(full) as t:
            members = t.getmembers()
            for m in members:
                _safe_member(dest, m.name)
                total += m.size
                if total > limit:
                    raise Err("arsiv acildiginda 5 GB'i asiyor")
            t.extractall(dest, filter="data")
            count = len(members)
    else:
        raise Err("desteklenen arsivler: .zip, .tar, .tar.gz, .tgz, .tar.bz2, .tar.xz")
    return {"extracted": count, "dest": rel_of(dest)}


def op_compress(r):
    d = resolve(r.get("dir", ""))
    name = check_name(r["name"])
    if not name.endswith(".zip"):
        name += ".zip"
    out = os.path.join(d, name)
    if os.path.lexists(out):
        raise Err(f"{name} zaten var")
    paths = [resolve(p) for p in r.get("paths", [])[:1000]]
    tmp = out + ".hp-tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for full in paths:
            root = os.path.dirname(full)
            if os.path.isdir(full) and not os.path.islink(full):
                for cur, dirs, files in os.walk(full):
                    rel = os.path.relpath(cur, root)
                    z.write(cur, rel)
                    for f in files:
                        fp = os.path.join(cur, f)
                        if fp in (tmp, out) or os.path.islink(fp):
                            continue
                        z.write(fp, os.path.join(rel, f))
            elif not os.path.islink(full):
                z.write(full, os.path.basename(full))
    os.chmod(tmp, 0o644)
    os.replace(tmp, out)
    return {"created": rel_of(out), "size": os.path.getsize(out)}


def op_search(r):
    start = resolve(r.get("path", ""))
    q = str(r.get("q", "")).lower()
    if len(q) < 2:
        raise Err("en az 2 karakter")
    found = []
    for cur, dirs, files in os.walk(start):
        for n in dirs + files:
            if q in n.lower():
                full = os.path.join(cur, n)
                try:
                    found.append({**entry(full, n), "path": rel_of(full)})
                except OSError:
                    pass
                if len(found) >= 300:
                    return {"items": found, "truncated": True}
    return {"items": found, "truncated": False}


OPS = {"list": op_list, "read": op_read, "write": op_write, "upload": op_upload,
       "download": op_download, "mkdir": op_mkdir, "touch": op_touch, "rename": op_rename,
       "move": op_move, "copy": op_copy, "delete": op_delete, "chmod": op_chmod,
       "extract": op_extract, "compress": op_compress, "search": op_search}


def main():
    os.umask(0o022)
    try:
        req = json.loads(os.environ["HP_REQ"])
        fn = OPS.get(req.get("op"))
        if not fn:
            raise Err("bilinmeyen dosya islemi")
        res = fn(req)
        if res is not None:
            sys.stderr.write("HPRESULT:" + json.dumps({"ok": True, "data": res}))
        else:
            sys.stderr.write("HPRESULT:" + json.dumps({"ok": True, "data": None}))
    except Err as e:
        sys.stderr.write("HPRESULT:" + json.dumps({"ok": False, "error": str(e)}))
    except PermissionError as e:
        sys.stderr.write("HPRESULT:" + json.dumps({"ok": False, "error": f"izin yok: {e.filename or ''}"}))
    except FileExistsError:
        sys.stderr.write("HPRESULT:" + json.dumps({"ok": False, "error": "zaten var"}))
    except FileNotFoundError:
        sys.stderr.write("HPRESULT:" + json.dumps({"ok": False, "error": "bulunamadi"}))
    except (OSError, zipfile.BadZipFile, tarfile.TarError) as e:
        sys.stderr.write("HPRESULT:" + json.dumps({"ok": False, "error": f"hata: {e}"}))


if __name__ == "__main__":
    main()
