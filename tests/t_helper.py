import sys
import io, json, os, pwd, secrets, shutil, socket, sys, threading, time, zipfile, gzip

SOCK = os.environ.get("HP_SOCK", "/run/hostpanel/test-manual.sock")
D = "hptest.invalid"
SPOOL = "/opt/hostpanel/data/spool"
HP = pwd.getpwnam("hostpanel")


def _panel_domain():
    try:
        for line in open("/etc/hostpanel/hostpanel.conf"):
            if line.startswith("PANEL_DOMAIN="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "panel.example.com"


PROT = _panel_domain()
fails = 0


def call(_a, **p):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(300)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _a, "params": p}) + "\n").encode())
        return json.loads(s.makefile("rb").readline())


def ok(action, **p):
    global fails
    r = call(action, **p)
    if not r["ok"]:
        fails += 1
        print(f"FAIL {action}: {r['error']}")
        return None
    print(f"ok   {action}")
    return r["data"]


def bad(act, why, **p):
    global fails
    r = call(act, **p)
    if r["ok"]:
        fails += 1
        print(f"FAIL (beklenen hata gelmedi) {act}: {why}")
    else:
        print(f"ok   {act} reddedildi ({why}): {r['error'][:70]}")


def wait(job):
    jid = job["job"]
    for _ in range(600):
        j = call("job_get", id=jid)["data"]
        if j["status"] != "running":
            print(f"     job {j['title']}: {j['status']}")
            if j["status"] != "done":
                print("     " + "\n     ".join(j["log"][-8:]))
            return j
        time.sleep(1)


def spool_put(data):
    tok = secrets.token_urlsafe(24)
    path = os.path.join(SPOOL, tok)
    with open(path, "wb") as f:
        f.write(data)
    os.chown(path, HP.pw_uid, HP.pw_gid)
    os.chmod(path, 0o600)
    return tok


def spool_get(tok):
    path = os.path.join(SPOOL, tok)
    st = os.stat(path)
    assert st.st_uid == HP.pw_uid, "spool sahibi hostpanel degil"
    data = open(path, "rb").read()
    os.unlink(path)
    return data


step = sys.argv[1] if len(sys.argv) > 1 else "all"

if step in ("all", "create"):
    call("site_delete", domain=D, delete_files=True, delete_dbs=True)
    ok("site_create", domain=D, php="8.3")
    bad("site_create", "tekrar", domain=D, php="8.3")
    bad("site_create", "korumali", domain=PROT, php="8.3")
    bad("site_create", "gecersiz", domain="../etc", php="8.3")
    g = ok("site_get", domain=D)
    assert g["backup"]["auto"] is True

if step in ("all", "files"):
    ok("file_op", domain=D, op="mkdir", dir="public_html", name="dir1")
    ok("file_write", domain=D, path="public_html/dir1/a.php", content="<?php echo 'merhaba';\n")
    r = ok("file_op", domain=D, op="read", path="public_html/dir1/a.php")
    assert r["content"].startswith("<?php"), r
    l = ok("file_op", domain=D, op="list", path="public_html")
    assert any(i["name"] == "dir1" for i in l["items"])
    bad("file_op", "dizin disi", domain=D, op="list", path="../../etc")
    bad("file_op", "mutlak yol kacisi", domain=D, op="read", path="/../../../etc/shadow")
    bad("file_op", "korumali dizin", domain=D, op="delete", paths=["public_html"])
    bad("file_op", "o+w", domain=D, op="chmod", path="public_html/dir1/a.php", mode="777")
    ok("file_op", domain=D, op="chmod", path="public_html/dir1/a.php", mode="640")
    # upload
    tok = spool_put(b"hello upload\n")
    ok("file_upload", domain=D, token=tok, dir="public_html", name="up.txt")
    assert not os.path.exists(os.path.join(SPOOL, tok))
    tok = spool_put(b"x")
    bad("file_upload", "var olan", domain=D, token=tok, dir="public_html", name="up.txt")
    bad("file_upload", "gecersiz token", domain=D, token="../../etc/passwd", dir="public_html", name="z")
    # download
    r = ok("file_download", domain=D, path="public_html/up.txt")
    assert spool_get(r["token"]) == b"hello upload\n"
    # zip extract (zip-slip dahil)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pkg/x.txt", "x")
        z.writestr("pkg/sub/y.txt", "y")
    tok = spool_put(buf.getvalue())
    ok("file_upload", domain=D, token=tok, dir="public_html", name="pkg.zip")
    ok("file_op", domain=D, op="extract", path="public_html/pkg.zip")
    r = ok("file_op", domain=D, op="read", path="public_html/pkg/sub/y.txt")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../../evil.txt", "evil")
    tok = spool_put(buf.getvalue())
    ok("file_upload", domain=D, token=tok, dir="public_html", name="evil.zip")
    bad("file_op", "zip-slip", domain=D, op="extract", path="public_html/evil.zip")
    ok("file_op", domain=D, op="compress", dir="public_html", name="arsiv", paths=["public_html/pkg"])
    ok("file_op", domain=D, op="rename", path="public_html/up.txt", name="up2.txt")
    ok("file_op", domain=D, op="copy", paths=["public_html/up2.txt"], dest="public_html/dir1")
    ok("file_op", domain=D, op="move", paths=["public_html/dir1/up2.txt"], dest="public_html/pkg")
    s = ok("file_op", domain=D, op="search", path="", q="up2")
    assert len(s["items"]) == 2, s
    ok("file_op", domain=D, op="delete", paths=["public_html/evil.zip", "public_html/pkg.zip"])
    # symlink kaçışı: site kullanıcısı /etc/shadow'a link koysa bile okunamamalı
    os.symlink("/etc/shadow", f"/var/www/{D}/public_html/sh")
    bad("file_op", "symlink kacisi", domain=D, op="read", path="public_html/sh")
    bad("file_download", "symlink indirme", domain=D, path="public_html/sh")
    ok("file_op", domain=D, op="delete", paths=["public_html/sh"])
    assert os.path.exists("/etc/shadow")
    st = os.stat(f"/var/www/{D}/public_html/dir1/a.php")
    assert pwd.getpwuid(st.st_uid).pw_name.startswith("s_"), "dosya sahibi site kullanicisi degil"

if step in ("all", "db"):
    r = ok("db_create", domain=D, name="app")
    print("     ", r)
    bad("db_create", "tekrar", domain=D, name="app")
    bad("db_create", "gecersiz ad", domain=D, name="a-b;drop")
    bad("db_create", "kotu sifre", domain=D, name="app2", password="kisa'")
    ok("db_password", domain=D, name=r["name"])
    tok = spool_put(gzip.compress(b"CREATE TABLE t1 (id int primary key, v varchar(20));\nINSERT INTO t1 VALUES (1,'bir'),(2,'iki');\n"))
    wait(ok("db_import", domain=D, name=r["name"], token=tok, filename="x.sql.gz"))
    l = ok("db_list", domain=D)
    assert l and l[0]["tables"] == 1, l
    e = ok("db_export", domain=D, name=r["name"])
    sqltext = gzip.decompress(spool_get(e["token"])).decode()
    assert "INSERT INTO `t1`" in sqltext and "CREATE DATABASE" not in sqltext

if step in ("all", "db"):
    # 2.12.6: gelen SQL yalnızca kendi veritabanında, sitenin kendi kullanıcısıyla çalışır
    import subprocess
    def root_sql(q):
        return subprocess.run(["mariadb", "-NBe", q], capture_output=True, text=True).stdout.strip()
    def sure(name, cond, info=""):
        global fails
        if cond: print(f"ok   {name}")
        else:
            fails += 1; print(f"FAIL {name} {info}")
    def imp(db, text):
        return wait(ok("db_import", domain=D, name=db, token=spool_put(text.encode()), filename="x.sql"))
    def login(user, pw):
        return subprocess.run(["mariadb", "--no-defaults", "-u", user, "-NBe", "SELECT 1", user], capture_output=True,
                              text=True, env={"PATH": "/usr/bin:/bin", "MYSQL_PWD": pw}).returncode == 0
    a = "hptest_app"
    sure("yetki yalnizca kendi veritabanina", root_sql(f"SELECT Db FROM mysql.db WHERE User='{a}'") == r"hptest\\_app",
         root_sql(f"SELECT Db FROM mysql.db WHERE User='{a}'"))
    bad("db_create", "hak dolu", domain=D, name="fazla", limits=[{"max": 1, "sites": [D, "yok.invalid"]}])
    b = ok("db_create", domain=D, name="ikinci")
    j = imp(a, f"CREATE TABLE `{b['name']}`.`olmamali` (id int);\n")
    sure("baska veritabanina yazan SQL reddedildi", j["status"] == "failed" and "denied" in " ".join(j["log"]), j["log"])
    sure("diger veritabani degismedi", root_sql(f"SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='{b['name']}'") == "0")
    pw = ok("db_password", domain=D, name=a)["password"]
    auth = root_sql(f"SHOW CREATE USER '{a}'@'localhost'")
    j = imp(a, "/*!50013 SET @x=1 */;\nCREATE TABLE d1 (id int, v varchar(60));\n"
               "INSERT INTO d1 VALUES (1,'CREATE DEFINER=`veri`@`satiri` kalir');\n"
               "/*!50003 CREATE*/ /*!50017 DEFINER=`eski`@`%`*/ /*!50003 TRIGGER tr1 BEFORE INSERT ON d1 FOR EACH ROW SET NEW.id=NEW.id+1 */;\n"
               "CREATE DEFINER=`eski`@`localhost` SQL SECURITY DEFINER VIEW v1 AS SELECT * FROM d1;\n")
    sure("baska sunucunun dokumu (view + trigger) ice aktarildi", j["status"] == "done", j["log"])
    own = root_sql(f"SELECT DEFINER FROM information_schema.VIEWS WHERE TABLE_SCHEMA='{a}' UNION "
                   f"SELECT DEFINER FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA='{a}'")
    sure("nesnelerin sahibi site kullanicisi", own == f"{a}@localhost", own)
    sure("veri satirina dokunulmadi", "DEFINER=`veri`" in root_sql(f"SELECT v FROM {a}.d1"))
    sure("site sifresi calismaya devam ediyor, gecici giris kaldirildi",
         login(a, pw) and root_sql(f"SHOW CREATE USER '{a}'@'localhost'") == auth)
    # eski kurulumdan kalan yetki geçişte düzelir
    sys.path.insert(0, os.environ["HP_T"])
    import hp_db
    root_sql(rf"REVOKE ALL PRIVILEGES ON `hptest\_app`.* FROM '{a}'@'localhost'; GRANT ALL PRIVILEGES ON `{a}`.* TO '{a}'@'localhost'")
    r = hp_db.fix_grants()
    sure("eski yetki duzeltildi", a in r["fixed"] and root_sql(f"SELECT Db FROM mysql.db WHERE User='{a}'") == r"hptest\\_app"
         and login(a, pw) and not hp_db.fix_grants()["fixed"], r)
    root_sql(f"DROP VIEW {a}.v1; DROP TABLE {a}.d1")
    ok("db_delete", domain=D, name=b["name"])

if step in ("all", "cron"):
    j = ok("cron_add", domain=D, schedule="*/5 * * * *", command="php /var/www/hptest.invalid/public_html/dir1/a.php")
    bad("cron_add", "yeni satir", domain=D, schedule="* * * * *", command="echo a\n* * * * * root x")
    bad("cron_add", "kotu zaman", domain=D, schedule="* * *", command="echo")
    ok("cron_toggle", domain=D, id=j["id"])
    os.system(f"crontab -l -u $(python3 -c \"import hashlib;print('s_'+hashlib.sha1(b'{D}').hexdigest()[:10])\") | tail -2")
    ok("cron_delete", domain=D, id=j["id"])

if step in ("all", "site"):
    ok("site_set_ini", domain=D, ini={"memory_limit": "256M", "date.timezone": "Europe/Istanbul"})
    bad("site_set_ini", "enjeksiyon", domain=D, ini={"memory_limit": "1M\nphp_admin_value[x]=1"})
    ok("site_set_hardening", domain=D, block_exec=False)
    ok("site_set_hardening", domain=D, block_exec=True)
    ok("site_set_php", domain=D, php="8.4")
    ok("site_set_php", domain=D, php="8.3")
    ok("nginx_custom_save", domain=D, content="client_max_body_size 128m;\nlocation /x { return 204; }\n")
    bad("nginx_custom_save", "fastcgi_pass", domain=D, content="location /y { fastcgi_pass unix:/x; }")
    bad("nginx_custom_save", "PHP_VALUE", domain=D, content='fastcgi_param PHP_VALUE "x";')
    bad("nginx_custom_save", "tirnakli direktif", domain=D, content='location /z { "alias" /etc/; }')
    bad("nginx_custom_save", "kacisli direktif", domain=D, content="ro\\ot /etc;")
    ok("nginx_custom_save", domain=D, content='add_header Content-Security-Policy "default-src \'self\'; img-src \'self\';";\nclient_max_body_size 128m;\nlocation /x { return 204; }\n')
    bad("nginx_custom_save", "nginx -t hatasi", domain=D, content="bozuk_direktif on;")
    os.system(f"curl -s -o /dev/null -w '     http /x -> %{{http_code}}\\n' --resolve {D}:80:127.0.0.1 http://{D}/x")
    os.system(f"curl -s -w '     php -> %{{http_code}}\\n' --resolve {D}:80:127.0.0.1 http://{D}/dir1/a.php")
    ok("log_tail", domain=D, kind="access", lines=20)
    # site sahibi logs dizinini baska yere yonlendirirse helper (root) oradan okumaz
    _b = f"/var/www/{D}"
    os.makedirs("/tmp/hp-gizli", exist_ok=True); open("/tmp/hp-gizli/php-error.log", "w").write("GIZLI")
    os.rename(f"{_b}/logs", f"{_b}/logs.asil"); os.symlink("/tmp/hp-gizli", f"{_b}/logs")
    _r = call("log_tail", domain=D, kind="php", lines=20)
    os.unlink(f"{_b}/logs"); os.rename(f"{_b}/logs.asil", f"{_b}/logs"); shutil.rmtree("/tmp/hp-gizli")
    if "GIZLI" in json.dumps(_r):
        fails += 1; print("FAIL log dizini linki izlendi")
    else:
        print("ok   log dizini linki izlenmez")
    ok("dns_check", domain=D)

if step in ("all", "ext"):
    import subprocess
    def http(host, path="/", auth=None):
        cmd = ["curl", "-s", "-o", "/tmp/hp-body", "-w", "%{http_code} %{redirect_url}", "--resolve", f"{host}:80:127.0.0.1", f"http://{host}{path}"]
        if auth: cmd[1:1] = ["-u", auth]
        out = subprocess.run(cmd, capture_output=True, text=True).stdout.split(" ", 1)
        return out[0], (out[1] if len(out) > 1 else ""), open("/tmp/hp-body", errors="replace").read()
    def expect(name, cond, info=""):
        global fails
        if cond: print(f"ok   {name}")
        else:
            fails += 1; print(f"FAIL {name} {info}")
    ok("file_write", domain=D, path="public_html/index.html", content="ANA-ICERIK\n")
    # root'un sahiplik ayarı da linki izlememeli (geri yükleme/klonlama sırasında dizin linkle değiştirilirse)
    sys.path.insert(0, os.environ.get("HP_T", "/opt/hostpanel-src/helper"))
    import hp_core
    os.makedirs("/tmp/hp-link/hedef", 0o700, exist_ok=True); os.symlink("/tmp/hp-link/hedef", "/tmp/hp-link/public_html")
    try:
        hp_core.web_dir_perms("/tmp/hp-link/public_html"); izledi = True
    except hp_core.HelperError:
        izledi = False
    s_ = os.stat("/tmp/hp-link/hedef")
    expect("izin ayari sembolik linki izlemez", not izledi and s_.st_gid == 0 and s_.st_mode & 0o777 == 0o700, s_)
    hp_core.web_dir_perms("/tmp/hp-link/hedef"); s_ = os.stat("/tmp/hp-link/hedef")
    expect("izin ayari gercek dizinde calisir", s_.st_gid == pwd.getpwnam("www-data").pw_gid and s_.st_mode & 0o777 == 0o750, s_)
    shutil.rmtree("/tmp/hp-link")
    # 2.12.6: nginx, sahibi farklı bir dosyayı gösteren sembolik linki izlemez
    pub, owner_ = f"/var/www/{D}/public_html", pwd.getpwnam(ok("site_get", domain=D)["user"])
    other = "/var/www/html/hp-test-baska.txt"
    os.makedirs("/var/www/html", exist_ok=True)
    open(other, "w").write("BASKASININ")
    for ln, target in (("kendi.txt", f"{pub}/index.html"), ("baska.txt", other)):
        os.symlink(target, f"{pub}/{ln}"); os.lchown(f"{pub}/{ln}", owner_.pw_uid, owner_.pw_gid)
    c, _, body = http(D, "/kendi.txt")
    expect("sitenin kendi sembolik linki calisir", c == "200" and "ANA-ICERIK" in body, c)
    c, _, body = http(D, "/baska.txt")
    expect("baskasinin dosyasini gosteren link sunulmaz", c != "200" and "BASKASININ" not in body, c)
    for f_ in (f"{pub}/kendi.txt", f"{pub}/baska.txt", other):
        os.unlink(f_)
    sys.path.insert(0, os.environ["HP_T"])
    import hp_sites
    vh = f"/etc/nginx/sites-available/{D}"
    full = open(vh).read()
    open(vh, "w").write(full.replace(hp_sites.SYMLINK_GUARD + "\n", ""))
    changed = hp_sites.refresh_vhosts()
    expect("eski vhost gecisle yenilendi", D in changed and hp_sites.refresh_vhosts() == [] and hp_sites.SYMLINK_GUARD in open(vh).read()
           and not hp_sites.refresh_vhosts(), changed)
    bad("nginx_custom_save", "koruma kapatilamaz", domain=D, content="disable_symlinks off;")
    ok("alias_add", domain=D, name="hpalias.invalid", mode="serve")
    ok("alias_add", domain=D, name="hpredir.invalid", mode="redirect")
    bad("alias_add", "tekrar", domain=D, name="hpalias.invalid", mode="serve")
    bad("alias_add", "korumali", domain=D, name=PROT, mode="serve")
    others = [x["domain"] for x in call("site_list")["data"] if x["domain"] != D]
    if others:
        bad("alias_add", "baska site", domain=D, name=others[0], mode="serve")
    bad("alias_add", "kendi www", domain=D, name=f"www.{D}", mode="serve")
    bad("alias_add", "gecersiz mod", domain=D, name="x1.invalid", mode="proxy")
    time.sleep(0.5)
    c, loc, body = http("hpalias.invalid")
    expect("alias ayni icerigi sunar", c == "200" and "ANA-ICERIK" in body, c)
    c, loc, body = http("hpredir.invalid", "/yol?a=1")
    expect("yonlendirme alias 301", c == "301" and loc == f"http://{D}/yol?a=1", f"{c} {loc}")
    usr = call("site_get", domain=D)["data"]["user"]
    left = subprocess.Popen(["runuser", "-u", usr, "--", "sleep", "300"])
    time.sleep(0.3)
    ok("site_suspend", domain=D, suspended=True, note="test")
    time.sleep(0.5)
    expect("askida sitenin suren islemi de biter", subprocess.run(["pgrep", "-u", usr, "-x", "sleep"], capture_output=True).returncode == 1)
    left.wait(5)
    c, loc, body = http(D, "/herhangi")
    expect("askida site 503 + bakim sayfasi", c == "503" and "hizmet dışı" in body, c)
    c, loc, body = http("hpalias.invalid")
    expect("askida alias da 503", c == "503", c)
    ok("site_suspend", domain=D, suspended=False)
    time.sleep(0.5)
    c, loc, body = http(D)
    expect("yeniden yayinda 200", c == "200" and "ANA-ICERIK" in body, c)
    ok("file_op", domain=D, op="mkdir", dir="public_html", name="gizli")
    ok("file_write", domain=D, path="public_html/gizli/index.php", content="<?php echo 'KORUMALI-PHP';\n")
    ok("file_write", domain=D, path="public_html/gizli/.env", content="SECRET=1\n")
    ok("protect_add", domain=D, path="/gizli", user="ali", password="AliSifre123")
    bad("protect_add", "kotu yol", domain=D, path="/../etc", user="x", password="12345678")
    bad("protect_add", "gizli segment", domain=D, path="/a/.git", user="x", password="12345678")
    bad("protect_add", "kisa sifre", domain=D, path="/gizli", user="x", password="123")
    time.sleep(0.5)
    c, _, _ = http(D, "/gizli/")
    expect("korumali dizin sifresiz 401", c == "401", c)
    c, _, _ = http(D, "/gizli")
    expect("korumali dizin / eklemeden 301", c == "301", c)
    c, _, body = http(D, "/gizli/", "ali:AliSifre123")
    expect("dogru sifreyle PHP calisir", c == "200" and "KORUMALI-PHP" in body, f"{c} {body[:80]}")
    c, _, _ = http(D, "/gizli/", "ali:yanlis")
    expect("yanlis sifre 401", c == "401", c)
    c, _, _ = http(D, "/gizli/.env", "ali:AliSifre123")
    expect("korumali dizinde dotfile 403", c == "403", c)
    bad("protect_user_delete", "son kullanici", domain=D, id=ok("site_get", domain=D)["protected"][0]["id"], user="ali")
    ok("protect_add", domain=D, path="/gizli", user="veli", password="VeliSifre123")
    pid = ok("site_get", domain=D)["protected"][0]["id"]
    ok("protect_user_delete", domain=D, id=pid, user="ali")
    c, _, _ = http(D, "/gizli/", "ali:AliSifre123")
    expect("silinen kullanici 401", c == "401", c)
    c, _, _ = http(D, "/gizli/", "veli:VeliSifre123")
    expect("yeni kullanici 200", c == "200", c)
    ok("protect_delete", domain=D, id=pid)
    time.sleep(0.5)
    c, _, body = http(D, "/gizli/")
    expect("koruma kalkinca 200", c == "200" and "KORUMALI-PHP" in body, c)
    ok("site_pool", domain=D, max_children=3, idle_timeout=15, max_requests=200, request_timeout=60)
    pool = open(f"/etc/php/8.3/fpm/hostpanel.d/{ok('site_get', domain=D)['user']}.conf").read()
    expect("havuz ayari yazildi", "pm.max_children = 3" in pool and "request_terminate_timeout = 60s" in pool)
    bad("site_pool", "sinir disi", domain=D, max_children=999)
    # PHP yeniden yüklenirken süren istek yarıda kesilmemeli; panel de yükleme bitmeden dönmemeli
    slow = f"/var/www/{D}/public_html/yavas.php"
    with open(slow, "w") as fh:
        fh.write("<?php $t = microtime(true) + 3; while (microtime(true) < $t) usleep(5000); echo 'YAVAS-TAMAM';")
    os.chmod(slow, 0o644)
    got = {}
    th = threading.Thread(target=lambda: got.update(r=http(D, "/yavas.php")))
    th.start()
    time.sleep(1)
    t0 = time.time()
    ok("site_pool", domain=D, max_children=4, idle_timeout=15, max_requests=200, request_timeout=60)
    took = time.time() - t0
    c, _, body = http(D, "/")
    th.join()
    expect("yeniden yuklemede suren istek kesilmez", got["r"][0] == "200" and "YAVAS-TAMAM" in got["r"][2], got["r"][0])
    expect("yukleme bitince site hemen yanit verir", c == "200" and took < 12, f"{c} {took:.1f} sn")
    # site başına PHP servisi
    U = ok("site_get", domain=D)["user"]
    unit = f"hostpanel-php8.3@{U}"

    def sh(cmd):
        return os.popen(cmd).read().strip()

    def pid(n):
        return sh(f"systemctl show -p MainPID --value {n}")
    expect("site servisi calisir ve acilista baslar",
           sh(f"systemctl is-active {unit}; systemctl is-enabled {unit}").split() == ["active", "enabled"])
    a, m = pid(unit), pid("php8.3-fpm")
    ok("site_pool", domain=D, max_children=3, idle_timeout=15, max_requests=200, request_timeout=60)
    expect("site ayari ana PHP servisine dokunmaz", pid("php8.3-fpm") == m and pid(unit) == a
           and "Reloading" not in sh("journalctl -u php8.3-fpm --since '-1 sec' -o cat"))
    got.clear()
    th = threading.Thread(target=lambda: got.update(r=http(D, "/yavas.php")))
    th.start()
    time.sleep(1)
    r = call("service_action", name=unit, action="restart")
    expect("site servisi panelden yeniden baslatilir", r["ok"], r)
    th.join()
    expect("servis yeniden baslarken suren istek kesilmez", "YAVAS-TAMAM" in got["r"][2], got["r"][0])
    expect("servis yeniden basladi", pid(unit) != a and http(D, "/")[0] == "200")
    bad("service_action", "olmayan site", name="hostpanel-php8.3@yok", action="restart")
    # PHP paketi güncellemesi ana servisi yeniden başlatır ya da durdurup açar; site servisi onu izlemeli
    ok("site_set_php", domain=D, php="8.2")
    u2 = f"hostpanel-php8.2@{U}"
    expect("surum degisince eski servis kapanir",
           sh(f"systemctl is-active {unit}") == "inactive" and sh(f"systemctl is-active {u2}") == "active")
    a = pid(u2)
    call("service_action", name="php8.2-fpm", action="restart")
    time.sleep(1)
    expect("ana servis yeniden baslayinca site servisi de baslar", pid(u2) not in (a, "0") and http(D, "/yavas.php")[0] == "200")
    os.system("systemctl stop php8.2-fpm")
    time.sleep(0.5)
    off = sh(f"systemctl is-active {u2}")
    os.system("systemctl start php8.2-fpm")
    time.sleep(1)
    expect("ana servis durup acilinca site servisi de acilir", off == "inactive" and http(D, "/yavas.php")[0] == "200", off)
    ok("site_set_php", domain=D, php="8.3")
    # eski düzenden (ortak havuz) geçiş
    sn, legacy = f"/etc/nginx/hostpanel/php/{D}.conf", f"/etc/php/8.3/fpm/pool.d/{U}.conf"
    os.system(f"systemctl disable --now {unit} 2>/dev/null")
    os.unlink(f"/etc/php/8.3/fpm/hostpanel.d/{U}.conf")
    with open(legacy, "w") as fh:
        fh.write(f"[{U}]\nuser={U}\ngroup={U}\nlisten=/run/php/php8.3-fpm-{U}.sock\nlisten.owner=www-data\n"
                 "pm=ondemand\npm.max_children=5\n")
    with open(sn, "w") as fh:
        fh.write(f"fastcgi_pass unix:/run/php/php8.3-fpm-{U}.sock;\n")
    os.system("systemctl reload php8.3-fpm; systemctl reload nginx")
    for _ in range(30):    # takımlar aynı anda çalışırken PHP'nin yeniden yüklenmesi uzayabilir
        time.sleep(0.5)
        if "YAVAS-TAMAM" in http(D, "/yavas.php")[2]:
            break
    expect("eski duzen kuruldu", "YAVAS-TAMAM" in http(D, "/yavas.php")[2])
    codes, stop = [], threading.Event()
    with open(f"/var/www/{D}/public_html/hiz.php", "w") as fh:
        fh.write("<?php echo 'HIZ';")
    os.chmod(f"/var/www/{D}/public_html/hiz.php", 0o644)

    def probe():
        while not stop.is_set():
            codes.append(http(D, "/hiz.php")[0])
            time.sleep(0.03)
    th = threading.Thread(target=probe)
    th.start()
    out = sh(f"cd {os.environ['HP_T']} && python3 -c 'import hp_sites; print(hp_sites.split_pools())' 2>&1")
    n = len(codes)
    ok("site_set_php", domain=D, php="8.2")
    ok("site_set_php", domain=D, php="8.3")
    stop.set()
    th.join()
    expect("surum degisirken kesinti yok", len(codes) > n + 5 and set(codes[n:]) == {"200"}, f"{len(codes) - n} istek {set(codes[n:])}")
    codes = codes[:n]
    expect("gecis siteyi tasidi", D in out and not os.path.exists(legacy) and f"php8.3-site-{U}.sock" in open(sn).read(), out)
    expect("gecis sirasinda kesinti yok", len(codes) > 5 and set(codes) == {"200"}, f"{len(codes)} istek {set(codes)}")
    expect("gecis sonrasi servis calisir", sh(f"systemctl is-active {unit}") == "active")
    out = sh(f"cd {os.environ['HP_T']} && python3 -c 'import hp_sites; print(hp_sites.split_pools())' 2>&1")
    expect("ikinci gecis bir sey yapmaz", out == "[]", out)
    os.unlink(f"/var/www/{D}/public_html/hiz.php")
    os.unlink(slow)
    st = ok("site_stats", domain=D, days=7, refresh=True)
    expect("istatistik istekleri sayar", st and st["requests"] >= 10 and st["visitors"] >= 1, st and st["requests"])
    g = ok("site_get", domain=D)
    expect("yeni sitede web varsayilanlari", g["web"] == {"gzip": True, "cache": True, "headers": True, "hsts": False}, g["web"])
    subprocess.run(["curl", "-s", "-o", "/dev/null", "--resolve", f"{D}:80:127.0.0.1", f"http://{D}/"])
    ok("file_write", domain=D, path="public_html/app.css", content="body{color:red}\n" * 100)
    time.sleep(0.3)
    hdr = subprocess.run(["curl", "-s", "-D-", "-o", "/dev/null", "-H", "Accept-Encoding: gzip", "--resolve", f"{D}:80:127.0.0.1", f"http://{D}/app.css"], capture_output=True, text=True).stdout.lower()
    expect("css: gzip + onbellek + guvenlik basligi", "content-encoding: gzip" in hdr and "cache-control: public" in hdr and "x-content-type-options: nosniff" in hdr, hdr[:400])
    hdr = subprocess.run(["curl", "-s", "-D-", "-o", "/dev/null", "--resolve", f"{D}:80:127.0.0.1", f"http://{D}/"], capture_output=True, text=True).stdout.lower()
    expect("html: guvenlik basliklari", "x-frame-options: sameorigin" in hdr and "strict-transport" not in hdr, hdr[:300])
    bad("site_web", "https olmadan hsts", domain=D, gzip=True, cache=True, headers=True, hsts=True)
    ok("site_web", domain=D, gzip=False, cache=False, headers=False, hsts=False)
    time.sleep(0.3)
    hdr = subprocess.run(["curl", "-s", "-D-", "-o", "/dev/null", "-H", "Accept-Encoding: gzip", "--resolve", f"{D}:80:127.0.0.1", f"http://{D}/app.css"], capture_output=True, text=True).stdout.lower()
    expect("ayarlar kapaninca basliklar yok", "x-content-type-options" not in hdr and "cache-control: public" not in hdr, hdr[:300])
    ok("site_web", domain=D, gzip=True, cache=True, headers=True, hsts=False)
    ok("alias_delete", domain=D, name="hpredir.invalid")
    ok("protect_add", domain=D, path="/kalici", user="ali", password="AliSifre123")

if step in ("all", "backup"):
    j = wait(ok("backup_create", domain=D, note="test"))
    bl = ok("backup_list", domain=D)
    print("     ", [(b["name"], b["size"], b["dbs"]) for b in bl])
    name = bl[0]["name"]
    ok("file_op", domain=D, op="delete", paths=["public_html/dir1"])
    os.system("mariadb -e 'DROP TABLE hptest_app.t1'")
    wait(ok("backup_restore", domain=D, name=name, files=True, dbs=True))
    r = ok("file_op", domain=D, op="read", path="public_html/dir1/a.php")
    out = os.popen("mariadb -N -e 'SELECT COUNT(*) FROM hptest_app.t1'").read().strip()
    assert out == "2", out
    print("     geri yukleme dogrulandi (dosya + tablo)")
    st = os.stat(f"/var/www/{D}/public_html/dir1/a.php")
    assert pwd.getpwuid(st.st_uid).pw_name.startswith("s_")
    d = ok("backup_download", domain=D, name=name)
    assert len(spool_get(d["token"])) == bl[0]["size"]
    ok("backup_settings", domain=D, auto=True, keep=3)
    bad("backup_delete", "gecersiz ad", domain=D, name="../../x")

def fake_smtp(port, box):
    """Basit SMTP sunucusu (testler için): gelen mesajları box listesine ekler."""
    import threading
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(5)

    def handle(c):
        f = c.makefile("rwb")
        w = lambda s: (f.write(s.encode() + b"\r\n"), f.flush())  # noqa: E731
        w("220 test")
        data, rcpt = None, []
        while True:
            line = f.readline()
            if not line:
                break
            cmd = line.decode(errors="replace").strip()
            if data is not None:
                if cmd == ".":
                    box.append({"rcpt": rcpt, "data": "\n".join(data)})
                    data = None
                    w("250 ok")
                else:
                    data.append(cmd)
                continue
            u = cmd.upper()
            if u.startswith("EHLO"):
                w("250-test")
                w("250 AUTH PLAIN LOGIN")
            elif u.startswith("AUTH"):
                w("235 ok")
            elif u.startswith("RCPT"):
                rcpt.append(cmd)
                w("250 ok")
            elif u == "DATA":
                data = []
                w("354 go")
            elif u == "QUIT":
                w("221 bye")
                break
            else:
                w("250 ok")
        c.close()

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=handle, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv


if step in ("all", "v25"):
    # --- güncelleme ---
    st = ok("update_status")
    assert st["version"] and "supported" in st, st
    print("     surum", st["version"], "behind", st.get("behind"), "dirty", st.get("dirty"))
    lg = ok("update_log")
    assert "running" in lg and isinstance(lg["log"], list)
    c = ok("update_cached")
    assert "version" in c
    # --- bildirimler ---
    box = []
    srv = fake_smtp(2525, box)
    bad("notify_save", "gecersiz alici", enabled=True, to="yanlis", events={}, smtp={"host": "127.0.0.1"})
    bad("notify_save", "smtp yok", enabled=True, to="a@b.com", events={}, smtp={"host": ""})
    bad("notify_save", "gecersiz host", enabled=False, to="", events={}, smtp={"host": "a b;c"})
    ok("notify_save", enabled=True, to="yonetici@example.com, ikinci@example.com", disk_pct=10,
       events={"ssl": True, "disk": True, "service": True, "backup": True, "update": False, "login": True},
       smtp={"host": "127.0.0.1", "port": 2525, "security": "none", "user": "u@example.com",
             "password": "GizliSmtp123", "from": "panel@example.com", "verify": True})
    g = ok("notify_get")
    assert g["conf"]["smtp"]["password"] == "" and g["conf"]["smtp"]["has_password"], "sifre sizdi"
    assert g["conf"]["to"] == ["yonetici@example.com", "ikinci@example.com"]
    ok("notify_test")
    time.sleep(0.5)
    assert box and "Test bildirimi" in box[-1]["data"] and len(box[-1]["rcpt"]) == 2, box
    print("     test e-postasi alindi (2 alici)")
    ok("notify_event", kind="login", user="tester", ip="203.0.113.9", ua="Test\r\nBcc: x@y")
    for _ in range(30):
        if len(box) >= 2:
            break
        time.sleep(0.2)
    assert len(box) >= 2 and "203.0.113.9" in box[-1]["data"] and "Bcc: x@y" not in box[-1]["data"].split("\n\n")[0], box[-1]
    print("     giris bildirimi alindi (baslik enjeksiyonu yok)")
    bad("notify_event", "gecersiz olay", kind="hack")
    r = ok("notify_check")
    print("     kontrol:", r["problems"])
    # şifre boş bırakılınca korunur
    ok("notify_save", enabled=False, to="yonetici@example.com", events={}, disk_pct=15,
       smtp={"host": "127.0.0.1", "port": 2525, "security": "none", "password": ""})
    assert ok("notify_get")["conf"]["smtp"]["has_password"], "bos sifre eskisini silmemeli"
    n = len(box)
    ok("notify_event", kind="login", user="tester", ip="1.1.1.1")
    time.sleep(1)
    assert len(box) == n, "kapaliyken gonderilmemeli"
    g = ok("notify_get")
    assert g["log"] and g["log"][0]["ok"], g["log"][:1]
    srv.close()
    # bağlantı hatası düzgün mesaj vermeli
    ok("notify_save", enabled=True, to="a@example.com", events={}, smtp={"host": "127.0.0.1", "port": 2599, "security": "none", "from": "p@example.com"})
    bad("notify_test", "smtp kapali", )
    ok("notify_save", enabled=False, to="", events={}, smtp={"host": ""})
    # --- uzak yedek (yerel test hedefi) ---
    rdir = "/tmp/hp-remote-test"
    os.system(f"rm -rf {rdir}; mkdir -m 700 -p {rdir}")
    bad("remote_save", "gecersiz tur", type="ftp", enabled=True)
    bad("remote_save", "gecersiz bucket", type="s3", enabled=True, s3={"bucket": "A_B", "access_key": "abcd", "secret_key": "abcd", "endpoint": "https://x.example.com"})
    bad("remote_save", "endpoint gerekli", type="s3", enabled=True, s3={"provider": "Other", "bucket": "yedek", "access_key": "abcd", "secret_key": "abcd"})
    bad("remote_save", "gecersiz klasor", type="local", enabled=True, path="../x", local={"dir": rdir})
    bad("remote_save", "sftp host", type="sftp", enabled=True, sftp={"host": "a;b", "user": "x"})
    ok("remote_save", type="s3", enabled=False, path="yedek", keep_days=30,
       s3={"provider": "Cloudflare", "endpoint": "https://abc.r2.cloudflarestorage.com", "region": "auto",
           "bucket": "yedekler", "access_key": "AKIA1234", "secret_key": "CokGizliAnahtar123"})
    g = ok("remote_get")
    assert g["s3"]["secret_key"] == "" and g["s3"]["has_secret"] and g["pubkey"].startswith("ssh-ed25519"), "s3 gizli sizdi"
    ok("remote_save", type="sftp", enabled=False, path="yedek", sftp={"host": "yedek.example.com", "user": "hp", "auth": "password", "password": "SftpSifre99"})
    g = ok("remote_get")
    assert g["sftp"]["pass"] == "" and g["sftp"]["has_pass"]
    conf_pass = json.load(open(os.environ["HP_CONF_DIR"] + "/remote.json"))["sftp"]["pass"]
    assert conf_pass and "SftpSifre99" not in conf_pass, "sftp sifresi duz metin saklanmamali"
    ok("remote_save", type="local", enabled=True, path="sunucu1", keep_days=30, local={"dir": rdir})
    t = ok("remote_test")
    print("     uzak test:", t)
    j = wait(ok("remote_sync"))
    assert j["status"] == "done", j["log"][-5:]
    up = [f for f in os.popen(f"find {rdir}/sunucu1 -name '*.tar.gz'").read().split()]
    assert any(f"/{D}/" in f for f in up), up
    assert not any("/_deploy/" in f or "/_system/" in f for f in up), "deploy yedekleri gitmemeli"
    print(f"     {len(up)} arsiv uzağa kopyalandi")
    lst = ok("remote_list")["files"]
    mine = [f for f in lst if f["path"].startswith(D + "/")]
    assert mine, lst[:3]
    bad("remote_fetch", "gecersiz yol", path="../../etc/passwd.tar.gz")
    bad("remote_fetch", "gecersiz yol 2", path=f"{D}/../x.tar.gz")
    jb = call("remote_fetch", path=mine[0]["path"])
    if jb["ok"]:
        j = wait(jb["data"])
        assert j["status"] == "failed" and "zaten var" in "\n".join(j["log"]), j["log"][-3:]
        print("ok   remote_fetch mevcut yedegi ezmedi")
    name = mine[0]["path"].split("/", 1)[1]
    ok("backup_delete", domain=D, name=name)
    j = wait(ok("remote_fetch", path=mine[0]["path"]))
    assert j["status"] == "done", j["log"]
    assert any(b["name"] == name for b in ok("backup_list", domain=D)), "indirilen yedek listede yok"
    print("     uzak yedek sunucuya indirildi ve listede")
    st = os.stat(f"/var/backups/hostpanel/{D}/{name}")
    assert oct(st.st_mode & 0o777) == "0o600", oct(st.st_mode)
    ok("remote_save", type="local", enabled=False, path="sunucu1", local={"dir": rdir})
    bad("remote_sync", "kapali")
    os.system(f"rm -rf {rdir}")

if step in ("all", "sys"):
    s = ok("sys_status", docker=True)
    print("     cpu", s["cpu"], "servis", len(s["services"]), "konteyner", len(s["containers"] or []))
    ok("php_status")
    out = os.popen(f"""cd {os.environ['HP_T']} && python3 - <<'PY' 2>&1
import hp_system as h, hp_notify as n
G = 1024 ** 3
v = "nr_free_pages 5\\nballoon_inflate 59879092\\nballoon_deflate 58558322\\nballoon_migrate 7\\n"
assert h.ballooned(v) == 1320770 * 4096 and h.ballooned("nr_free_pages 5\\n") == 0 and h.ballooned("balloon_inflate 1\\nballoon_deflate 9\\n") == 0
assert h.balloon_high(8 * G, 2 * G) and not h.balloon_high(8 * G, 2 * G - 1) and not h.balloon_high(0, 0)
for taken, want in ((5 * G, 1), (0, 0)):
    h.ballooned = lambda: taken
    h._meminfo = lambda: {{"MemTotal": 8 * G}}
    assert len([x for x in n.checks() if x[0] == "memory"]) == want
print("TAMAM")
PY""").read()
    if s["mem_host"] < 0 or s["mem_host"] >= s["mem_total"] or out.strip() != "TAMAM":
        print("FAIL VMware bellek olcumu", s["mem_host"], out[-600:])
        fails += 1
    else:
        print("ok   VMware'in geri aldigi bellek ayri olculur, yuksekse bildirilir")
    ok("security_status")
    ok("job_list")
    ok("server_info")
    out = os.popen(f"""cd {os.environ['HP_T']} && python3 - <<'PY' 2>&1
import hp_system as h
M = "hostpanel-webmail"
def names(state, enabled):
    def run(cmd, **k):
        if cmd[1] == "is-active":
            return 0, "\\n".join(state if x == M else "active" for x in cmd[2:])
        if cmd[1] == "is-enabled":
            return (0 if enabled else 1), ""
        return 0, "x.service"
    h.run = run
    return M in [x["name"] for x in h._service_states()]
print(names("inactive", False), names("inactive", True), names("failed", False), names("active", True))
PY""").read().strip()
    expect("kullanilmayan e-posta servisi arizali gorunmez, durmus/cokmus olan gorunur", out == "False True True True", out)
    bad("service_action", "izinsiz", name="ssh", action="stop")

if step in ("wp",):
    ok("file_op", domain=D, op="delete", paths=["public_html/" + n for n in ("dir1", "pkg", "arsiv.zip", "up2.txt")])
    wait(ok("wp_install", domain=D, title="Test", admin_user="hpyonetici", admin_email="test@example.com"))
    C = "hpclone.invalid"
    call("site_delete", domain=C, delete_files=True, delete_dbs=True)
    bad("site_clone", "ayni alan adi", domain=D, target=D, copy_dbs=True)
    bad("site_clone", "korumali hedef", domain=D, target=PROT, copy_dbs=True)
    j = wait(ok("site_clone", domain=D, target=C, copy_dbs=True))
    cg = ok("site_get", domain=C)
    if cg and cg["dbs"] and cg["dbs"][0]["name"] == "hpclone_wp":
        print("ok   klon veritabani adi hpclone_wp")
    else:
        fails += 1; print("FAIL klon veritabani", cg and cg["dbs"])
    cfg = open(f"/var/www/{C}/public_html/wp-config.php").read()
    surl = os.popen("mariadb -N -e \"SELECT option_value FROM hpclone_wp.wp_options WHERE option_name='siteurl'\"").read().strip()
    src_surl = os.popen("mariadb -N -e \"SELECT option_value FROM hptest_wp.wp_options WHERE option_name='siteurl'\"").read().strip()
    page = os.popen(f"curl -s --resolve {C}:80:127.0.0.1 http://{C}/").read()
    owner = pwd.getpwuid(os.stat(f"/var/www/{C}/public_html/wp-config.php").st_uid).pw_name
    checks = [("wp-config DB_NAME guncellendi", "'DB_NAME', 'hpclone_wp'" in cfg),
              ("klon siteurl", surl == f"http://{C}"), ("kaynak siteurl degismedi", src_surl == f"http://{D}"),
              ("klon WordPress yanit veriyor", "wp-" in page and C in page),
              ("klon dosya sahibi klon kullanicisi", owner == cg["user"])]
    for name, cond in checks:
        if cond: print(f"ok   {name}")
        else:
            fails += 1; print(f"FAIL {name}")
    ok("site_delete", domain=C, delete_files=True, delete_dbs=True)

if step in ("all", "v26"):
    # --- kaynak geçmişi ---
    for _ in range(3):
        ok("metrics_sample"); time.sleep(1.1)
    m = ok("metrics_get", range="24h")
    assert m and m["samples"] >= 3 and len(m["points"]) == 144, m and m["samples"]
    last = [x for x in m["points"] if x][-1]
    assert 0 <= last["cpu"] <= 100 and 0 < last["mem"] <= 100 and 0 < last["disk"] <= 100, last
    assert m["summary"]["cpu"]["max"] >= m["summary"]["cpu"]["avg"]
    print("     metrik ornek", m["samples"], "cpu", last["cpu"], "bellek", last["mem"])
    assert ok("metrics_get", range="7d")["points"].__len__() == 168
    bad("metrics_get", "gecersiz aralik", range="1y")
    # --- güvenlik danışmanı ---
    a = ok("advisor_scan", force=True)
    assert 0 <= a["score"] <= 100 and a["findings"], a
    keys = {x["key"] for x in a["findings"]}
    assert {"firewall", "ssh_root", "fail2ban", "autoupd"} <= keys, keys
    assert all(x["level"] in ("bad", "warn", "info", "ok") for x in a["findings"])
    lv = [x["level"] for x in a["findings"]]
    order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    assert lv == sorted(lv, key=order.get), lv
    print("     danisman puani", a["score"], a["counts"])

if step == "all":
    # silme koruması: panelden hiçbir yazma/silme geçmez, kaldırma yalnızca root'a açık
    ok("site_lock", domain=D)
    assert ok("site_get", domain=D)["locked"] is True
    st0 = ok("site_get", domain=D)
    bad("site_delete", "korumalı site", domain=D, delete_files=True, delete_dbs=True)
    bad("site_suspend", "korumalı site", domain=D, suspended=True)
    bad("nginx_custom_save", "korumalı site", domain=D, content="")
    bad("site_set_php", "korumalı site", domain=D, php="8.3")
    bad("file_write", "korumalı site", domain=D, path="x.php", content="x")
    bad("file_op", "korumalı site: silme", domain=D, op="delete", path="", names=["index.php"])
    bad("backup_delete", "korumalı site", domain=D, name="x.tar.gz")
    bad("backup_restore", "korumalı site", domain=D, name="x.tar.gz", files=True, dbs=True)
    bad("ftp_add", "korumalı site", domain=D, name="x", password="Aa1234567890x")
    bad("cron_add", "korumalı site", domain=D, schedule="* * * * *", command="id")
    bad("site_clone", "korumalı site hedef olamaz", domain="baska.invalid", target=D, copy_dbs=True)
    for x in st0["dbs"]:
        bad("db_delete", "korumalı site", domain=D, name=x["name"])
        bad("db_password", "korumalı site", domain=D, name=x["name"], password="Aa1234567890x")
    ok("file_op", domain=D, op="list", path="")
    code = ("import os,socket,json;os.setgroups([]);os.setgid(%d);os.setuid(%d);s=socket.socket(socket.AF_UNIX);s.connect(%r);"
            "s.sendall((json.dumps({'action':'site_unlock','params':{'domain':%r}})+chr(10)).encode());print(s.makefile().readline())"
            % (HP.pw_gid, HP.pw_uid, SOCK, D))
    import subprocess
    out = subprocess.run(["python3", "-c", code], capture_output=True, text=True).stdout
    if "panelden kald" not in out or ok("site_get", domain=D)["locked"] is not True:
        fails += 1
        print("FAIL panel kullanicisi korumayi kaldirabildi", out)
    else:
        print("ok   panel kullanicisi korumayi kaldiramaz")
    ok("site_unlock", domain=D)

if step in ("all", "delete", "wp"):
    r = ok("site_delete", domain=D, delete_files=True, delete_dbs=True)
    left = os.popen("mariadb -N -e \"SHOW DATABASES LIKE 'hptest\\\\_%'\"").read().strip()
    assert left == "", left
    assert not os.path.exists(f"/var/www/{D}")
    assert not os.path.exists(f"/var/backups/hostpanel/{D}"), "silinen sitenin yedekleri yerinde kaldi"
    import glob
    left_ht = glob.glob(f"/etc/nginx/hostpanel/htpasswd/{D}-*")
    if left_ht:
        fails += 1; print("FAIL htpasswd temizlenmedi", left_ht)

print("\nSONUC:", "HEPSI GECTI" if fails == 0 else f"{fails} HATA")
sys.exit(1 if fails else 0)
