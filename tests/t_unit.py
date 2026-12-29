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
