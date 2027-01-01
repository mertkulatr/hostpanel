#!/usr/bin/python3
"""Hostpanel yetkili yardımcı servisi.

Unix soketi üzerinden yalnızca root ve hostpanel kullanıcısından gelen JSON istekleri kabul
eder. Her işlem modüllerdeki ACTIONS tablosunda tanımlıdır:
  "lock" -> CONFIG_LOCK altında (nginx/php-fpm/kullanıcı değişiklikleri)
  "free" -> kilitsiz (okuma işlemleri veya kendi kilidini yöneten arka plan işleri)
"""
import json
import os
import pwd
import shutil
import socket
import socketserver
import struct
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hp_core  # noqa: E402
from hp_core import (  # noqa: E402
    CONFIG_LOCK, CUSTOM_DIR, GLOBAL_DIR, PHP_DIR, STATE_DIR, BACKUP_DIR, SPOOL_DIR, HelperError,
    panel_uid,
)
import hp_sites, hp_files, hp_db, hp_backup, hp_cron, hp_system, hp_mail, hp_apps, hp_siteext, hp_clone, hp_cert  # noqa
import hp_update, hp_notify, hp_remote, hp_metrics, hp_advisor, hp_quota, hp_firewall, hp_transfer, hp_logarc, hp_usage, hp_ftp, hp_events, hp_addr, hp_health  # noqa: E402

SOCK = os.environ.get("HP_SOCK", "/run/hostpanel/helper.sock")
MAX_REQ = 8 * 1024 * 1024

ACTIONS = {}
for mod in (hp_core, hp_sites, hp_files, hp_db, hp_backup, hp_cron, hp_system, hp_mail, hp_apps,
            hp_siteext, hp_clone, hp_cert, hp_update, hp_notify, hp_remote, hp_metrics, hp_advisor, hp_quota, hp_firewall, hp_transfer, hp_logarc, hp_usage, hp_ftp, hp_events, hp_addr, hp_health):
    for name, spec in mod.ACTIONS.items():
        if name in ACTIONS:
            raise SystemExit(f"cift tanimli islem: {name}")
        ACTIONS[name] = spec
ACTIONS["ping"] = (lambda p: {"pong": True, "actions": len(ACTIONS)}, "free")


# Silme korumalı sitede panelden yapılabilenler: okuma, yedek alma, SSL yenileme. Listede olmayan her site işlemi reddedilir.
LOCK_SAFE = {
    "site_get", "site_lock", "site_unlock", "site_stats", "site_ssl_issue", "ssl_info", "dns_check", "log_tail", "php_versions",
    "file_download", "backup_list", "backup_create", "backup_download", "db_list", "db_export", "cron_list", "ftp_list", "job_list", "job_get",
    "logarc_exclude", "logarc_export", "events_query", "events_export", "usage_get", "usage_active", "usage_live", "metrics_get", "fw_status",
}


def check_lock(name, params):
    if name in LOCK_SAFE or name.startswith("mail_") or name == "file_op" and params.get("op") in ("list", "read", "search"):
        return
    for k, v in params.items():
        if isinstance(v, str) and not (name == "site_clone" and k == "domain") and hp_core.is_locked(v.strip().lower()):
            raise HelperError(f"{v} silme koruması altında; bu işlem kapalı. Korumayı yalnızca sunucuda root açabilir: "
                              f"hpctl.py site_unlock '{{\"domain\": \"{v}\"}}'")


def dispatch(req, uid=-1):
    """Panel ve root için bütün işlemler."""
    name = req.get("action")
    spec = ACTIONS.get(name)
    if not spec:
        raise HelperError("bilinmeyen islem")
    fn, mode = spec
    params = req.get("params") or {}
    if not isinstance(params, dict):
        raise HelperError("gecersiz parametre")
    if name == "site_unlock" and uid != 0:   # paneli ele geçiren biri korumayı kaldıramasın
        raise HelperError("silme koruması panelden kaldırılamaz; sunucuda root olarak hpctl.py site_unlock çalıştır")
    check_lock(name, params)
    if mode == "lock":
        with CONFIG_LOCK:
            return fn(params)
    return fn(params)


def dispatch_webmail(req):
    """Webmail servisi (hpwebmail) yalnızca WEBMAIL_ACTIONS'takileri yapabilir; gizli işlemler orada şifreyle doğrulanır."""
    fn = hp_mail.own.WEBMAIL_ACTIONS.get(req.get("action"))
    params = req.get("params") or {}
    if not fn or not isinstance(params, dict):
        raise HelperError("bilinmeyen islem")
    return fn(params)


class Handler(socketserver.StreamRequestHandler):
    max_req = MAX_REQ

    def allowed(self, uid):
        return uid in ALLOWED_UIDS

    def act(self, req):
        return dispatch(req, self.uid)

    def handle(self):
        self.request.settimeout(300)
        pid, uid, gid = struct.unpack(
            "3i", self.request.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
        if not self.allowed(uid):
            return
        self.uid = uid
        try:
            line = self.rfile.readline(self.max_req + 1)
            if len(line) > self.max_req:
                raise HelperError("istek cok buyuk")
            req = json.loads(line)
            data = self.act(req)
            if isinstance(data, hp_core.Stream):
                return self.stream(data.gen)
            resp = {"ok": True, "data": data}
        except HelperError as e:
            resp = {"ok": False, "error": str(e)}
        except (ValueError, KeyError, TypeError) as e:
            traceback.print_exc()
            resp = {"ok": False, "error": f"gecersiz istek: {e}"}
        except Exception:
            traceback.print_exc()
            resp = {"ok": False, "error": "ic hata (gunluge bakin: journalctl -u hostpanel-helper)"}
        try:
            self.wfile.write((json.dumps(resp) + "\n").encode())
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass


    def stream(self, gen):
        """Karşı taraf giderse üreteç kapatılır, arkasındaki süreç (tar, döküm) sonlanır."""
        try:
            self.wfile.write(b'{"ok": true, "data": {"stream": true}}\n')
            for part in gen:
                self.wfile.write(part)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass
        finally:
            gen.close()


class WebmailHandler(Handler):
    max_req = 16384

    def allowed(self, uid):
        try:
            return uid in (0, pwd.getpwnam("hpwebmail").pw_uid)
        except KeyError:
            return uid == 0

    def act(self, req):
        return dispatch_webmail(req)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def janitor():
    """Eski spool dosyalarını (2 saatten eski) temizler."""
    while True:
        try:
            if SPOOL_DIR.is_dir() and not SPOOL_DIR.is_symlink():
                now = time.time()
                dfd = os.open(SPOOL_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    for n in os.listdir(dfd):
                        try:
                            st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
                            if now - st.st_mtime > 7200:
                                os.unlink(n, dir_fd=dfd)
                        except OSError:
                            pass
                finally:
                    os.close(dfd)
        except Exception:
            traceback.print_exc()
        follow_address()
        time.sleep(600)


_ADDR = None


def follow_address():
    """Sunucunun IP'si çalışırken değişebilir: engel muafiyetleri, güvenlik duvarı ve gösterilen adres 10 dakika içinde uyar."""
    global _ADDR
    own = hp_mail.own.own_addresses()
    if not own:
        return
    if _ADDR not in (None, own):
        print(f"sunucunun adresi degisti: {' '.join(_ADDR)} -> {' '.join(own)}", flush=True)
        hp_sites.forget_ip()
        hp_addr._WAKE.set()
    ok = True
    for step in (hp_mail.own.panel_jail, hp_mail.own.mail_jail, *([hp_firewall.nginx_refresh] if own != _ADDR else [])):
        try:
            step()
        except Exception:
            ok = False
            traceback.print_exc()
    if ok:
        _ADDR = own


def migrate():
    """Eski sürümden kalan yapılandırmayı bir kez düzeltir. Açılışta MariaDB hazır olmayabilir; yeniden denenir."""
    todo = {"vhost": hp_sites.refresh_vhosts, "php-fpm": hp_sites.fpm_wait_all, "php-site": hp_sites.split_pools,
            "güvenlik duvarı": hp_firewall.setup, "yetki": hp_db.fix_grants, "e-posta": hp_mail.own.refresh}
    for _ in range(30):
        for name in list(todo):
            try:
                print(f"gecis {name}: {todo[name]()}", flush=True)
                del todo[name]
            except Exception as e:  # noqa: BLE001
                print(f"gecis {name} basarisiz, yeniden denenecek: {e}", flush=True)
        if not todo:
            return
        time.sleep(10)


def serve_webmail():
    """Webmail soketi; hpwebmail kullanıcısı e-posta sistemi kurulunca oluşur, o yüzden grubu sonradan verilir."""
    path = os.environ.get("HP_WEBMAIL_SOCK", "/run/hostpanel/webmail.sock")
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    old = os.umask(0o177)
    try:
        srv = Server(path, WebmailHandler)
    finally:
        os.umask(old)

    def grant():
        while True:
            try:
                shutil.chown(path, "root", "hpwebmail")
                os.chmod(path, 0o660)
                return
            except (LookupError, OSError):
                time.sleep(5)
    threading.Thread(target=grant, daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True, name="webmail").start()


def main():
    global ALLOWED_UIDS
    ALLOWED_UIDS = {0, panel_uid()}
    for d in (STATE_DIR, CUSTOM_DIR, PHP_DIR, GLOBAL_DIR):
        d.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    os.chmod(STATE_DIR, 0o700)
    if not SPOOL_DIR.exists():
        SPOOL_DIR.mkdir(mode=0o700)
        shutil.chown(SPOOL_DIR, "hostpanel", "hostpanel")
    hp_core.load_jobs()
    hp_siteext.ensure_pages()
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = Server(SOCK, Handler)
    shutil.chown(SOCK, "root", "hostpanel")
    os.chmod(SOCK, 0o660)
    threading.Thread(target=janitor, daemon=True).start()
    if os.environ.get("HP_MIGRATE", "1") == "1":
        threading.Thread(target=migrate, daemon=True, name="migrate").start()
        threading.Thread(target=hp_firewall.loop, daemon=True, name="firewall").start()
        threading.Thread(target=hp_transfer.loop, daemon=True, name="transfer").start()
        threading.Thread(target=hp_logarc.loop, daemon=True, name="logarc").start()
        threading.Thread(target=hp_ftp.loop, daemon=True, name="ftp").start()
        threading.Thread(target=hp_events.loop, daemon=True, name="events").start()
        threading.Thread(target=hp_addr.loop, daemon=True, name="addr").start()
        threading.Thread(target=hp_health.loop, daemon=True, name="health").start()
    if os.environ.get("HP_NOTIFY_LOOP", "1") == "1":
        threading.Thread(target=hp_notify.loop, daemon=True, name="notify").start()
    if os.environ.get("HP_QUOTA_LOOP", "1") == "1":
        threading.Thread(target=hp_quota.loop, daemon=True, name="quota").start()
        threading.Thread(target=hp_quota.guard, daemon=True, name="quota-guard").start()
        threading.Thread(target=hp_mail.watch_loop, daemon=True, name="mail").start()
        threading.Thread(target=hp_mail.guard.loop, daemon=True, name="mailguard").start()
    if "HP_WEBMAIL_SOCK" in os.environ or os.environ.get("HP_MIGRATE", "1") == "1":
        serve_webmail()
    if os.environ.get("HP_MIGRATE", "1") == "1" or hp_usage.TAG:
        threading.Thread(target=hp_usage.loop, daemon=True, name="usage").start()
    if os.environ.get("HP_METRICS_LOOP", "1") == "1":
        threading.Thread(target=hp_metrics.loop, daemon=True, name="metrics").start()
    print(f"hostpanel-helper hazir, {len(ACTIONS)} islem", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
