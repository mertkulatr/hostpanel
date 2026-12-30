"""MariaDB veritabanı ve kullanıcı yönetimi (root, unix_socket ile)."""
import contextlib
import gzip
import os
import pwd
import re
import secrets
import shutil
import subprocess
import tempfile
import threading

from hp_core import (
    HelperError, all_states, check_domain, load, save, start_job,
    spool_create, spool_open_read, spool_unlink, run,
)

SYSTEM_DBS = {"information_schema", "mysql", "performance_schema", "sys"}
NAME_RE = re.compile(r"[a-z0-9_]{1,32}")
FULL_RE = re.compile(r"[a-z0-9_]{1,64}")
PW_RE = re.compile(r"[A-Za-z0-9!#$%&()*+,\-./:;<=>?@\[\]^_{|}~]{10,64}")


def sql(query, timeout=60):
    rc, out = run(["mariadb", "--batch", "--skip-column-names", "--default-character-set=utf8mb4"],
                  input=query, timeout=timeout)
    if rc:
        raise HelperError("veritabani hatasi: " + out[-400:])
    return [line.split("\t") for line in out.splitlines() if line]


def prefix(d):
    label = re.sub(r"[^a-z0-9]", "", d.split(".")[0])[:12] or "site"
    if label[0].isdigit():
        label = "s" + label[:11]
    return label


def gen_password():
    return secrets.token_urlsafe(18)


def check_pw(pw):
    if pw is None or pw == "":
        return gen_password()
    if not isinstance(pw, str) or not PW_RE.fullmatch(pw):
        raise HelperError("sifre 10-64 karakter olmali; tirnak, ters bolu ve bosluk kullanilamaz")
    return pw


def db_exists(name):
    return bool(sql(f"SELECT 1 FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='{name}';"))


def grant_sql(name, user=None):
    """Yalnızca bu veritabanına yetki. GRANT'ta _ joker karakterdir, kaçırılmazsa benzer adları da kapsar."""
    pat = name.replace("_", "\\_")
    if len(pat) > 64:
        raise HelperError("veritabani adinda cok fazla _ var; daha kisa bir ad sec")
    return f"GRANT ALL PRIVILEGES ON `{pat}`.* TO '{user or name}'@'localhost';"


def fix_grants():
    """2.12.6 öncesi verilen, _ karakteri kaçırılmamış yetkileri düzeltir (tekrar çalıştırmak zararsız)."""
    cond = "Host='localhost' AND User=Db AND Db REGEXP '^[a-z0-9_]+$' AND INSTR(Db,'_')>0"
    rows = [r[0] for r in sql(f"SELECT Db FROM mysql.db WHERE {cond};")]
    done = [n for n in rows if len(n) + n.count("_") <= 64]
    if done:
        sql("".join(f"UPDATE IGNORE mysql.db SET Db=REPLACE(Db,'_','\\\\_') WHERE {cond} AND Db='{n}';\n"
                    f"DELETE FROM mysql.db WHERE {cond} AND Db='{n}';\n" for n in done) + "FLUSH PRIVILEGES;")
    return {"fixed": done, "skipped": [n for n in rows if n not in done]}


# ---------------- müşteri SQL'i: root değil, veritabanının kendi kullanıcısı ----------------
# İçe aktarma, geri yükleme ve klonlamada gelen SQL güvenilmezdir. İstemci yetkisiz sistem kullanıcısıyla ve
# --sandbox ile çalışır; veritabanına da sitenin kendi kullanıcısı olarak, geçici bir şifreyle bağlanır.
# Sitenin mevcut şifresi bu sırada geçerli kalır.

HASH = r"\*[0-9A-F]{40}"
AUTH_RE = re.compile(rf"IDENTIFIED (?:BY PASSWORD '({HASH})'|VIA mysql_native_password USING '({HASH})'"
                     rf"(?: OR mysql_native_password USING '({HASH})')?)")
_LOGIN_GUARD = threading.Lock()
_LOGIN_LOCKS = {}
_sandbox = []


def _client():
    if not _sandbox:
        rc, out = run(["mariadb", "--no-defaults", "--help"])
        if rc or "--sandbox" not in out:
            raise HelperError("MariaDB istemcisi eski (--sandbox yok); once sistem guncellemelerini kur")
        _sandbox.append(True)
    return ["mariadb", "--no-defaults", "--sandbox", "--local-infile=0", "--batch", "--skip-column-names",
            "--default-character-set=utf8mb4"]


def _auth(user):
    rows = sql(f"SHOW CREATE USER '{user}'@'localhost';")
    m = AUTH_RE.search(rows[0][0]) if rows else None
    if not m:
        raise HelperError("veritabani kullanicisinin giris yontemi desteklenmiyor; sifresini panelden yenile")
    return m.group(1) or m.group(2), m.group(3)


@contextlib.contextmanager
def limited_login(name, user):
    """Veritabanı kullanıcısına geçici ikinci bir şifre verir, iş bitince kaldırır."""
    if not FULL_RE.fullmatch(name) or not FULL_RE.fullmatch(user) or name in SYSTEM_DBS:
        raise HelperError("gecersiz veritabani")
    with _LOGIN_GUARD:
        lock = _LOGIN_LOCKS.setdefault(user, threading.Lock())
    with lock:
        if not sql(f"SELECT 1 FROM mysql.user WHERE User='{user}' AND Host='localhost';"):
            sql(f"CREATE USER '{user}'@'localhost' IDENTIFIED BY '{gen_password()}';\n" + grant_sql(name, user))
        keep, _ = _auth(user)
        pw = gen_password()
        sql(f"ALTER USER '{user}'@'localhost' IDENTIFIED VIA mysql_native_password USING '{keep}' "
            f"OR mysql_native_password USING PASSWORD('{pw}');")
        temp = _auth(user)
        try:
            yield pw
        finally:
            # bu arada şifre panelden değiştirildiyse yenisine dokunma
            if _auth(user) == temp:
                sql(f"ALTER USER '{user}'@'localhost' IDENTIFIED BY PASSWORD '{keep}';")


DEFINER_RE = re.compile(rb"DEFINER\s*=\s*(?:`(?:[^`]|``)*`|'[^']*'|[\w.-]+)\s*@\s*(?:`(?:[^`]|``)*`|'[^']*'|[\w.%-]+)\s*",
                        re.I)
DEFINER_LINE = re.compile(rb"\s*(?:/\*!\d*\s|CREATE\s)", re.I)
SKIP_LINE = re.compile(rb"\s*SET\s+@@(?:SESSION\.SQL_LOG_BIN|GLOBAL\.GTID_PURGED)\b", re.I)


def portable(src, chunk=1024 * 1024):
    """Dökümdeki DEFINER'ları (view, trigger, prosedür) kaldırır: nesnelerin sahibi içe aktaran kullanıcı olur.
    Yönetici yetkisi isteyen replikasyon satırlarını atlar. Veri satırlarına dokunmaz."""
    start, skipping = True, False
    while True:
        part = src.readline(chunk)
        if not part:
            return
        if start and not skipping and SKIP_LINE.match(part):
            skipping = True
        if skipping:
            skipping = b";" not in part
        else:
            yield DEFINER_RE.sub(b"", part, count=1) if start and DEFINER_LINE.match(part) else part
        start = part.endswith(b"\n")


def load_sql(name, user, src, timeout=7200):
    """src'deki SQL'i yalnızca `name` veritabanına yetkili kullanıcıyla çalıştırır; çıktıyı döndürür."""
    nobody = pwd.getpwnam("nobody")
    cmd = _client() + ["-u", user, name]
    with limited_login(name, user) as pw, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=out, stderr=err, cwd="/",
                                user=nobody.pw_uid, group=nobody.pw_gid, extra_groups=[],
                                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "HOME": "/nonexistent",
                                     "MYSQL_PWD": pw})
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        try:
            try:
                for part in portable(src):
                    proc.stdin.write(part)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            rc = proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if rc:
            err.seek(0)
            msg = err.read(4000).decode("utf-8", "replace").strip()[-600:]
            if "denied" in msg:
                msg += " (SQL dosyasi yalnizca bu veritabaninda calisabilir; baska veritabanina USE / CREATE DATABASE " \
                       "veya yonetici yetkisi isteyen satirlari cikar)"
            raise HelperError(msg or "SQL calistirilamadi")
        out.seek(0)
        return out.read(1024 * 1024).decode("utf-8", "replace")


def owned(st, name):
    for db in st["dbs"]:
        if db["name"] == name:
            return db
    raise HelperError("bu veritabani bu siteye ait degil")


def drop_db(name):
    if not FULL_RE.fullmatch(name) or name in SYSTEM_DBS:
        raise HelperError("gecersiz veritabani adi")
    sql(f"DROP DATABASE IF EXISTS `{name}`; DROP USER IF EXISTS '{name}'@'localhost';")


def sizes():
    rows = sql("SELECT table_schema, COALESCE(SUM(data_length+index_length),0), COUNT(table_name) "
               "FROM information_schema.TABLES GROUP BY table_schema;")
    return {r[0]: (int(float(r[1])), int(r[2])) for r in rows}


def a_db_list(p):
    owners = {}
    for st in all_states():
        for db in st["dbs"]:
            owners[db["name"]] = st["domain"]
    sz = sizes()
    out = []
    for (name,) in sql("SHOW DATABASES;"):
        if name in SYSTEM_DBS:
            continue
        s, t = sz.get(name, (0, 0))
        out.append({"name": name, "size": s, "tables": t, "site": owners.get(name)})
    d = p.get("domain")
    if d:
        d = check_domain(d)
        out = [x for x in out if x["site"] == d]
    return out


def room(limits, add=1, key="dbs", what="veritabanı"):
    """Paketin veritabanı ya da FTP hesabı hakkı (key: site kaydındaki liste). limits: [{"sites": [...], "max": N}] - hesap ve varsa bayisi (panel gönderir).
    Sayım CONFIG_LOCK altında yapılır; aynı anda gelen istekler ve süren işler hakkı aşamaz."""
    for x in limits or []:
        n, top = 0, int(x["max"])
        for d in x["sites"]:
            try:
                n += len(load(check_domain(d)).get(key, []))
            except HelperError:   # kaydı duran ama silinmiş site
                continue
        if top > 0 and n + add > top:
            raise HelperError(f"paketteki {what} hakkı dolu ({n} / {top}). Yeni {what} için kullanılmayan birini sil "
                              "ya da paketi yükselt")


def a_db_create(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    suffix = (p.get("name") or "").strip().lower()
    if not NAME_RE.fullmatch(suffix):
        raise HelperError("veritabani adi: kucuk harf, rakam ve _ (en fazla 32)")
    name = f"{prefix(d)}_{suffix}"
    if len(name) > 64:
        raise HelperError("ad cok uzun")
    grant = grant_sql(name)
    if len(st["dbs"]) >= 50:
        raise HelperError("site basina en fazla 50 veritabani")
    room(p.get("limits"))
    if st.get("over_quota"):
        raise HelperError("disk kotası dolu; önce yer aç")
    pw = check_pw(p.get("password"))
    if db_exists(name):
        raise HelperError(f"{name} zaten var")
    if sql(f"SELECT 1 FROM mysql.user WHERE User='{name}';"):
        raise HelperError(f"{name} kullanicisi zaten var")
    sql(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n"
        f"CREATE USER '{name}'@'localhost' IDENTIFIED BY '{pw}';\n"
        f"{grant}\nFLUSH PRIVILEGES;")
    st["dbs"].append({"name": name, "user": name})
    save(st)
    return {"name": name, "user": name, "password": pw, "host": "localhost"}


def a_db_delete(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    name = p.get("name")
    owned(st, name)
    drop_db(name)
    st["dbs"] = [x for x in st["dbs"] if x["name"] != name]
    save(st)
    return {"deleted": name}


def a_db_password(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    db = owned(st, p.get("name"))
    pw = check_pw(p.get("password"))
    sql(f"ALTER USER '{db['user']}'@'localhost' IDENTIFIED BY '{pw}'; FLUSH PRIVILEGES;")
    return {"name": db["name"], "user": db["user"], "password": pw}


def a_db_assign(p):
    """Sahipsiz bir veritabanını siteye bağla (eski kurulumlar için)."""
    d = check_domain(p.get("domain"))
    st = load(d)
    name = p.get("name")
    if not isinstance(name, str) or not FULL_RE.fullmatch(name) or name in SYSTEM_DBS:
        raise HelperError("gecersiz veritabani")
    if not db_exists(name):
        raise HelperError("veritabani yok")
    for o in all_states():
        if any(x["name"] == name for x in o["dbs"]):
            raise HelperError(f"zaten {o['domain']} sitesine bagli")
    st["dbs"].append({"name": name, "user": name})
    save(st)
    return {"assigned": name}


def a_db_drop_orphan(p):
    name = p.get("name")
    if not isinstance(name, str) or not FULL_RE.fullmatch(name) or name in SYSTEM_DBS:
        raise HelperError("gecersiz veritabani")
    for o in all_states():
        if any(x["name"] == name for x in o["dbs"]):
            raise HelperError("bu veritabani bir siteye bagli; siteden sil")
    drop_db(name)
    return {"deleted": name}


def dump_to(name, fileobj, gz=True):
    with tempfile.TemporaryFile() as errf:   # boru olsaydı çok uyarı yazan döküm dolu boruda takılabilirdi
        proc = subprocess.Popen(["mariadb-dump", "--single-transaction", "--quick", "--routines",
                                 "--triggers", "--default-character-set=utf8mb4", name],
                                stdout=subprocess.PIPE, stderr=errf)
        try:
            out = gzip.GzipFile(fileobj=fileobj, mode="wb") if gz else fileobj
            shutil.copyfileobj(proc.stdout, out, 1024 * 1024)
            if gz:
                out.close()
        except BaseException:   # ör. disk doldu: döküm süreci geride kalmasın
            proc.kill()
            proc.wait()
            raise
        if proc.wait() != 0:
            errf.seek(0)
            raise HelperError("dump hatasi: " + errf.read().decode("utf-8", "replace")[-400:])


def a_db_export(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    db = owned(st, p.get("name"))
    token, fd = spool_create()
    try:
        with os.fdopen(fd, "wb") as f:
            dump_to(db["name"], f)
    except Exception:
        spool_unlink(token)
        raise
    return {"token": token, "name": f"{db['name']}.sql.gz"}


def a_db_import(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    db = owned(st, p.get("name"))
    token = p.get("token")
    fd = spool_open_read(token)
    return start_job("db_import", f"SQL içe aktarma: {db['name']}", _import_job,
                     d, db["name"], db["user"], fd, token, str(p.get("filename", "")), domain=d)


def _import_job(job, d, name, user, fd, token, filename):
    try:
        with os.fdopen(fd, "rb") as raw:
            head = raw.read(2)
            raw.seek(0)
            src = gzip.GzipFile(fileobj=raw) if head == b"\x1f\x8b" else raw
            job.log(f"{filename or 'dosya'} -> {name} ice aktariliyor"
                    + (" (gzip)" if head == b"\x1f\x8b" else ""))
            try:
                load_sql(name, user, src)
            except HelperError as e:
                if name in (load(d).get("db_locked") or []):
                    raise HelperError("disk kotası dolu: içe aktarma durduruldu. Yer aç ya da paketi yükselt")
                raise HelperError(f"ice aktarma hatasi: {e}")
    finally:
        spool_unlink(token)
    return {"imported": name}


ACTIONS = {
    "db_list": (a_db_list, "free"),
    "db_create": (a_db_create, "lock"),
    "db_delete": (a_db_delete, "lock"),
    "db_password": (a_db_password, "lock"),
    "db_assign": (a_db_assign, "lock"),
    "db_drop_orphan": (a_db_drop_orphan, "lock"),
    "db_export": (a_db_export, "free"),
    "db_import": (a_db_import, "free"),
}
