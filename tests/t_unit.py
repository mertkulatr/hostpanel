"""Birim testleri: yarış durumları, hesap işlemleri ve bozuk girdiler. Canlı veriye ve servislere dokunmaz;
her şey geçici dizinde, dış çağrılar taklit edilerek çalışır.
  python3 t_unit.py helper      (sistem python'u: helper ve webmail modülleri)
  venv/bin/python t_unit.py panel   (panel modülleri)"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="hp-unit-"))
fails = 0


def check(name, cond, extra=""):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" {extra}"))
    fails += not cond


def raises(kind, fn, *a, **k):
    try:
        fn(*a, **k)
    except kind as e:
        return str(e) or "-"
    except Exception as e:  # noqa: BLE001
        print("     beklenmeyen hata:", type(e).__name__, e)
    return ""


def together(*fns):
    out = [None] * len(fns)

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:  # noqa: BLE001
            out[i] = e
    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    return out


def helper_tests():
    os.environ["HP_LOCK"] = str(TMP / "lock")
    os.environ["HP_CONF_DIR"] = str(TMP / "conf")
    (TMP / "conf").mkdir()
    sys.path.insert(0, str(SRC / "helper"))
    import hp_backup
    import hp_core
    import hp_notify
    import hp_quota
    import hp_remote
    import hp_sites
    sites = TMP / "sites"
    sites.mkdir()
    for m in (hp_core, hp_quota, hp_sites):
        m.STATE_DIR = sites
    hp_backup.NGINX_LOGS = TMP / "nginx"   # gerçek kayıtlara hiçbir deneme dokunmasın
    hp_backup.NGINX_LOGS.mkdir()
    D = "hpunit1.invalid"

    def fresh(**k):
        hp_core.save({"domain": D, "user": hp_core.uname(D), "php": "8.3", "dbs": [], "cron": [], "quota_mb": 100, **k})

    # ---- ölçüm sürerken yapılan değişiklik kaybolmaz ----
    hp_quota._db_sizes = lambda: {}
    hp_quota.apply = lambda *a, **k: False
    hp_quota.hard_on = lambda *a: False
    measuring, go = threading.Event(), threading.Event()

    def slow_parts(st, dbsizes=None):
        measuring.set()
        go.wait(10)
        return {"files": 5 * 1048576, "dbs": 0, "backups": 0}
    hp_quota.parts = slow_parts
    fresh()
    t = threading.Thread(target=hp_quota.check_all)
    t.start()
    measuring.wait(10)
    with hp_core.CONFIG_LOCK:       # panelden bu sırada: veritabanı ve zamanlanmış görev eklendi, kota değişti
        st = hp_core.load(D)
        st["dbs"].append({"name": "x_db", "user": "x_db"})
        st["cron"].append({"id": "c1"})
        st["quota_mb"] = 4
        hp_core.save(st)
    go.set()
    t.join(10)
    st = hp_core.load(D)
    check("kota olcumu eszamanli degisikligi ezmez", len(st["dbs"]) == 1 and len(st["cron"]) == 1 and st["quota_mb"] == 4, st)
    check("olcum sonucu yazildi, yeni kotaya gore degerlendirildi", st.get("usage_bytes") == 5 * 1048576 and st.get("over_quota") is True, st)
    # ölçüm sürerken silinen sitenin durum dosyası geri gelmez
    fresh()
    measuring.clear()
    go.clear()
    t = threading.Thread(target=hp_quota.check_all)
    t.start()
    measuring.wait(10)
    hp_core.sp(D).unlink()
    go.set()
    t.join(10)
    check("olcum sirasinda silinen site geri gelmez", not hp_core.sp(D).exists())

    # ---- silinen sitelerin arşivi ----
    bk = TMP / "yedek"
    arch = bk / "_deleted"
    arch.mkdir(parents=True)
    web = TMP / "www"
    web.mkdir()
    keep = {n: getattr(hp_backup, n) for n in ("BACKUP_DIR", "RETENTION_CONF", "WEB_ROOT")}
    hp_backup.BACKUP_DIR, hp_backup.RETENTION_CONF, hp_backup.WEB_ROOT = bk, TMP / "retention.json", web

    class Job:
        def log(self, m):
            pass
    now = int(time.time())

    def stamp(days):
        return time.strftime("%Y%m%d-%H%M%S", time.localtime(now - days * 86400))

    def put(name):
        (arch / name).mkdir()
        (arch / name / "a.tar.gz").write_text("x")
        return arch / name
    old = [put(f"eski.example-{stamp(31)}{k}") for k in ("", "-veritabanlari", "-yedekler")]
    new = put(f"yeni.example-{stamp(29)}")
    foreign = put("elle-konmus-klasor")
    outside = TMP / "disari"
    outside.mkdir()
    link = arch / f"bag.example-{stamp(90)}"
    link.symlink_to(outside)
    hp_backup.prune_deleted(Job())
    check("guncelleme gecesi birikmis arsiv silinmez, varsayilan 30 gun", all(p.exists() for p in old) and hp_backup.retention()["days"] == 30)
    hp_backup.RETENTION_CONF.write_text('{"days": 0, "since": 0}')
    hp_backup.prune_deleted(Job())
    check("0 = suresiz", all(p.exists() for p in old))
    hp_backup.RETENTION_CONF.write_text("{bozuk")
    hp_backup.prune_deleted(Job())
    check("bozuk ayarla silinmez", all(p.exists() for p in old))
    hp_backup.RETENTION_CONF.write_text('{"days": 30, "since": 0}')
    check("suresi dolan 3 arsiv silinir", hp_backup.prune_deleted(Job()) == 3 and not any(p.exists() for p in old))
    check("29 gunluk, elle konmus ve bagli klasor durur", new.exists() and foreign.exists() and link.is_symlink() and outside.exists())
    check("gecersiz sure reddedilir", all(raises(hp_core.HelperError, hp_backup.a_deleted_settings, {"days": v}) for v in (-1, "abc", 99999, None)))
    hp_backup.a_deleted_settings({"days": "45"})
    check("sure kaydedilir, baslangic korunur", hp_backup.retention() == {"days": 45, "since": 0}, hp_backup.retention())
    fresh()
    for d, age in ((D, 90), ("sahipsiz.example", 90), ("indirilen.example", 1), ("_panel", 90)):
        (bk / d).mkdir()
        (bk / d / "manual-20260101-000000.tar.gz").write_text(d)
        os.utime(bk / d, (now - age * 86400,) * 2)
    hp_backup.prune_deleted(Job())
    check("yasayan site, yeni indirilen ve _panel yerinde", all((bk / d).exists() for d in (D, "indirilen.example", "_panel")))
    moved = list(arch.glob("sahipsiz.example-*-yedekler"))
    check("sahipsiz yedek arsive alinir, hemen silinmez", len(moved) == 1 and not (bk / "sahipsiz.example").exists())
    name = hp_backup.retire(D, stamp(0))
    check("silinen sitenin yedegi yeni sahibe gorunmez", hp_backup.list_backups(D) == [] and (arch / name).is_dir())
    hp_backup.a_deleted_attach({"name": name})
    check("yedekler yeniden acilan siteye baglanir", len(hp_backup.list_backups(D)) == 1 and not (arch / name).exists())
    check("sitesi olmayan veya uydurma arsiv baglanmaz", raises(hp_core.HelperError, hp_backup.a_deleted_attach, {"name": moved[0].name})
          and raises(hp_core.HelperError, hp_backup.a_deleted_attach, {"name": "../_panel"}))
    for n, v in keep.items():
        setattr(hp_backup, n, v)

    # ---- yedekten dönen veritabanı kaydı ----
    fresh()
    stale = hp_core.load(D)
    with hp_core.CONFIG_LOCK:
        st = hp_core.load(D)
        st["cron"].append({"id": "c2"})
        hp_core.save(st)
    if hasattr(hp_backup, "_add_db"):
        hp_backup._add_db(stale, "y_db")
        st = hp_core.load(D)
        check("geri yukleme eszamanli degisikligi ezmez", st["dbs"] == [{"name": "y_db", "user": "y_db"}] and len(st["cron"]) == 1, st)
        check("geri yuklemenin elindeki kopya da guncel", stale["dbs"][-1]["name"] == "y_db")
    else:
        check("geri yukleme eszamanli degisikligi ezmez", False, "hp_backup._add_db yok")

    # ---- uzak kopya sürerken kaydedilen ayar kaybolmaz ----
    hp_remote.CONF_FILE = TMP / "remote.json"
    c = hp_remote.load_conf()
    c.update(type="local", enabled=True, local={"dir": "/tmp/x"}, keep_days=30, path="eski")
    hp_remote._save(c)
    hp_remote.rclone_ok = lambda: True
    hp_remote.target = lambda c: "hp:x"

    def rclone(c_, op, *a, **k):
        if op == "copy":
            n = hp_remote.load_conf()
            n.update(keep_days=7, path="yeni")
            hp_remote._save(n)
        return 0, '{"count": 1, "bytes": 2}'
    hp_remote.rclone = rclone

    class J:
        log = staticmethod(lambda *a: None)
    hp_remote.sync(J)
    c = hp_remote.load_conf()
    check("uzak yedek sonucu yeni ayari ezmez", c["path"] == "yeni" and c["keep_days"] == 7 and c["last"]["ok"], c)

    # ---- sertifika tarihi her seferinde yeniden hesaplanmaz ----
    import subprocess
    cert = TMP / "fullchain.pem"
    mk = lambda days: subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",  # noqa: E731
                                      "-keyout", "/dev/null", "-out", str(cert), "-days", str(days), "-subj", "/CN=x"], capture_output=True, check=True)
    mk(10)
    hp_sites.cert_dir = lambda st: TMP
    a = hp_sites.ssl_expiry(D, {"ssl": {"x": 1}, "domain": D})
    check("sertifika bitisi", abs(a - time.time() - 10 * 86400) < 120, a)
    n = []
    real = subprocess.Popen
    subprocess.Popen = lambda *a, **k: (n.append(a), real(*a, **k))[1]
    b = hp_sites.ssl_expiry(D, {"ssl": {"x": 1}, "domain": D})
    check("sertifika bitisi ikinci kez surec baslatmaz", a == b and not n, n)
    subprocess.Popen = real
    mk(90)
    check("yenilenen sertifika fark edilir", hp_notify._days_left(str(cert)) in (89, 90))

    # ---- iş listesi sınırsız büyümez ----
    for i in range(hp_core.MAX_JOBS + 30):
        hp_core.JOBS[f"eski{i}"] = {"id": f"eski{i}", "kind": "x", "title": "x", "domain": None, "status": "done", "started": i, "finished": i, "log": [], "result": None}
    hp_core._persist_jobs = lambda: None
    j = hp_core.start_job("x", "x", lambda job: 1)["job"]
    time.sleep(0.2)
    check("bitmis eski isler bellekten atilir", len(hp_core.JOBS) <= hp_core.MAX_JOBS and j in hp_core.JOBS and "eski0" not in hp_core.JOBS, len(hp_core.JOBS))

    # ---- webmail kuralları: bozuk nesne ----
    sys.path.insert(0, str(SRC / "mail" / "webmail"))
    import sieve
    from imapx import MailError
    for what, r in (("suzgec metin", {"filters": ["x"]}), ("suzgec alani liste", {"filters": [{"field": [], "op": "is", "value": "a", "action": "read"}]}),
                    ("suzgec islemi nesne", {"filters": [{"field": "from", "op": {}, "value": "a", "action": "read"}]})):
        check(f"bozuk kural reddedilir: {what}", raises(MailError, sieve.normalize, r))
    r = sieve.normalize({"vacation": "x", "forward": [1]})
    check("bozuk otomatik yanit yok sayilir", r["vacation"]["on"] is False and r["forward"]["on"] is False)

    # ---- sunucunun adresi çalışırken değişir ----
    import helper as H
    seen, addr = [], [["198.51.100.1"]]
    own = H.hp_mail.own
    keep = own.own_addresses, own.panel_jail, own.mail_jail, H.hp_firewall.nginx_refresh, dict(hp_sites._PUBIP)
    own.own_addresses = lambda: addr[0]
    own.panel_jail, own.mail_jail, H.hp_firewall.nginx_refresh = (lambda n=n: seen.append(n) for n in ("panel", "posta", "duvar"))
    H.follow_address()
    hp_sites._PUBIP.update(ip="198.51.100.1", ts=time.time())
    H.follow_address()
    check("adres ayniyken nginx yeniden yazilmaz", seen == ["panel", "posta", "duvar", "panel", "posta"] and hp_sites._PUBIP["ip"], seen)
    seen.clear()
    addr[0] = ["198.51.100.2"]
    H.follow_address()
    check("adres degisince hepsi yenilenir, eski adres unutulur", seen == ["panel", "posta", "duvar"] and hp_sites._PUBIP["ip"] is None, seen)
    addr[0] = []
    seen.clear()
    H.follow_address()
    check("adres okunamazsa hicbir sey degismez", not seen, seen)
    own.own_addresses, own.panel_jail, own.mail_jail, H.hp_firewall.nginx_refresh = keep[:4]
    hp_sites._PUBIP.update(keep[4])

    # ---- silinen sitenin ziyaretçi kayıtları yeni sahibe kalmaz ----
    hp_backup.BACKUP_DIR = TMP / "yedek2"
    logs = lambda: sorted(f.name for f in hp_backup.NGINX_LOGS.iterdir())  # noqa: E731
    for n in ("eski-site.com.access.log", "eski-site.com.access.log.1", "eski-site.com.access.log.2.gz", "eski-site.com.error.log",
              "baska.eski-site.com.access.log", "access.log", "_hostpanel.access.log"):
        (hp_backup.NGINX_LOGS / n).write_text("203.0.113.7 eski ziyaretci\n")
    n = hp_backup.retire_logs("eski-site.com", "20260101-000000")
    kept = hp_backup.BACKUP_DIR / "_deleted/eski-site.com-20260101-000000-loglar"
    check("kayitlar arsive tasindi, baska dosyaya dokunulmadi", n == 4 and logs() == ["_hostpanel.access.log", "access.log", "baska.eski-site.com.access.log"]
          and len(list(kept.iterdir())) == 4 and kept.stat().st_mode & 0o077 == 0, logs())
    check("arsiv suresi dolunca silinenler listesinde", [x["kind"] for x in hp_backup.deleted_items()] == ["loglar"], hp_backup.deleted_items())
    check("onceden silinmis sitenin kaydi bulunur", hp_backup.orphan_logs() == ["baska.eski-site.com"], hp_backup.orphan_logs())
    (hp_backup.NGINX_LOGS / "bos.com.access.log").touch()
    check("bos kayit icin arsiv acilmaz", hp_backup.retire_logs("bos.com") == 1 and not list((hp_backup.BACKUP_DIR / "_deleted").glob("bos*")))

    # ---- site erişim denetimi: üç denetimden önce uyarı yok, düzelince bir kez ----
    import hp_cron
    import hp_health as HH
    HH.FILE = TMP / "health.json"
    told, keep_n = [], (hp_notify.alert, hp_notify.owner_emails, hp_notify.send_to)
    hp_notify.alert = lambda kind, key, subject, body, every=0: told.append((key, body))
    hp_notify.owner_emails = lambda *a: ["sahip@ornek.example"]
    hp_notify.send_to = lambda kind, to, subject, body, footer="": told.append((to[0], subject))
    st, t0 = {"domain": "saglik.com", "user": "u", "created": 1000}, 2_000_000_000
    for i, code in enumerate((200, 500, 502, 404, 500, 0)):
        HH.record(st, code, 40, t0 + i * 300)
    check("arada duzelen ya da ikiden az hata bildirilmez", not told, told)
    HH.record(st, 500, 40, t0 + 1800)
    check("ucuncu hatada yonetici ve sahibi bir kez uyarilir", [x[0] for x in told] == ["site:kapali:saglik.com", "sahip@ornek.example"], told)
    v = HH.view(HH._read()["saglik.com"])
    check("ozet: kesintinin basi ilk hata, oran dogru", v["firm"] and v["down"] == t0 + 1200 and v["n"] == 7 and v["up"] == 28.6, v)
    HH.record(st, 500, 40, t0 + 2100)
    check("suren kesinti yeniden yazilmaz", len(told) == 2, told)
    HH.record(st, 200, 40, t0 + 2400)
    check("duzelince suresiyle bir kez bildirilir", len(told) == 4 and "20 dakika" in told[2][1] and HH._read()["saglik.com"]["down"] == 0, told[2:])
    HH.record(st, 200, 40, t0 + 90000)
    check("bir gunden eski sonuclar atilir", len(HH._read()["saglik.com"]["h"]) == 1)
    HH.record({**st, "created": t0 + 90100}, 200, 40, t0 + 90200)
    check("yeniden acilan sitede eski sahibin gecmisi gorunmez", len(HH._read()["saglik.com"]["h"]) == 1)
    hp_notify.alert, hp_notify.owner_emails, hp_notify.send_to = keep_n
    check("yeni olay: yoneticide acik, musteride kapali baslar", hp_notify.DEFAULTS["events"]["site"] and not hp_notify.DEFAULTS["customer"]["events"]["site"])
    st = {"domain": "x.com", "user": "u", "cron": [{"schedule": "@daily", "command": "php is.php", "enabled": True}]}
    check("askidaki sitenin gorevleri yazilmaz, askisi kalkinca doner", "is.php" not in hp_cron.render({**st, "suspended": True}) and "@daily php is.php" in hp_cron.render(st))

    # ---- gizli dosya kuralı uzantı ve PHP kurallarından önce gelir ----
    for st in ({"web": {"cache": True}}, {"web": {"cache": False}}):
        v = hp_sites.render_site({"domain": D, **st})
        first = min(v.index(x) for x in ("location ~ \\.php$", "location ~* ") if x in v)
        check("gizli dosya her uzantida kapali", v.count(hp_sites.HIDDEN) == 1 and v.index(hp_sites.HIDDEN) < first, v)


def panel_tests():
    os.environ["HP_DB"] = str(TMP / "panel.db")
    sys.path.insert(0, str(SRC / "app"))
    import accounts as A
    import core
    core.init_db()
    q = core.q
    calls, state = [], {"sites": [], "doms": []}

    def fake(action, _timeout=0, **p):
        calls.append((action, p))
        if action == "site_list":
            return [{"domain": d, "alias_names": [], "usage": 0} for d in state["sites"]]
        if action == "mail_domains":
            return [{"domain": d, "mailboxes": 0, "quota_used": 0} for d in state["doms"]]
        if action == "site_create":
            time.sleep(0.15)
            state["sites"].append(p["domain"])
        if action == "mail_mailboxes":
            return []
        return {}
    A.call = fake
    q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last,role) VALUES('kok','x','x',1,0,'admin')")
    root = A.by_name("kok")
    mk = lambda name, actor=root, **k: A.create(actor, name, password="DenemeSifre12345", **k)[0]  # noqa: E731

    # ---- atama: site atanırken e-posta alan adı ayarına dokunulmaz ----
    c = mk("must1", disk_mb=1000, max_sites=2, max_mailboxes=5)
    state["sites"].append("a.invalid")
    calls.clear()
    A.assign(root, c, "site", "a.invalid")
    check("esnek hesaba site atamasi e-postaya dokunmaz", not [x for x in calls if x[0].startswith("mail_domain_edit")], calls)
    check("atanan site kotasini aldi", any(x[0] == "site_quota_set" and x[1]["quota_mb"] for x in calls), calls)
    check("ayni kaynak ikinci kez atanamaz", raises(A.AccountError, A.assign, root, c, "site", "a.invalid"))

    # ---- eşzamanlı istek site hakkını aşamaz ----
    c2 = mk("must2", disk_mb=1000, max_sites=1, max_mailboxes=5)
    r = together(lambda: A.add_site(root, c2, "b1.invalid"), lambda: A.add_site(root, c2, "b2.invalid"))
    check("ayni anda iki site: hak asilmaz", len(A.resources(c2["id"])) == 1 and sum(isinstance(x, A.AccountError) for x in r) == 1, r)
    b = mk("bayi1", role_="reseller", disk_mb=1000, max_sites=1, max_mailboxes=5)
    r = together(*[lambda n=n: mk(n, b, disk_mb=100, max_sites=1, max_mailboxes=1) for n in ("alt1", "alt2")])
    check("ayni anda iki alt hesap: hak asilmaz", len(A.children(b["id"])) == 1, r)
    r = together(*[lambda: mk("ayniad") for _ in range(4)])
    check("ayni kullanici adi ayni anda: tek hesap, duzgun hata", sum(isinstance(x, A.AccountError) for x in r) == 3, r)

    # ---- veritabanı hakkı: müşteri + bayi toplamı ----
    b3 = mk("bayi3", role_="reseller", disk_mb=1000, max_sites=5, max_mailboxes=5, max_dbs=4, max_ftp=6)
    k3 = mk("db1", b3, max_sites=1, disk_mb=100, max_mailboxes=1, max_dbs=2)
    A.add_site(root, b3, "bay.invalid", quota_mb=100), A.add_site(root, k3, "mus.invalid")
    lim = [(x["max"], sorted(x["sites"])) for x in A.limits("mus.invalid")]
    check("musteri sitesinde kendi ve bayi hakki", lim == [(2, ["mus.invalid"]), (4, ["bay.invalid", "mus.invalid"])], lim)
    check("sahipsiz sitede hak denetlenmez", A.limits("kimsesiz.invalid") == [])
    lim = [(x["max"], len(x["sites"])) for x in A.limits("mus.invalid", "max_ftp")]
    check("FTP hakki: musteride sinirsiz, bayinin toplami yine gecerli", lim == [(6, 2)], lim)

    # ---- kutu hakkı 0 yapılarak bayinin payı boşaltılamaz ----
    A.add_maildomain(root, b3, "bay.invalid", 100, 3)
    state["doms"].append("bay.invalid")
    calls.clear()
    e = raises(A.AccountError, A.set_resource, b3, "maildomain", "bay.invalid", 100, 0)
    check("kutu hakki 0 olamaz, sunucuya da gitmez", "1-1000" in e and not calls and A.allocated(b3["id"])["boxes"] == 4, (e, calls, A.allocated(b3["id"])))
    A.set_resource(b3, "maildomain", "bay.invalid", 100, 2)
    check("kutu hakki duserse pay da duser", A.allocated(b3["id"])["boxes"] == 3)

    # ---- şifremi unuttum ----
    u1 = mk("unutan", email="unutan@ornek.example")
    mk("ayniposta", email="unutan@ornek.example"), mk("postasiz")
    q("UPDATE admins SET email='kok@ornek.example' WHERE username='kok'")
    names = lambda x: [a["username"] for a in A.reset_find(x)]  # noqa: E731
    check("ada ve e-postaya gore bulunur", names(" Unutan ") == ["unutan"] and names("UNUTAN@ornek.example") == ["unutan", "ayniposta"])
    check("yonetici, e-postasi olmayan ve bos istek bulunmaz", not names("kok") and not names("kok@ornek.example") and not names("postasiz") and not names(" "))
    tok = A.reset_create(u1)
    check("zayif sifre baglantiyi harcamaz", "12 karakter" in raises(A.AccountError, A.reset_use, tok, "kisa") and A.reset_use(tok, "YeniSifre123456")["id"] == u1["id"])
    check("baglanti ikinci kez calismaz", "geçersiz" in raises(A.AccountError, A.reset_use, tok, "BaskaSifre123456"))
    toks = [A.reset_create(u1) for _ in range(4)]
    check("hesap basina saatte uc istek", all(toks[:3]) and toks[3] is None, toks)
    q("UPDATE pw_reset SET expires = 1")
    check("suresi dolan baglanti calismaz", raises(A.AccountError, A.reset_use, toks[0], "BaskaSifre123456"))
    q("DELETE FROM pw_reset")
    toks = [A.reset_create(u1) for _ in range(2)]
    r = together(*[lambda t=t: A.reset_use(t, "YarisSifre123456") for t in (toks[0], toks[0])])
    check("ayni baglanti ayni anda iki kez kullanilamaz", sum(isinstance(x, A.AccountError) for x in r) == 1, r)
    check("sifre degisince oteki baglantilar da olur", raises(A.AccountError, A.reset_use, toks[1], "BaskaSifre123456"))

    # ---- 2FA sıfırlama ----
    q("UPDATE admins SET totp_on=1, totp_secret='ESKI', recovery='[]' WHERE id=?", (u1["id"],))
    check("baskasinin musterisinin 2FA'si kapatilamaz", raises(A.AccountError, A.reset_2fa, b3, A.get(u1["id"])))
    A.reset_2fa(root, A.get(u1["id"]))
    x = A.get(u1["id"])
    check("2FA kapandi, eski anahtar ve kodlar gecersiz", not x["totp_on"] and x["totp_secret"] != "ESKI" and x["recovery"] is None)
    A.totp_off(root["id"])
    check("yoneticinin 2FA'si kapanmaz", A.get(root["id"])["totp_on"] == 1)

    # ---- bayi askısı: ayrıca askıya alınmış müşteri açılmaz ----
    b2 = mk("bayi2", role_="reseller", disk_mb=1000, max_sites=5, max_mailboxes=5)
    k1, k2 = mk("kapali", b2, max_sites=1, disk_mb=100, max_mailboxes=1), mk("acik", b2, max_sites=1, disk_mb=100, max_mailboxes=1)
    A.suspend(root, A.get(k1["id"]), True)
    A.suspend(root, A.get(b2["id"]), True)
    check("bayiyle birlikte musterileri de askida", all(A.get(x["id"])["suspended"] for x in (b2, k1, k2)))
    A.suspend(root, A.get(b2["id"]), False)
    check("bayi acilinca yalnizca onunla kapananlar acilir",
          A.get(k1["id"])["suspended"] and not A.get(k2["id"])["suspended"] and not A.get(b2["id"])["suspended"])
    A.suspend(root, A.get(k1["id"]), False)
    check("ayrica kapatilan musteri elle acilir", not A.get(k1["id"])["suspended"])

    # ---- liste: her hesap için sunucuya yeniden sorulmaz ----
    calls.clear()
    if hasattr(A, "live"):
        lv = A.live()
        rows = [A.summary(a, lv) for a in A.accounts_for(root)]
    else:
        rows = [A.summary(a) for a in A.accounts_for(root)]
    check("musteri listesi tek sorguyla", len(rows) >= 7 and len(calls) == 2, len(calls))
    check("ozet dogru", next(x for x in rows if x["acc"]["username"] == "must1")["items"][0]["exists"])
    check("bayi ozetinde alt hesaplar", len(next(x for x in rows if x["acc"]["username"] == "bayi2")["children"]) == 2)


try:
    {"helper": helper_tests, "panel": panel_tests}[sys.argv[1]]()
finally:
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
print("\nSONUC:", "HEPSI GECTI" if fails == 0 else f"{fails} HATA")
sys.stdout.flush()
os._exit(1 if fails else 0)
