"""Kendi e-posta sistemimiz: Postfix (MTA) + Dovecot (IMAP/POP3) + Rspamd (spam, DKIM) + gönderim sınırı servisi.

Bütün alan adı / kutu / yönlendirme bilgisi tek bir durum dosyasındadır (mail-own.json, 600); Postfix ve Dovecot
haritaları her değişiklikte buradan yeniden üretilir. Sitelerin PHP'si dahil hiçbir yerel süreç kimlik
doğrulamadan posta gönderemez; kimliği doğrulanmış her ileti gönderim sınırından geçer.
"""
import contextlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

from hp_core import (
    CONF, NGX_AVAIL, NGX_ENABLED, PANEL_DOMAIN, STATE_ROOT, APT_ENV, HelperError, all_states, apt_update, atomic,
    check_int, must, run,
)

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
STATE = CONF_DIR / "mail-own.json"
# Testlerde kurulu servislere dokunmadan yalnızca dosya üretimi denenir
ROOT = Path(os.environ.get("HP_MAIL_ROOT", "/"))
LIVE = str(ROOT) == "/"
ETC = ROOT / "etc"
PF = ETC / "postfix"
PFH = PF / "hostpanel"
DC = ETC / "dovecot"
DCH = DC / "hostpanel"
LIMITS = ETC / "hostpanel/mail/limits.json"
RSPAMD = ETC / "rspamd"
DKIM_DIR = ROOT / "var/lib/rspamd/dkim"
VMAIL = ROOT / "var/vmail"
POLICY_DB = ROOT / "var/lib/hostpanel-mail/policy.db"
ACME = Path("/var/lib/hostpanel-acme")
TLS_DIR = ETC / "hostpanel/mail/tls"
VHOST = "hostpanel-webmail"
SELECTOR = "hp"
SERVICES = ("postfix", "dovecot", "rspamd", "hostpanel-mailpolicy", "hostpanel-webmail", "hostpanel-mailimport")
PORTS = {25: "SMTP", 465: "SMTPS", 587: "Submission", 993: "IMAPS", 995: "POP3S"}
PACKAGES = ["postfix", "dovecot-core", "dovecot-imapd", "dovecot-pop3d", "dovecot-lmtpd", "dovecot-managesieved",
            "dovecot-sieve", "rspamd", "dnsutils"]
DEFAULT_LIMITS = {"box_daily": 300, "box_hourly": 100, "domain_daily": 2000, "warn_pct": 80, "burst_rcpt": 60, "burst_min": 10, "burst_hold": 60}
APP_SLOTS = 5  # kutu başına uygulama şifresi (2FA açıkken); her biri ayrı Dovecot şifre dosyasındadır
MB = 1024 * 1024
MAIL_LOCK = threading.RLock()

DOMAIN_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
LOCAL_RE = re.compile(r"[a-z0-9]([a-z0-9._+-]{0,62}[a-z0-9_+-])?")
EMAIL_RE = re.compile(r"[a-z0-9._+-]{1,64}@(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")


# ---------------- durum ----------------

def load():
    try:
        s = json.loads(STATE.read_text())
    except FileNotFoundError:
        s = {}
    except ValueError:
        raise HelperError("e-posta durum dosyasi okunamadi (mail-own.json)")
    s.setdefault("active", False)
    s.setdefault("host", "")
    for k in ("domains", "boxes"):
        s.setdefault(k, {})
    s.setdefault("aliases", [])
    s.setdefault("next_alias", 1)
    s["limits"] = {**DEFAULT_LIMITS, **(s.get("limits") or {})}
    return s


def store(s):
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    atomic(STATE, json.dumps(s, indent=1, ensure_ascii=False), 0o600)


@contextlib.contextmanager
def change():
    """Durumu değiştirir ve haritaları yeniden üretir; üretim başarısızsa eski durum ve haritalar geri gelir."""
    with MAIL_LOCK:
        s = load()
        if not s["active"]:
            raise HelperError("e-posta sistemi etkin degil")
        old = json.loads(json.dumps(s))
        yield s
        store(s)
        try:
            render_maps(s)
        except Exception:
            store(old)
            with contextlib.suppress(Exception):
                render_maps(old)
            raise


def hostname():
    return load()["host"] or "localhost"


def check_domain(d):
    if not isinstance(d, str) or not DOMAIN_RE.fullmatch(d):
        raise HelperError("gecersiz alan adi")
    return d


def check_email(e):
    if not isinstance(e, str) or not EMAIL_RE.fullmatch(e.strip().lower()):
        raise HelperError("gecersiz e-posta adresi")
    return e.strip().lower()


def check_pw(pw):
    if not isinstance(pw, str) or not 10 <= len(pw) <= 128 or re.search(r"[\s\x00-\x1f\x7f]", pw):
        raise HelperError("sifre 10-128 karakter olmali ve bosluk icermemeli")
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"[0-9]", pw):
        raise HelperError("sifre harf ve rakam icermeli")
    return pw


def hash_pw(pw, salt=None):
    cmd = ["openssl", "passwd", "-6", "-stdin"] + (["-salt", salt] if salt else [])
    rc, out = run(cmd, input=pw + "\n")
    if rc or not out.startswith("$6$"):
        raise HelperError("sifre ozeti olusturulamadi")
    return out.strip()


def pw_field(h):
    """Dovecot'un şifre alanı. Kendi özetlerimiz SHA512-CRYPT'tir; mailcow'dan gelenler türünü başında taşır ({BLF-CRYPT}...)."""
    return h if h.startswith("{") else "{SHA512-CRYPT}" + h


_CRYPT_LOCK = threading.Lock()


def _verify_other(pw, h):
    """mailcow'dan taşınan özetler: crypt(3) türleri ve tuzlu SHA."""
    import base64
    import ctypes
    import hashlib
    kind, _, v = h[1:].partition("}")
    pw = pw.encode()
    if kind in ("BLF-CRYPT", "SHA256-CRYPT", "SHA512-CRYPT"):
        with _CRYPT_LOCK:   # crypt() sonucu ortak bir alana yazar
            lib = ctypes.CDLL("libcrypt.so.1")
            lib.crypt.restype, lib.crypt.argtypes = ctypes.c_char_p, (ctypes.c_char_p, ctypes.c_char_p)
            out = lib.crypt(pw, v.encode())
        return bool(out) and secrets.compare_digest(out, v.encode())
    algo = {"SSHA": "sha1", "SSHA256": "sha256", "SSHA512": "sha512"}.get(kind)
    try:
        raw = base64.b64decode(v, validate=True)
    except ValueError:
        return False
    n = hashlib.new(algo).digest_size if algo else 0
    return bool(n) and len(raw) > n and secrets.compare_digest(hashlib.new(algo, pw + raw[n:]).digest(), raw[:n])


def verify_pw(pw, h):
    if (h or "").startswith("{"):
        return isinstance(pw, str) and 0 < len(pw) <= 256 and not re.search(r"[\n\x00]", pw) and _verify_other(pw, h)
    m = re.fullmatch(r"\$6\$([^$]+)\$.+", h or "")
    if not m or not isinstance(pw, str) or "\n" in pw or len(pw) > 256:
        return False
    return secrets.compare_digest(hash_pw(pw, m.group(1)), h)


def get_domain(s, d):
    check_domain(d)
    if d not in s["domains"]:
        raise HelperError("e-posta alan adi bulunamadi")
    return s["domains"][d]


def boxes_of(s, d):
    return {a: b for a, b in s["boxes"].items() if a.endswith("@" + d)}


# ---------------- harita üretimi ----------------

def _dbtype():
    rc, out = run(["postconf", "-h", "default_database_type"]) if LIVE else (0, "hash")
    return out.strip() if rc == 0 and out.strip() in ("hash", "lmdb", "btree") else "hash"


def _newer(path, old_ns):
    """Dovecot ve Postfix değişikliği saniyelik değiştirilme zamanından anlar: aynı saniyedeki ikinci yazımda
    dosyayı yeniden okumazlar (eski şifre geçerli kalır). Zaman her yazımda en az bir saniye ilerletilir."""
    new = os.stat(path).st_mtime_ns
    if old_ns and new // 10 ** 9 <= old_ns // 10 ** 9:
        new = (old_ns // 10 ** 9 + 1) * 10 ** 9
        os.utime(path, ns=(new, new))


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


def _own(path, group, mode):
    if LIVE:
        shutil.chown(path, "root", group)
    os.chmod(path, mode)


def render_maps(s):
    """Alan adı, kutu, yönlendirme ve gönderici haritalarını durumdan üretir."""
    for p in (PFH, DCH, LIMITS.parent):
        p.mkdir(parents=True, exist_ok=True)
    # MX kaydı doğrulanmamış alan adı posta akışına girmez: başkasının alan adını ekleyen biri, bu sunucudan
    # o alan adına yazılan postaları kendi kutusuna çekemez, o adresle de gönderemez
    act_d = {d for d, x in s["domains"].items() if x.get("active", True) and not x.get("pending")}
    login_d = {d for d, x in s["domains"].items() if x.get("active", True)}
    logins = {a: b for a, b in s["boxes"].items() if b.get("active", True) and a.partition("@")[2] in login_d}
    boxes = {a: b for a, b in s["boxes"].items() if b.get("active", True) and a.partition("@")[2] in act_d}
    alias = {}
    for al in s["aliases"]:
        if al.get("active", True) and al["address"].rpartition("@")[2] in act_d:
            alias[al["address"]] = list(al["goto"])
    catch = {a[1:] for a in alias if a.startswith("@")}
    senders = {a: {a} for a in boxes}
    for a, gotos in alias.items():
        own = {g for g in gotos if g in boxes}
        if own:
            senders.setdefault(a, set()).update(own)
    import hp_addr
    lines = {
        "cikis": [f"@{d} {t}:" for d, t in sorted(hp_addr.routing(sorted(act_d))[1].items())],
        "domains": [f"{d} OK" for d in sorted(act_d)],
        "mailboxes": [f"{a} OK" for a in sorted(boxes)],
        # catch-all varken kutular kendi adreslerine sabitlenir; yoksa postfix hepsini catch-all'a yollar
        "aliases": [f"{a} {','.join(g)}" for a, g in sorted(alias.items())]
        + [f"{a} {a}" for a in sorted(boxes) if a.partition('@')[2] in catch and a not in alias],
        "senders": [f"{a} {','.join(sorted(v))}" for a, v in sorted(senders.items())],
    }
    for name, rows in lines.items():
        f = PFH / name
        db = f.with_name(name + (".lmdb" if LIVE and _dbtype() == "lmdb" else ".db"))
        old, old_db = _mtime(f), _mtime(db)
        atomic(f, "\n".join(rows) + "\n", 0o640)
        if LIVE:
            _own(f, "postfix", 0o640)
            must(["postmap", f"{_dbtype()}:{f}"], "postfix haritasi olusturulamadi")
            _newer(db, old_db)
        _newer(f, old)
    # 2FA açık kutuda asıl şifre IMAP/SMTP'de geçmez: webmail'in ayrı anahtarı (yalnızca 127.0.0.1) ve uygulama şifreleri
    import hashlib
    users = [f"{a}:" + (f"{{SHA256.HEX}}{hashlib.sha256(b['web'].encode()).hexdigest()}" if b.get("totp") else pw_field(b["hash"]))
             + f":vmail:vmail::{VMAIL}/{a.partition('@')[2]}/{a.partition('@')[0]}::"
             f"userdb_quota_rule=*:storage={int(b.get('quota_mb') or 0)}M" + (" allow_nets=127.0.0.1" if b.get("totp") else "")
             for a, b in sorted(logins.items())]
    files = {"users": users}
    for i in range(APP_SLOTS):
        files[f"apps{i + 1}"] = [f"{a}:{{SHA256.HEX}}{b['apps'][i]['hash']}::::::" for a, b in sorted(logins.items())
                                 if b.get("totp") and len(b.get("apps", [])) > i]
    import hp_mailguard
    files["destek"] = hp_mailguard.support_lines(logins)
    for name, rows in files.items():
        old = _mtime(DCH / name)
        atomic(DCH / name, "\n".join(rows) + "\n", 0o640)
        _own(DCH / name, "dovecot", 0o640)
        _newer(DCH / name, old)
    lim = {k: s["limits"][k] for k in ("box_daily", "box_hourly", "domain_daily")}
    lim["boxes"] = {a: b["daily_limit"] for a, b in s["boxes"].items() if b.get("daily_limit")}
    lim["domains"] = {d: x["daily_limit"] for d, x in s["domains"].items() if x.get("daily_limit")}
    lim.update(hp_mailguard.limits_extra(s))
    atomic(LIMITS, json.dumps(lim), 0o640)
    _own(LIMITS, "hpmail", 0o640)


MAIN_CF = """# hostpanel tarafindan uretilir (helper/hp_mailown.py); elle duzenleme
compatibility_level = 2
myhostname = {host}
myorigin = $myhostname
mydestination = localhost
mynetworks = 127.0.0.1/32
inet_interfaces = all
inet_protocols = {proto}
smtpd_banner = $myhostname ESMTP
biff = no
append_dot_mydomain = no
smtputf8_enable = no
enable_long_queue_ids = yes
alias_maps = {db}:/etc/aliases
alias_database = {db}:/etc/aliases
message_size_limit = 52428800
mailbox_size_limit = 0
virtual_mailbox_limit = 0
maximal_queue_lifetime = 3d
bounce_queue_lifetime = 1d
delay_warning_time = 4h

virtual_mailbox_domains = {db}:/etc/postfix/hostpanel/domains
virtual_mailbox_maps = {db}:/etc/postfix/hostpanel/mailboxes
virtual_alias_maps = {db}:/etc/postfix/hostpanel/aliases
virtual_alias_domains =
virtual_transport = lmtp:unix:private/dovecot-lmtp
smtpd_sender_login_maps = {db}:/etc/postfix/hostpanel/senders

# Sistemdeki kullanicilar (sitelerin PHP'si dahil) sendmail ile posta birakamaz; SMTP oturumu acmalidir
authorized_submit_users = root, vmail
allow_percent_hack = no

smtpd_tls_cert_file = {cert}
smtpd_tls_key_file = {key}
smtpd_tls_security_level = may
smtpd_tls_auth_only = yes
smtpd_tls_loglevel = 1
smtpd_tls_protocols = !SSLv2, !SSLv3, !TLSv1, !TLSv1.1
smtpd_tls_mandatory_protocols = !SSLv2, !SSLv3, !TLSv1, !TLSv1.1
smtp_tls_security_level = may
smtp_tls_CAfile = /etc/ssl/certs/ca-certificates.crt
smtp_tls_loglevel = 1

smtpd_sasl_auth_enable = no
smtpd_sasl_type = dovecot
smtpd_sasl_path = private/auth
smtpd_sasl_security_options = noanonymous

smtpd_helo_required = yes
disable_vrfy_command = yes
strict_rfc821_envelopes = yes
# mynetworks'e izin verilmez: yerel surecler de disariya ancak kimlik dogrulayarak posta gonderir
smtpd_relay_restrictions = reject_unauth_destination
smtpd_helo_restrictions = reject_invalid_helo_hostname, reject_non_fqdn_helo_hostname
smtpd_sender_restrictions = reject_non_fqdn_sender, reject_unknown_sender_domain
smtpd_recipient_restrictions = reject_non_fqdn_recipient, reject_unauth_destination, reject_unlisted_recipient, check_policy_service unix:private/quota-status
smtpd_data_restrictions = reject_unauth_pipelining
smtpd_recipient_limit = 200
smtpd_client_connection_rate_limit = 60
smtpd_client_auth_rate_limit = 30
smtpd_client_message_rate_limit = 200
smtpd_error_sleep_time = 1s
smtpd_soft_error_limit = 5
smtpd_hard_error_limit = 12

smtpd_milters = unix:/run/rspamd/hostpanel-milter.sock
milter_protocol = 6
milter_mail_macros = i {{mail_addr}} {{client_addr}} {{client_name}} {{auth_authen}}
milter_default_action = accept

# Cikis adresi (Ayarlar > Adres ve IP). Havuz bossa sunucunun varsayilan adresi kullanilir.
default_transport = {out}
sender_dependent_default_transport_maps = {db}:/etc/postfix/hostpanel/cikis
"""

SUBMISSION = """  -o smtpd_sasl_auth_enable=yes
  -o smtpd_client_restrictions=permit_sasl_authenticated,reject
  -o smtpd_helo_restrictions=
  -o smtpd_sender_restrictions=reject_non_fqdn_sender,reject_sender_login_mismatch
  -o smtpd_relay_restrictions=permit_sasl_authenticated,reject
  -o smtpd_recipient_restrictions=reject_non_fqdn_recipient,reject_unknown_recipient_domain,permit_sasl_authenticated,reject
  -o smtpd_end_of_data_restrictions=check_policy_service,unix:/run/hostpanel-mail/policy.sock
  -o milter_macro_daemon_name=ORIGINATING
  -o cleanup_service_name=subclean
"""

MASTER_CF = """# hostpanel tarafindan uretilir (helper/hp_mailown.py); elle duzenleme
smtp      inet  n       -       n       -       -       smtpd
submission inet n       -       n       -       -       smtpd
  -o syslog_name=postfix/submission
  -o smtpd_tls_security_level=encrypt
{sub}smtps     inet  n       -       n       -       -       smtpd
  -o syslog_name=postfix/smtps
  -o smtpd_tls_wrappermode=yes
{sub}127.0.0.1:10587 inet n - n - - smtpd
  -o syslog_name=postfix/webmail
  -o smtpd_tls_security_level=none
  -o smtpd_tls_auth_only=no
  -o smtpd_client_connection_rate_limit=0
  -o smtpd_client_auth_rate_limit=0
  -o smtpd_client_message_rate_limit=0
{sub}pickup    unix  n       -       n       60      1       pickup
cleanup   unix  n       -       n       -       0       cleanup
  -o header_checks=pcre:/etc/postfix/hostpanel/incoming_headers
  -o nested_header_checks=
subclean  unix  n       -       n       -       0       cleanup
  -o header_checks=pcre:/etc/postfix/hostpanel/submission_headers
  -o nested_header_checks=
qmgr      unix  n       -       n       300     1       qmgr
tlsmgr    unix  -       -       n       1000?   1       tlsmgr
rewrite   unix  -       -       n       -       -       trivial-rewrite
bounce    unix  -       -       n       -       0       bounce
defer     unix  -       -       n       -       0       bounce
trace     unix  -       -       n       -       0       bounce
verify    unix  -       -       n       -       1       verify
flush     unix  n       -       n       1000?   0       flush
proxymap  unix  -       -       n       -       -       proxymap
proxywrite unix -       -       n       -       1       proxymap
smtp      unix  -       -       n       -       -       smtp
relay     unix  -       -       n       -       -       smtp
  -o syslog_name=postfix/$service_name
showq     unix  n       -       n       -       -       showq
error     unix  -       -       n       -       -       error
retry     unix  -       -       n       -       -       error
discard   unix  -       -       n       -       -       discard
local     unix  -       n       n       -       -       local
virtual   unix  -       n       n       -       -       virtual
lmtp      unix  -       -       n       -       -       lmtp
anvil     unix  -       -       n       -       1       anvil
scache    unix  -       -       n       -       1       scache
postlog   unix-dgram n  -       n       -       1       postlogd
{out}"""

DOVECOT_CF = """# hostpanel tarafindan uretilir (helper/hp_mailown.py); elle duzenleme
protocols = imap pop3 lmtp sieve
listen = {listen}
base_dir = /run/dovecot/
login_greeting = Hazir.

ssl = yes
ssl_cert = <{cert}
ssl_key = <{key}
ssl_min_protocol = TLSv1.2
ssl_prefer_server_ciphers = yes
{dh}disable_plaintext_auth = yes

auth_mechanisms = plain login
auth_username_format = %Lu
auth_username_chars = abcdefghijklmnopqrstuvwxyz0123456789.-_+@
auth_failure_delay = 2 secs
# onbellek yok: kullanicilar zaten bellekteki dosyadan okunur, degisen sifre onbellekte gecerli kalmasin
auth_cache_size = 0
# 5651: hatali giriste kullanici adi, her oturumda baglanti noktasi ve aktarilan veri yazilir (sifre hicbir zaman yazilmaz)
auth_verbose = yes
login_log_format_elements = user=<%u> method=%m rip=%r lip=%l lport=%a mpid=%e %c session=<%{{session}}>
passdb {{
  driver = passwd-file
  args = scheme=SHA512-CRYPT username_format=%u /etc/dovecot/hostpanel/users
}}
""" + "".join(f"""passdb {{{{
  driver = passwd-file
  args = scheme=SHA256.HEX username_format=%u /etc/dovecot/hostpanel/apps{i + 1}
}}}}
""" for i in range(APP_SLOTS)) + """# yoneticinin destek girisi (hp_mailguard): kisa sureli, yalnizca imap ve sieve, yalnizca 127.0.0.1
passdb {{
  driver = passwd-file
  args = scheme=SHA256.HEX username_format=%s/%u /etc/dovecot/hostpanel/destek
}}
userdb {{
  driver = passwd-file
  args = username_format=%u /etc/dovecot/hostpanel/users
}}

mail_location = maildir:~/Maildir
mail_uid = vmail
mail_gid = vmail
first_valid_uid = {uid}
last_valid_uid = {uid}
mail_privileged_group = vmail
mail_max_userip_connections = 40
# listescape: klasör adında nokta kullanılabilsin (örn. "Örnek A.Ş.")
mail_plugins = $mail_plugins quota listescape

namespace inbox {{
  inbox = yes
  separator = /
  mailbox Drafts {{
    auto = subscribe
    special_use = \\Drafts
  }}
  mailbox Sent {{
    auto = subscribe
    special_use = \\Sent
  }}
  mailbox Junk {{
    auto = subscribe
    special_use = \\Junk
    autoexpunge = 30d
  }}
  mailbox Trash {{
    auto = subscribe
    special_use = \\Trash
    autoexpunge = 30d
  }}
  mailbox Archive {{
    auto = subscribe
    special_use = \\Archive
  }}
}}

protocol imap {{
  mail_plugins = $mail_plugins imap_quota last_login
}}
protocol pop3 {{
  mail_plugins = $mail_plugins last_login
  pop3_logout_format = in=%i out=%o top=%t/%p retr=%r/%b del=%d/%m size=%s
}}
protocol lmtp {{
  mail_plugins = $mail_plugins sieve
  postmaster_address = postmaster@{host}
}}

service imap-login {{
  inet_listener imap {{
    address = 127.0.0.1
    port = 143
  }}
  inet_listener imaps {{
    port = 993
    ssl = yes
  }}
}}
service pop3-login {{
  inet_listener pop3 {{
    port = 0
  }}
  inet_listener pop3s {{
    port = 995
    ssl = yes
  }}
}}
service managesieve-login {{
  inet_listener sieve {{
    address = 127.0.0.1
    port = 4190
  }}
}}
# Paketin varsayilan soketleri herkese aciktir. lmtp'ye baglanan bir site her kutuya, istedigi gonderen adiyla,
# denetimsiz ileti birakabilirdi; teslimi yalnizca postfix yapar.
service indexer {{
  unix_listener indexer {{
    mode = 0600
    user = vmail
  }}
}}
service lmtp {{
  unix_listener lmtp {{
    mode = 0
  }}
  unix_listener /var/spool/postfix/private/dovecot-lmtp {{
    mode = 0600
    user = postfix
    group = postfix
  }}
}}
service auth {{
  unix_listener /var/spool/postfix/private/auth {{
    mode = 0660
    user = postfix
    group = postfix
  }}
}}
# Webmail butun kullanicilar icin 127.0.0.1'den baglanir; IP cezasi herkesi yavaslatirdi. Kaba kuvveti
# webmail'in kendi sayaci, auth_failure_delay ve fail2ban karsilar.
service anvil {{
  unix_listener anvil-auth-penalty {{
    mode = 0
  }}
}}
service quota-status {{
  executable = quota-status -p postfix
  unix_listener /var/spool/postfix/private/quota-status {{
    mode = 0660
    user = postfix
    group = postfix
  }}
  client_limit = 1
}}

plugin {{
  quota = count:User quota
  quota_vsizes = yes
  quota_grace = 0%%
  quota_status_success = DUNNO
  quota_status_nouser = DUNNO
  quota_status_overquota = "552 5.2.2 Posta kutusu dolu"
  sieve = file:~/sieve;active=~/.dovecot.sieve
  sieve_before = /etc/dovecot/hostpanel/spam.sieve
  sieve_max_redirects = 3
  sieve_redirect_envelope_from = recipient
  sieve_user_log = ~/.dovecot.sieve.log
  last_login_dict = file:~/.last_login
  last_login_key = last-login
}}
"""

SPAM_SIEVE = """require ["fileinto"];
if header :is "X-Spam" "Yes" {
  fileinto "Junk";
  stop;
}
"""

SUB_HEADERS = """/^Received:.*\\(Authenticated sender:.*/ IGNORE
/^X-Originating-IP:/ IGNORE
/^User-Agent:/ IGNORE
/^X-Mailer:/ IGNORE
/^Authentication-Results[[:space:]]*:/ IGNORE
"""

# Gelen iletideki doğrulama sonucu gönderenin iddiasıdır; yalnızca bizim Rspamd'nin sonradan eklediği başlık kalır
# (milter'ın eklediği başlıklara header_checks uygulanmaz)
IN_HEADERS = "/^Authentication-Results[[:space:]]*:/ IGNORE\n"

RSPAMD_FILES = {
    # Soket yalnızca postfix'e açık: port olsaydı yerel bir süreç başkasının alan adıyla DKIM imzası attırabilirdi
    "local.d/worker-proxy.inc": """bind_socket = "/run/rspamd/hostpanel-milter.sock mode=0660";
milter = yes;
timeout = 120s;
count = 2;
upstream "local" {
  default = yes;
  self_scan = yes;
}
""",
    "local.d/worker-normal.inc": "enabled = false;\n",
    "local.d/worker-controller.inc": "enabled = false;\n",
    "local.d/dkim_signing.conf": """enabled = true;
path = "/var/lib/rspamd/dkim/$domain.$selector.key";
selector = "hp";
sign_authenticated = true;
sign_local = false;
allow_username_mismatch = true;
allow_hdrfrom_mismatch = false;
use_domain = "header";
use_esld = false;
try_fallback = true;
""",
    "local.d/actions.conf": "reject = 15;\nadd_header = 6;\ngreylist = null;\n",
    "local.d/milter_headers.conf": 'use = ["authentication-results", "x-spam-level"];\nauthenticated_headers = [];\n',
    "local.d/classifier-bayes.conf": "enabled = false;\n",
    "local.d/greylist.conf": "enabled = false;\n",
    "local.d/ratelimit.conf": "enabled = false;\n",
    "local.d/logging.inc": 'type = "syslog";\nfacility = "mail";\nlevel = "notice";\n',
}

# Dışarıdan gelen her iletiyi çözümleyen süreç: açığı çıkarsa sistem dosyalarına ve ayrıcalıklara ulaşamasın
RSPAMD_UNIT = """# hostpanel tarafindan uretilir (helper/hp_mailown.py)
[Service]
NoNewPrivileges=yes
ProtectSystem=full
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
LockPersonality=yes
"""

F2B = """# hostpanel tarafindan yonetilir (kendi e-posta sistemi)
[hostpanel-mail]
enabled = true
filter = hostpanel-mail
backend = systemd
port = smtp,submission,465,imaps,pop3s
# sunucunun kendi adresleri: bir sitenin hatali istekleri panelin ve oteki sitelerin baglantisini kesmesin
ignoreip = %(default/ignoreip)s __SELF__
maxretry = 8
findtime = 10m
bantime = 2h

[hostpanel-webmail]
enabled = true
filter = hostpanel-webmail
backend = systemd
port = smtp,submission,465,imaps,pop3s,http,https
ignoreip = %(default/ignoreip)s __SELF__
maxretry = 8
findtime = 10m
bantime = 2h
"""
F2B_FILTER = """# Postfix SASL ve Dovecot hatali girisleri. Yalnizca posta portlarini kapatir: 2FA acildiktan sonra telefonu eski
# sifreyle denemeye devam eden kullanici webmail'e girip uygulama sifresi alabilmelidir
[INCLUDES]
before = common.conf
[Definition]
_daemon = (?:postfix(?:/[\\w-]+)+|dovecot)
failregex = ^%(__prefix_line)swarning: [^\\[]*\\[<HOST>\\]: SASL \\S+ authentication failed
            ^%(__prefix_line)s(?:imap|pop3|managesieve)-login: .*\\(auth failed, \\d+ attempts.*rip=<HOST>,
ignoreregex =
journalmatch = SYSLOG_FACILITY=2
"""
F2B_WEB_FILTER = """# Webmail hatali girisleri
[INCLUDES]
before = common.conf
[Definition]
_daemon = (?:uvicorn|python3?)
failregex = ^%(__prefix_line)shostpanel webmail login failed ip=<HOST> user=
ignoreregex =
journalmatch = _SYSTEMD_UNIT=hostpanel-webmail.service
"""

WEB_VHOST = """# hostpanel webmail - helper/hp_mailown.py uretir; elle duzenleme
limit_req_zone $binary_remote_addr zone=hp_webmail:5m rate=30r/m;
server {{
    listen 80;
    listen [::]:80;
    server_name {host};
    server_tokens off;
    location ^~ /.well-known/acme-challenge/ {{
        root /var/lib/hostpanel-acme;
    }}
    location / {{
        return 301 https://$host$request_uri;
    }}
}}
server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {host};
    ssl_certificate {cert};
    ssl_certificate_key {key};
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
    server_tokens off;
    client_max_body_size 40m;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    location ~ ^/(login|forgot|reset|destek)$ {{
        limit_req zone=hp_webmail burst=15 nodelay;
        limit_req_status 429;
        client_max_body_size 64k;
        proxy_pass http://unix:/run/hostpanel-webmail/web.sock;
    }}
    location ^~ /static/ {{
        proxy_pass http://unix:/run/hostpanel-webmail/web.sock;
        gzip on;
        gzip_min_length 1024;
        gzip_types text/css text/javascript application/javascript image/svg+xml;
        gzip_vary on;
    }}
    location / {{
        proxy_read_timeout 300;
        proxy_pass http://unix:/run/hostpanel-webmail/web.sock;
    }}
}}
"""

RENEW_HOOK = """#!/bin/sh
# hostpanel: e-posta sunucusunun sertifikasi yenilenince servisler yeni sertifikayi okusun
[ "$RENEWED_LINEAGE" = "/etc/letsencrypt/live/{host}" ] || exit 0
systemctl reload postfix dovecot nginx
"""


# ---------------- kurulum ----------------

def suggest_host():
    base = PANEL_DOMAIN
    for p in ("panel.", "hostpanel.", "cp.", "admin."):
        if base.startswith(p) and base.count(".") >= 2:
            base = base[len(p):]
            break
    return f"mail.{base}" if base else ""


def busy_ports(ports=PORTS):
    """Dinlenen e-posta portları: {port: süreç adı}"""
    rc, out = run(["ss", "-ltnpH"], timeout=15)
    found = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4 or not parts[3].rpartition(":")[2].isdigit():
            continue
        port = int(parts[3].rpartition(":")[2])
        if port in ports:
            m = re.search(r'users:\(\("([^"]+)"', line)
            found[port] = m.group(1) if m else "?"
    return found


def check_host(host):
    host = check_domain(str(host or "").strip().lower())
    if host == PANEL_DOMAIN:
        raise HelperError(f"e-posta sunucusunun adi panelin adresinden farkli olmali (orn. {suggest_host()})")
    for st in all_states():
        names = {st["domain"], "www." + st["domain"], *(a["name"] for a in st.get("aliases", []))}
        if host in names:
            raise HelperError(f"{host} bir site olarak kullaniliyor; baska bir ad sec (orn. mail.{host})")
    return host


def tls_paths(host):
    live = Path(f"/etc/letsencrypt/live/{host}")
    if (live / "fullchain.pem").exists():
        return str(live / "fullchain.pem"), str(live / "privkey.pem"), True
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(TLS_DIR, 0o700)
    crt, key = TLS_DIR / f"{host}.crt", TLS_DIR / f"{host}.key"
    if not crt.exists():
        must(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "3650", "-subj", f"/CN={host}",
              "-addext", f"subjectAltName=DNS:{host}", "-keyout", str(key), "-out", str(crt)],
             "gecici sertifika olusturulamadi")
        os.chmod(key, 0o600)
    return str(crt), str(key), False


def _ipv6():
    rc, out = run(["ip", "-6", "addr", "show", "scope", "global"], timeout=10)
    return rc == 0 and "inet6" in out


def render_postfix(s):
    import hp_addr
    cert, key, _ = tls_paths(s["host"])
    main, _, lines = hp_addr.routing(())
    atomic(PF / "main.cf", MAIN_CF.format(host=s["host"], proto="all" if _ipv6() else "ipv4", db=_dbtype(), cert=cert, key=key, out=main))
    # pcre eklentisi ayrı pakettir; yoksa aynı kurallar regexp ile çalışır
    atomic(PF / "master.cf", MASTER_CF.format(sub=SUBMISSION, out=lines).replace("pcre:", "regexp:"))


def render_services(s):
    """Postfix, Dovecot, Rspamd ayar dosyalarını yazar."""
    import pwd
    host = s["host"]
    cert, key, _ = tls_paths(host)
    v6 = _ipv6()
    uid = pwd.getpwnam("vmail").pw_uid if LIVE else 5000
    for p in (PFH, DCH, RSPAMD / "local.d"):
        p.mkdir(parents=True, exist_ok=True)
    dh = Path("/usr/share/dovecot/dh.pem")
    render_postfix(s)
    atomic(PFH / "submission_headers", SUB_HEADERS)
    atomic(PFH / "incoming_headers", IN_HEADERS)
    atomic(DC / "dovecot.conf", DOVECOT_CF.format(
        host=host, cert=cert, key=key, uid=uid, listen="*, ::" if v6 else "*",
        dh=f"ssl_dh = <{dh}\n" if dh.exists() else "").replace("%%", "%"))
    atomic(DCH / "spam.sieve", SPAM_SIEVE)
    for name, text in RSPAMD_FILES.items():
        atomic(RSPAMD / name, text)
    d = ETC / "systemd/system/rspamd.service.d"
    d.mkdir(parents=True, exist_ok=True)
    atomic(d / "hostpanel.conf", RSPAMD_UNIT)
    if LIVE:
        run(["systemctl", "daemon-reload"])
    if LIVE:
        must(["sievec", str(DCH / "spam.sieve")], "spam kurali derlenemedi")
        os.chmod(DCH / "spam.svbin", 0o644)


def _users():
    for name, home in (("vmail", "/var/vmail"), ("hpmail", "/nonexistent"), ("hpwebmail", "/nonexistent")):
        if run(["id", name])[0]:
            must(["useradd", "--system", "--no-create-home", "--home-dir", home, "--shell", "/usr/sbin/nologin",
                  "--user-group", name], f"{name} kullanicisi olusturulamadi")
    VMAIL.mkdir(parents=True, exist_ok=True)
    shutil.chown(VMAIL, "vmail", "vmail")
    os.chmod(VMAIL, 0o750)
    DKIM_DIR.mkdir(parents=True, exist_ok=True)
    shutil.chown(DKIM_DIR, "root", "_rspamd")
    os.chmod(DKIM_DIR, 0o750)
    must(["usermod", "-aG", "_rspamd", "postfix"], "postfix grubu ayarlanamadi")


def _keep_original(path):
    path = Path(path)
    bak = path.with_name(path.name + ".hostpanel-asil")
    if path.exists() and not bak.exists():
        shutil.copy2(path, bak)


def _issue_cert(job, host, hook_text=RENEW_HOOK, hook_name="hostpanel-mail.sh"):
    email = CONF.get("ADMIN_EMAIL", "")
    cmd = ["certbot", "certonly", "--webroot", "-w", str(ACME), "-d", host, "--cert-name", host, "--non-interactive",
           "--agree-tos", "--keep-until-expiring"] + (["--email", email] if email else
                                                      ["--register-unsafely-without-email"])
    rc, out = run(cmd, timeout=300)
    if rc:
        job.log("UYARI: Let's Encrypt sertifikasi alinamadi; simdilik kendinden imzali sertifika kullanilacak.")
        job.log(out[-700:])
        return False
    hook = Path("/etc/letsencrypt/renewal-hooks/deploy") / hook_name
    hook.parent.mkdir(parents=True, exist_ok=True)
    atomic(hook, hook_text.format(host=host), 0o755)
    job.log(f"SSL sertifikasi hazir: {host}")
    return True


def render_vhost(host):
    from hp_core import CONFIG_LOCK
    from hp_sites import nginx_test_reload
    cert, key, _ = tls_paths(host)
    ACME.mkdir(parents=True, exist_ok=True)
    with CONFIG_LOCK:
        f, link = NGX_AVAIL / VHOST, NGX_ENABLED / VHOST
        old = f.read_text() if f.exists() else None

        def restore():
            if old is None:
                link.unlink(missing_ok=True)
                f.unlink(missing_ok=True)
            else:
                atomic(f, old)
        atomic(f, WEB_VHOST.format(host=host, cert=cert, key=key))
        if not link.exists():
            link.symlink_to(f)
        nginx_test_reload(restore)


def _names_in(text):
    """nginx dosyasındaki bütün server_name değerleri."""
    text = re.sub(r"(?m)#.*$", "", text)
    return {n.strip("\"'").lower() for m in re.findall(r"\bserver_name\s+([^;]+);", text) for n in m.split()}


def foreign_vhosts(host):
    """Posta adını tutan, bizim yazmadığımız nginx kayıtları: [(yol, yalnızca posta adları mı)].
    Örnek: elle kurulmuş mailcow'un eski kaydı. Aynı ad iki kayıtta olursa nginx ilkini kullanır, webmail açılmaz."""
    base = host.split(".", 1)[1]
    mail = {host, *(f"{x}.{base}" for x in ("autodiscover", "autoconfig", "mta-sts", "webmail", "mail"))}
    found = []
    for f in [*sorted(NGX_ENABLED.iterdir()), *sorted((NGX_ENABLED.parent / "conf.d").glob("*.conf"))]:
        if f.name == VHOST or f.name.startswith("."):
            continue
        try:
            names = _names_in(f.read_text())
        except (OSError, UnicodeDecodeError):
            continue
        if host in names:
            found.append((f, f.is_symlink() and f.parent == NGX_ENABLED and names <= mail))
    return found


def check_vhosts(host):
    bad = [str(f) for f, movable in foreign_vhosts(host) if not movable]
    if bad:
        raise HelperError(f"{host} adini baska bir nginx kaydi kullaniyor: {', '.join(bad)}; once o kayittan {host} adini cikar")


def park_vhosts(job, s, host):
    """Eski posta kaydını devreden çıkarır: yalnızca sites-enabled bağlantısı kalkar, dosyanın kendisi durur."""
    check_vhosts(host)
    for f, _ in foreign_vhosts(host):
        s.setdefault("parked", {})[f.name] = os.readlink(f)
        store(s)
        f.unlink()
        job.log(f"{host} adini tutan eski nginx kaydi devreden cikarildi (dosyasi silinmedi): {f.name}")


def unpark_vhosts(s):
    """Kendi e-posta sistemimiz durdurulunca eski kayıtları geri bağlar."""
    for name, target in s.pop("parked", {}).items():
        link = NGX_ENABLED / name
        if not os.path.lexists(link) and (NGX_ENABLED / target).exists():
            link.symlink_to(target)
            if run(["nginx", "-t"])[0]:
                link.unlink()


def _firewall(s, on):
    rc, out = run(["ufw", "status"])
    if rc or "Status: active" not in out:
        return
    if on:
        opened = [p for p in PORTS if not re.search(rf"^{p}/tcp\s", out, re.M)]
        for p in opened:
            run(["ufw", "allow", f"{p}/tcp"])
        s["ufw"] = sorted(set(s.get("ufw", [])) | set(opened))
    else:
        for p in s.pop("ufw", []):
            run(["ufw", "delete", "allow", f"{p}/tcp"])


LOCAL_PORTS = "143,4190,10587"  # yalnızca webmail'in kullandığı iç portlar


def out_rules():
    """Sunucudaki siteler (PHP) iç posta portlarına bağlanıp fail2ban'a görünmeden şifre deneyemez, 25'ten doğrudan dışarı
    posta atamaz (ele geçirilen bir site sunucunun adresini kara listeye sokamaz). 465/587 ile kimlik doğrulayarak gönderim açık."""
    own = lambda u: ["-m", "owner", "--uid-owner", u, "-j", "RETURN"]  # noqa: E731
    syn, rst = ["-p", "tcp", "--syn"], ["-j", "REJECT", "--reject-with", "tcp-reset"]
    inner, users = ["-o", "lo", *syn, "-m", "multiport", "--dports", LOCAL_PORTS], ["-o", "lo", *syn, "-m", "multiport", "--dports", "465,587,993,995"]
    smtp = ["!", "-o", "lo", *syn, "--dport", "25"]
    return [own("root"), [*inner, *own("hpwebmail")], [*inner, *rst], [*smtp, *own("postfix")], [*smtp, *rst],
            [*users, "-m", "hashlimit", "--hashlimit-above", "120/min", "--hashlimit-burst", "60", "--hashlimit-name", "hpposta", *rst]]


def guard_ports(on=True):
    """HP-OUT zincirini kurar / kaldırır; ufw'nin zincirlerine dokunmaz. Yeniden başlatma ve ufw sıfırlaması sonrası watch() geri kurar."""
    if not LIVE:
        return
    for ipt in ("iptables", "ip6tables"):
        has = run([ipt, "-w", "5", "-C", "OUTPUT", "-j", "HP-OUT"])[0] == 0
        if on and has:
            continue
        run([ipt, "-w", "5", "-D", "OUTPUT", "-j", "HP-OUT"])
        run([ipt, "-w", "5", "-F", "HP-OUT"])
        if not on:
            run([ipt, "-w", "5", "-X", "HP-OUT"])
            continue
        run([ipt, "-w", "5", "-N", "HP-OUT"])
        bad = [out for rc, out in (run([ipt, "-w", "5", "-A", "HP-OUT", *r]) for r in out_rules()) if rc]
        if bad:  # yarım kural kümesi devreye girmesin
            print(f"cikis kurallari kurulamadi ({ipt}): {bad[0][-200:]}", flush=True)
            continue
        run([ipt, "-w", "5", "-I", "OUTPUT", "1", "-j", "HP-OUT"])


def restart_all():
    must(["systemctl", "daemon-reload"], "systemd yenilenemedi")
    for u in ("hostpanel-mailpolicy", "rspamd", "dovecot", "postfix", "hostpanel-webmail", "hostpanel-mailimport"):
        must(["systemctl", "enable", u], f"{u} etkinlestirilemedi", timeout=60)
        must(["systemctl", "restart", u], f"{u} baslatilamadi", timeout=120)


def validate():
    must(["postfix", "check"], "postfix ayarlari hatali")
    must(["doveconf", "-n"], "dovecot ayarlari hatali")
    must(["rspamadm", "configtest"], "rspamd ayarlari hatali", timeout=60)


def install_job(job, host, prepare=None):
    """prepare(s): servisler açılmadan önce hesap ekler (mailcow'dan taşıma), böylece gelen postalar geri dönmez."""
    s = load()
    busy = {} if s["active"] else busy_ports()
    if busy:
        raise HelperError("bu portlar baska bir program tarafindan kullaniliyor: "
                          + ", ".join(f"{p} ({n})" for p, n in sorted(busy.items())))
    check_vhosts(host)
    for f in (PF / "main.cf", PF / "master.cf", DC / "dovecot.conf"):
        _keep_original(f)
    job.log("Paketler kuruluyor: " + ", ".join(PACKAGES))
    # kurulum sırasında yarım ayarla açılıp dışarıya hizmet vermesin
    policy = Path("/usr/sbin/policy-rc.d")
    blocker = not policy.exists()
    if blocker:
        atomic(policy, "#!/bin/sh\nexit 101\n", 0o755)
    try:
        run(["debconf-set-selections"], input="postfix postfix/main_mailer_type select No configuration\n"
            f"postfix postfix/mailname string {host}\n")
        rc, out = apt_update()
        if rc:
            raise HelperError("paket listesi alinamadi: " + out[-600:])
        must(["apt-get", "-o", "DPkg::Lock::Timeout=600", "install", "-y", "-q", "--no-install-recommends",
              "-o", "Dpkg::Options::=--force-confold", *PACKAGES], "paketler kurulamadi", 1800, env=APT_ENV)
    finally:
        if blocker:
            policy.unlink(missing_ok=True)
    rc, ver = run(["dovecot", "--version"])
    if rc or not ver.startswith("2.3."):
        raise HelperError(f"Dovecot 2.3 gerekiyor, bu dagitimda {ver.split()[0] if ver else '?'} var; mailcow secenegini kullan")
    for f in (PF / "main.cf", PF / "master.cf", DC / "dovecot.conf"):
        _keep_original(f)
    _users()
    if not Path("/etc/aliases").exists():
        atomic("/etc/aliases", "postmaster: root\n")
    job.log("Web adresi ve sertifika hazirlaniyor...")
    with MAIL_LOCK:
        park_vhosts(job, load(), host)
    render_vhost(host)
    _issue_cert(job, host)
    job.log("Ayarlar yaziliyor...")
    with MAIL_LOCK:
        s = load()
        s.update(host=host, active=True, rev=template_rev(), installed=s.get("installed") or int(time.time()))
        if prepare:
            prepare(s)
        render_services(s)
        render_maps(s)
        for d in s["domains"]:
            dkim_key(d)
        run(["newaliases"])
        validate()
        store(s)
    render_vhost(host)
    write_jail()
    job.log("Servisler baslatiliyor...")
    restart_all()
    run(["systemctl", "restart", "fail2ban"], timeout=60)
    with MAIL_LOCK:
        s = load()
        _firewall(s, True)
        guard_ports()
        store(s)
    for _ in range(20):
        bad = [n for n, st in service_states().items() if st != "active"]
        missing = [p for p in PORTS if p not in busy_ports()]
        if not bad and not missing:
            break
        time.sleep(1)
    else:
        raise HelperError(f"servisler ayaga kalkmadi: {', '.join(bad) or '-'}; kapali portlar: {missing or '-'}")
    job.log(f"E-posta sistemi hazir. Webmail: https://{host}/")
    return {"host": host}


def own_addresses():
    """Sunucunun arabirimlerindeki adresler; dışarıdan gelen hiçbir bağlantı bu adresleri taşıyamaz."""
    rc, out = run(["ip", "-j", "addr"], timeout=10)
    try:
        found = {a["local"] for i in json.loads(out) for a in i.get("addr_info", []) if a.get("local") and a.get("scope") == "global"}
    except (ValueError, TypeError, KeyError):
        return []
    return sorted(str(ipaddress.ip_address(x)) for x in found)


def jail_text(text=None):
    return (text or F2B).replace("__SELF__", " ".join(own_addresses())).replace("s \n", "s\n")


def with_self(text, own):
    """Panel ve tarama engellerinin bölümlerindeki ignoreip satırını yazar; dosyanın geri kalanına (güvenilen adresler,
    kullanıcının süreleri) dokunmaz."""
    line, out, inside = "ignoreip = %(default/ignoreip)s " + " ".join(own), [], False
    for x in text.splitlines():
        if x.startswith("["):
            inside = x.strip() in ("[hostpanel]", "[hostpanel-scan]")
            out += [x, line] if inside else [x]
        elif not (inside and re.match(r"ignoreip\s*=", x)):
            out.append(x)
    return "\n".join(out) + "\n"


def panel_jail():
    """Kurulu sistemlerde panel engellerine sunucunun kendi adreslerini ekler; adres değişince yeniler."""
    f, own = ETC / "fail2ban/jail.d/hostpanel.local", own_addresses()
    if not LIVE or not own or not f.exists():
        return "atlandi"
    old = f.read_text()
    new = with_self(old, own)
    if new == old:
        return "guncel"
    atomic(f, new)
    rc, out = run(["fail2ban-client", "-t"], timeout=60)
    if rc:
        atomic(f, old)
        raise HelperError("fail2ban ayari gecersiz, eskisi geri yazildi: " + out[-200:])
    run(["fail2ban-client", "reload"], timeout=60)
    return "yenilendi"


def write_jail():
    atomic(ETC / "fail2ban/filter.d/hostpanel-mail.conf", F2B_FILTER)
    atomic(ETC / "fail2ban/filter.d/hostpanel-webmail.conf", F2B_WEB_FILTER)
    atomic(ETC / "fail2ban/jail.d/hostpanel-mail.local", jail_text())


def mail_jail():
    """Sunucunun adresi değiştiyse posta engellerindeki muafiyeti yeniler."""
    f = ETC / "fail2ban/jail.d/hostpanel-mail.local"
    if not LIVE or not own_addresses() or not f.exists() or f.read_text() == jail_text():
        return False
    write_jail()
    run(["fail2ban-client", "reload"], timeout=60)
    return True


def template_rev():
    """Ayar şablonlarının özeti; panel güncellemesiyle değişirse kurulu sistem yeniden yazılır."""
    import hashlib
    parts = (MAIN_CF, SUBMISSION, MASTER_CF, DOVECOT_CF, SPAM_SIEVE, SUB_HEADERS, IN_HEADERS, json.dumps(RSPAMD_FILES, sort_keys=True),
             F2B, F2B_FILTER, F2B_WEB_FILTER, WEB_VHOST, RSPAMD_UNIT, "2.17")
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def refresh():
    """Güncellemeden sonra (helper açılışında): şablonlar değiştiyse ayarları yeniler."""
    with MAIL_LOCK:
        s = load()
        if not LIVE or not s["active"]:
            return "guncel"
        guard_ports()
        if s.get("rev") == template_rev():
            mail_jail()
            return "guncel"
        render_services(s)
        render_maps(s)
        validate()
        write_jail()
        render_vhost(s["host"])
        restart_all()
        run(["systemctl", "restart", "fail2ban"], timeout=60)
        s["rev"] = template_rev()
        store(s)
    return "yenilendi"


def service_states():
    rc, out = run(["systemctl", "is-active", *SERVICES])
    return dict(zip(SERVICES, (out.splitlines() + ["?"] * len(SERVICES))))


def disable_job(job):
    from hp_core import CONFIG_LOCK
    with MAIL_LOCK:
        s = load()
        for u in ("postfix", "dovecot", "rspamd", "hostpanel-webmail", "hostpanel-mailimport", "hostpanel-mailpolicy"):
            run(["systemctl", "disable", "--now", u], timeout=120)
        _firewall(s, False)
        guard_ports(False)
        with CONFIG_LOCK:
            (NGX_ENABLED / VHOST).unlink(missing_ok=True)
            (NGX_AVAIL / VHOST).unlink(missing_ok=True)
            unpark_vhosts(s)
            run(["systemctl", "reload", "nginx"])
        for f in ("fail2ban/jail.d/hostpanel-mail.local", "fail2ban/filter.d/hostpanel-mail.conf",
                  "fail2ban/filter.d/hostpanel-webmail.conf",
                  "letsencrypt/renewal-hooks/deploy/hostpanel-mail.sh"):
            (ETC / f).unlink(missing_ok=True)
        run(["systemctl", "restart", "fail2ban"], timeout=60)
        s["active"] = False
        store(s)
    job.log("E-posta sistemi durduruldu. Kutular ve iletiler (/var/vmail) silinmedi; yeniden acarsan geri gelir.")
    return {"active": False}


# ---------------- alan adları ----------------

def _quota_all():
    """{adres: (kullanılan bayt, ileti sayısı)}"""
    if not LIVE:
        return {}
    rc, out = run(["doveadm", "-f", "tab", "quota", "get", "-A"], timeout=120)
    res = {}
    for line in out.splitlines()[1:]:
        p = line.split("\t")
        if len(p) >= 4 and "@" in p[0] and p[3].isdigit():
            used, n = res.get(p[0], (0, 0))
            res[p[0]] = (int(p[3]) * 1024, n) if p[2] == "STORAGE" else (used, int(p[3]))
    return res


def domains(p=None):
    s = load()
    qa = _quota_all()
    out = []
    for d, x in sorted(s["domains"].items()):
        bx = boxes_of(s, d)
        out.append({"domain": d, "active": x.get("active", True), "mailboxes": len(bx),
                    "pending": bool(x.get("pending")),
                    "max_mailboxes": x["mailboxes"],
                    "aliases": sum(1 for a in s["aliases"] if a["address"].endswith("@" + d)),
                    "quota_used": sum(qa.get(a, (0, 0))[0] for a in bx), "quota": x["quota_mb"] * MB,
                    "def_quota": x["def_quota_mb"] * MB, "max_quota_mbox": x["max_quota_mb"] * MB,
                    "daily_limit": x.get("daily_limit") or 0, "description": x.get("description", "")})
    return out


def dkim_key(d, new=False):
    """2048 bit DKIM anahtarı (yoksa) üretir; DNS'e yazılacak TXT değerini döndürür."""
    check_domain(d)
    DKIM_DIR.mkdir(parents=True, exist_ok=True)
    f = DKIM_DIR / f"{d}.{SELECTOR}.key"
    if new or not f.exists():
        key = must(["openssl", "genrsa", "2048"], "DKIM anahtari uretilemedi")
        key = key[key.index("-----BEGIN"):key.rindex("-----") + 5]
        atomic(f, key + "\n", 0o640)
        _own(f, "_rspamd", 0o640)
    out = must(["openssl", "rsa", "-in", str(f), "-pubout"], "DKIM anahtari okunamadi")
    # openssl kendi bilgi satırlarını da ("writing RSA key") yazar: yalnızca anahtar bloğu alınır
    m = re.search(r"-----BEGIN PUBLIC KEY-----(.+?)-----END PUBLIC KEY-----", out, re.S)
    if not m:
        raise HelperError("DKIM anahtari okunamadi")
    b64 = "".join(m[1].split())
    return f"v=DKIM1; k=rsa; p={b64}"


def mx_here(s, d):
    """Alan adının MX kaydı bu sunucuyu gösteriyor mu?"""
    from hp_sites import points_here, resolve4
    rc, out = run(["dig", "+short", "+time=3", "+tries=1", "MX", d], timeout=10)
    for line in out.splitlines() if rc == 0 else []:
        p = line.split()
        if len(p) != 2 or not p[0].isdigit():
            continue
        mx = p[1].rstrip(".").lower()
        if mx == s["host"] or (DOMAIN_RE.fullmatch(mx) and points_here(resolve4(mx))):
            return True
    return False


def verify_pending():
    """Bekleyen alan adlarının MX kaydını yeniden bakar; doğrulananları posta akışına alır."""
    s = load()
    ready = [d for d, x in s["domains"].items() if x.get("pending") and mx_here(s, d)]
    if ready:
        with change() as s:
            for d in ready:
                if d in s["domains"]:
                    s["domains"][d].pop("pending", None)
    return ready


def _domain_values(p, cur=None):
    cur = cur or {}
    x = dict(cur)
    x["mailboxes"] = check_int(p.get("mailboxes", cur.get("mailboxes", 10)), 1, 1000, "posta kutusu sayisi")
    x["quota_mb"] = check_int(p.get("quota_mb", cur.get("quota_mb", 10240)), 100, 1024 * 1024, "toplam kota")
    if p.get("max_quota_mb"):
        x["max_quota_mb"] = check_int(p["max_quota_mb"], 10, x["quota_mb"], "posta kutusu basina kota")
    elif "quota_mb" in p or not cur:
        x["max_quota_mb"] = x["quota_mb"]
    x["def_quota_mb"] = min(check_int(p.get("def_quota_mb") or cur.get("def_quota_mb") or 2048, 10, 1024 * 1024,
                                      "varsayilan kota"), x["max_quota_mb"])
    return x


def domain_add(p):
    d = check_domain(p.get("domain"))
    x = _domain_values(p)
    x.update(active=True, description=str(p.get("description", ""))[:100], created=int(time.time()))
    # Sunucu yöneticisi dışında eklenen alan adı, sahipliği MX kaydıyla belli olana kadar bekler
    if p.get("verify") and not mx_here(load(), d):
        x["pending"] = True
    with change() as s:
        if d in s["domains"]:
            raise HelperError("bu alan adi zaten ekli")
        if d == s["host"]:
            raise HelperError("e-posta sunucusunun kendi adi alan adi olarak eklenemez")
        s["domains"][d] = x
        dkim_key(d)
    return {"domain": d}


def domain_edit(p):
    d = check_domain(p.get("domain"))
    with change() as s:
        cur = get_domain(s, d)
        x = _domain_values(p, cur)
        bx = boxes_of(s, d)
        if x["mailboxes"] < len(bx):
            raise HelperError(f"alan adinda {len(bx)} kutu var; sinir bunun altina inemez")
        big = [a for a, b in bx.items() if (b["quota_mb"] or x["max_quota_mb"] + 1) > x["max_quota_mb"] < x["quota_mb"]]
        if big:
            raise HelperError(f"su kutularin kotasi yeni sinirdan buyuk: {', '.join(big[:5])}")
        if sum(b["quota_mb"] or 0 for b in bx.values()) > x["quota_mb"]:
            raise HelperError("kutulara verilen kotalarin toplami yeni alan adi kotasini asiyor")
        if "active" in p:
            x["active"] = bool(p.get("active"))
        if p.get("approve") is True:
            x.pop("pending", None)
        if "daily_limit" in p:
            x["daily_limit"] = check_int(p["daily_limit"] or 0, 0, 1000000, "gunluk gonderim siniri")
        s["domains"][d] = x
    return {"domain": d}


def _safe_rmtree(path):
    path = Path(path)
    for i in range(5):   # kapanmakta olan bir IMAP oturumu ya da o anda gelen ileti silinen klasöre yeniden yazabilir
        if not path.is_dir() or path.is_symlink() or VMAIL not in path.parents:
            return
        try:
            return shutil.rmtree(path)
        except OSError:
            if i == 4:
                raise
            time.sleep(0.5)


def domain_delete(p):
    d = check_domain(p.get("domain"))
    with change() as s:
        get_domain(s, d)
        if boxes_of(s, d):
            raise HelperError("alan adinda posta kutusu var; once kutulari sil")
        del s["domains"][d]
        s["aliases"] = [a for a in s["aliases"] if not a["address"].endswith("@" + d)]
    _safe_rmtree(VMAIL / d)
    (DKIM_DIR / f"{d}.{SELECTOR}.key").unlink(missing_ok=True)
    return {"deleted": d}


# ---------------- posta kutuları ----------------

def _last_login(a):
    loc, _, d = a.partition("@")
    try:
        txt = (VMAIL / d / loc / ".last_login").read_text(errors="replace")[:500]
    except OSError:
        return 0
    m = re.findall(r"^(\d{9,12})$", txt, re.M)
    return int(m[-1]) if m else 0


def mailboxes(p):
    d = check_domain(p.get("domain"))
    s = load()
    get_domain(s, d)
    qa = _quota_all()
    us = {r["box"]: r for r in usage(s, d)["boxes"]}
    import hp_mailguard
    held = hp_mailguard.holds(s)
    return [{"username": a, "name": b.get("name", ""), "active": b.get("active", True),
             "quota": (b.get("quota_mb") or 0) * MB, "quota_used": qa.get(a, (0, 0))[0],
             "messages": qa.get(a, (0, 0))[1], "last_login": _last_login(a),
             "daily_limit": b.get("daily_limit") or 0, "sent_today": us.get(a, {}).get("today", 0),
             "limit": us.get(a, {}).get("limit", 0), "held": a in held, "twofa": bool(b.get("totp")), "recovery": bool(b.get("recovery"))}
            for a, b in sorted(boxes_of(s, d).items())]


def _box_quota(s, d, mb, skip=None):
    x = s["domains"][d]
    mb = check_int(mb, 0, 1024 * 1024, "kota")
    if x["max_quota_mb"] < x["quota_mb"] and not 0 < mb <= x["max_quota_mb"]:
        raise HelperError(f"posta kutusu basina en fazla {x['max_quota_mb']} MB verilebilir")
    total = sum(b["quota_mb"] or 0 for a, b in boxes_of(s, d).items() if a != skip) + mb
    if total > x["quota_mb"]:
        raise HelperError(f"alan adi kotasi yetmiyor: {x['quota_mb']} MB, bu kutuyla birlikte {total} MB olur")
    return mb


def mailbox_add(p):
    d = check_domain(p.get("domain"))
    local = str(p.get("local_part", "")).lower()
    if not LOCAL_RE.fullmatch(local) or ".." in local:
        raise HelperError("gecersiz kullanici adi (harf, rakam . _ + -)")
    h = hash_pw(check_pw(p.get("password")))
    a = f"{local}@{d}"
    with change() as s:
        x = get_domain(s, d)
        if a in s["boxes"]:
            raise HelperError("bu posta kutusu zaten var")
        if any(al["address"] == a for al in s["aliases"]):
            raise HelperError("bu adres bir yonlendirme olarak kullaniliyor")
        if len(boxes_of(s, d)) >= x["mailboxes"]:
            raise HelperError(f"en fazla {x['mailboxes']} posta kutusu acilabilir")
        s["boxes"][a] = {"name": _name(p.get("name", "")), "hash": h,
                         "quota_mb": _box_quota(s, d, p.get("quota_mb", x["def_quota_mb"])),
                         "active": True, "created": int(time.time())}
    return {"username": a}


def _name(v):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(v or "")).strip()[:100]


def bound(p):
    """Müşteri hesapları için: posta kutusu verilen alan adına ait olmalı."""
    u = check_email(p.get("username"))
    if p.get("domain") is not None and not u.endswith("@" + check_domain(p.get("domain"))):
        raise HelperError("bu posta kutusu bu alan adina ait degil")
    return u


def mailbox_edit(p):
    u = bound(p)
    h = hash_pw(check_pw(p["password"])) if p.get("password") else None
    with change() as s:
        b = s["boxes"].get(u)
        if not b:
            raise HelperError("posta kutusu bulunamadi")
        if p.get("quota_mb") not in (None, ""):
            b["quota_mb"] = _box_quota(s, u.partition("@")[2], p["quota_mb"], skip=u)
        if "active" in p:
            b["active"] = bool(p.get("active"))
        if p.get("name") is not None:
            b["name"] = _name(p["name"])
        if p.get("daily_limit") not in (None, ""):
            b["daily_limit"] = check_int(p["daily_limit"], 0, 1000000, "gunluk gonderim siniri")
        if p.get("reset_2fa") is True:
            for k in ("totp", "totp_last", "codes", "web", "apps"):
                b.pop(k, None)
        if h:
            b["hash"] = h
            if b.get("totp"):  # webmail oturumları ve uygulama şifreleri de geçersiz kalır
                b.update(web=secrets.token_urlsafe(32), apps=[])
    if h or p.get("reset_2fa") is True or not b.get("active", True):
        kick(u)  # açık oturumlar eski şifreyle sürmesin
    return {"username": u}


def kick(u):
    """Açık IMAP/POP3 bağlantılarını kapatır. Dovecot yeni dosyayı bir saniyeye kadar geç okuyabilir; o arada eski bilgiyle
    bağlanan olursa ikinci tur kapatır."""
    if LIVE:
        run(["doveadm", "kick", u], timeout=20)
        t = threading.Timer(2, run, (["doveadm", "kick", u],), {"timeout": 20})
        t.daemon = True
        t.start()


def mailbox_delete(p):
    u = bound(p)
    with change() as s:
        if u not in s["boxes"]:
            raise HelperError("posta kutusu bulunamadi")
        del s["boxes"][u]
        for al in s["aliases"]:
            al["goto"] = [g for g in al["goto"] if g != u]
        s["aliases"] = [al for al in s["aliases"] if al["goto"]]
    if LIVE:
        run(["doveadm", "kick", u], timeout=20)
    local, _, d = u.partition("@")
    _safe_rmtree(VMAIL / d / local)
    import hp_transfer
    try:   # kişiler, takvim, notlar, ayarlar ve bekleyen iletiler de silinir (kutuyla birlikte kişisel veri kalmaz)
        hp_transfer._webmail_io({"op": "purge", "user": u})
    except (HelperError, OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"webmail verisi silinemedi ({u}): {e}", flush=True)   # kutu yeniden açılırsa webmail kendisi temizler
    return {"deleted": u}


# ---------------- yönlendirmeler ----------------

def aliases(p):
    d = check_domain(p.get("domain"))
    return [{"id": a["id"], "address": a["address"], "goto": ",".join(a["goto"]), "active": a.get("active", True)}
            for a in load()["aliases"] if a["address"].endswith("@" + d)]


def alias_add(p):
    d = check_domain(p.get("domain"))
    addr = str(p.get("address", "")).lower().strip()
    if addr.startswith("@"):
        if addr != "@" + d:
            raise HelperError("catch-all adresi bu alan adina ait olmali")
    elif not check_email(addr).endswith("@" + d):
        raise HelperError("adres bu alan adina ait olmali")
    gotos = list(dict.fromkeys(check_email(g) for g in re.split(r"[,\s]+", str(p.get("goto", ""))) if g.strip()))
    if not gotos or len(gotos) > 50:
        raise HelperError("en az bir, en fazla 50 hedef adres gir")
    if gotos == [addr]:
        raise HelperError("adres kendisine yonlendirilemez")
    with change() as s:
        get_domain(s, d)
        if any(a["address"] == addr for a in s["aliases"]):
            raise HelperError("bu adres icin zaten bir yonlendirme var")
        if len([a for a in s["aliases"] if a["address"].endswith("@" + d)]) >= 400:
            raise HelperError("en fazla 400 yonlendirme")
        s["aliases"].append({"id": s["next_alias"], "address": addr, "goto": gotos, "active": True})
        s["next_alias"] += 1
    return {"address": addr}


def alias_delete(p):
    aid = str(p.get("id"))
    if not aid.isdigit():
        raise HelperError("gecersiz id")
    d = check_domain(p["domain"]) if p.get("domain") is not None else None
    with change() as s:
        hit = [a for a in s["aliases"] if str(a["id"]) == aid and (d is None or a["address"].endswith("@" + d))]
        if not hit:
            raise HelperError("yonlendirme bulunamadi")
        s["aliases"].remove(hit[0])
    return {"deleted": aid}


# ---------------- DNS ----------------

def dns(p):
    import hp_addr
    d = check_domain(p.get("domain"))
    s = load()
    get_domain(s, d)
    host, ips = s["host"], hp_addr.mail_ips()
    helo = {hp_addr.state()["ips"].get(m["ip"], {}).get("pub"): m["helo"] for m in hp_addr.cfg()["mail"] if m.get("helo")}
    recs = [
        *({"type": "A", "name": host, "value": ip} for ip in ips or ["sunucunun IP adresi"]),
        {"type": "MX", "name": d, "value": f"10 {host}"},
        {"type": "TXT", "name": d, "value": f"v=spf1 mx a:{host} -all"},
        {"type": "TXT", "name": f"{SELECTOR}._domainkey.{d}", "value": dkim_key(d)},
        {"type": "TXT", "name": f"_dmarc.{d}", "value": "v=DMARC1; p=quarantine"},
        {"type": "SRV", "name": f"_imaps._tcp.{d}", "value": f"0 1 993 {host}"},
        {"type": "SRV", "name": f"_submissions._tcp.{d}", "value": f"0 1 465 {host}"},
    ]
    for ip in ips:
        recs.append({"type": "PTR", "name": ip, "value": helo.get(ip, host), "note": "Sunucu sağlayıcının panelinden ayarlanır"})
    ns = upstream_dns()
    for r in recs:
        ask = ["-x", r["name"]] if r["type"] == "PTR" else [r["type"], r["name"]]
        cmd = ["dig", "+short", "+time=3", "+tries=1"]
        rc, out = run(cmd + ns + ask, timeout=10)
        if rc and ns:
            rc, out = run(cmd + ask, timeout=10)
        cur = re.sub(r'"\s*"', "", out).replace('"', "") if rc == 0 else ""
        rows = [x.strip().rstrip(".") for x in cur.splitlines() if x.strip()]
        r["current"] = " | ".join(rows)
        norm = lambda v: re.sub(r"\s+", " ", v).strip().lower().rstrip(".")  # noqa: E731
        r["ok"] = any(norm(x) == norm(r["value"]) for x in rows) or same_effect(r["type"], r["name"], rows, host)
        if r["type"] == "TXT" and r["name"] == d:      # farklı yazılmış ama bütün çıkış adreslerine izin veren SPF de doğrudur
            spf = [x for x in rows if x.lower().startswith("v=spf1")]
            r["current"] = " | ".join(spf)
            got = hp_addr.spf_of(d, ips) if spf and not r["ok"] else None
            r["ok"] = r["ok"] or bool(got and ips and set(ips) <= set(got["ok"]))
    return {"records": recs, "dkim": True, "hostname": host}


def same_effect(typ, name, rows, host):
    """Farklı yazılmış ama aynı işi gören kayıt: MX önceliği 10 olmak zorunda değil, DMARC daha sıkı da olabilir."""
    if typ == "MX":
        mx = [x.lower().split() for x in rows]
        mx = [(int(x[0]), x[1].rstrip(".")) for x in mx if len(x) == 2 and x[0].isdigit()]
        return bool(mx) and {h for n, h in mx if n == min(mx)[0]} == {host.lower()}
    if typ == "TXT" and name.startswith("_dmarc."):
        rec = [x for x in rows if x.lower().startswith("v=dmarc1")]
        return len(rec) == 1 and bool(re.search(r";\s*p\s*=\s*(quarantine|reject)\b", rec[0], re.I))
    return False


def upstream_dns():
    """Dış DNS sunucusu: yereldeki çözücü sunucunun kendi adını /etc/hosts'tan (127.0.1.1) yanıtlar."""
    try:
        ns = re.findall(r"^nameserver\s+(\S+)", Path("/run/systemd/resolve/resolv.conf").read_text(), re.M)
        return [f"@{x}" for x in ns if not ipaddress.ip_address(x.partition("%")[0]).is_loopback][:1]
    except (OSError, ValueError):
        return []


def dkim_generate(p):
    d = check_domain(p.get("domain"))
    get_domain(load(), d)
    dkim_key(d, new=True)
    if LIVE:
        run(["systemctl", "reload-or-restart", "rspamd"], timeout=60)
    return {"domain": d}


# ---------------- gönderim sınırı ve kullanım ----------------

def _counts():
    """{kutu: {today, hour, msgs, blocked, week:[7 gün]}} ve alan adı toplamları (salt okunur)."""
    out = {}
    if not POLICY_DB.exists():
        return out
    today = time.strftime("%Y-%m-%d")
    days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400)) for i in range(6, -1, -1)]
    c = sqlite3.connect(POLICY_DB, timeout=10)
    try:
        c.execute("PRAGMA query_only=1")
        rows = c.execute("SELECT day, hour, box, msgs, rcpts, blocked FROM sent WHERE day >= ?", (days[0],)).fetchall()
    except sqlite3.Error:
        return out
    finally:
        c.close()
    now_h = time.localtime().tm_hour
    for day, hour, box, msgs, rcpts, blocked in rows:
        r = out.setdefault(box, {"today": 0, "hour": 0, "msgs": 0, "blocked": 0, "week": [0] * 7})
        if day in days:
            r["week"][days.index(day)] += rcpts
        if day == today:
            r["today"] += rcpts
            r["msgs"] += msgs
            r["blocked"] += blocked
            if hour == now_h:
                r["hour"] += rcpts
    return out


def usage(s=None, only=None):
    s = s or load()
    lim, cnt = s["limits"], _counts()
    empty = {"today": 0, "hour": 0, "msgs": 0, "blocked": 0, "week": [0] * 7}

    def row(key, name, c, limit):
        pct = int(100 * c["today"] / limit) if limit else 0
        return {key: name, **c, "limit": limit, "pct": pct,
                "level": 2 if limit and c["today"] >= limit else (1 if limit and pct >= lim["warn_pct"] else 0)}
    boxes = [row("box", a, cnt.get(a, empty), b.get("daily_limit") or lim["box_daily"])
             for a, b in s["boxes"].items() if only is None or a.endswith("@" + only)]
    doms = []
    for d, x in s["domains"].items():
        if only is not None and d != only:
            continue
        tot = {"today": 0, "hour": 0, "msgs": 0, "blocked": 0, "week": [0] * 7}
        for a, c in cnt.items():
            if a.endswith("@" + d):
                for k in ("today", "hour", "msgs", "blocked"):
                    tot[k] += c[k]
                tot["week"] = [x1 + x2 for x1, x2 in zip(tot["week"], c["week"])]
        doms.append(row("domain", d, tot, x.get("daily_limit") or lim["domain_daily"]))
    key = lambda r: (-r["pct"], -r["today"], r.get("box") or r.get("domain"))  # noqa: E731
    import hp_mailguard
    held = hp_mailguard.holds(s)
    for r in boxes:
        r["hold"], r["trusted"] = held.get(r["box"]), bool(s["boxes"][r["box"]].get("trusted"))
    return {"boxes": sorted(boxes, key=lambda r: (not r["hold"], *key(r))), "domains": sorted(doms, key=key), "limits": lim}


def limits_set(p):
    new = {"box_daily": check_int(p.get("box_daily"), 0, 1000000, "kutu gunluk siniri"),
           "box_hourly": check_int(p.get("box_hourly"), 0, 1000000, "kutu saatlik siniri"),
           "domain_daily": check_int(p.get("domain_daily"), 0, 10000000, "alan adi gunluk siniri"),
           "warn_pct": check_int(p.get("warn_pct", 80), 10, 99, "uyari esigi")}
    old = load()["limits"]
    new["burst_rcpt"] = check_int(p.get("burst_rcpt", old["burst_rcpt"]), 0, 100000, "ani gonderim siniri")
    new["burst_min"] = check_int(p.get("burst_min", old["burst_min"]), 1, 60, "ani gonderim suresi")
    new["burst_hold"] = check_int(p.get("burst_hold", old["burst_hold"]), -1, 10080, "kisitlama suresi")
    with change() as s:
        s["limits"] = new
    return new


def watch():
    """Sınıra yaklaşan / ulaşan kutular için günde bir kez e-posta bildirimi."""
    import hp_notify
    if not load()["active"]:
        return
    guard_ports()
    verify_pending()
    s = load()
    u = usage(s)
    day = time.strftime("%Y-%m-%d")
    for r in u["boxes"] + u["domains"]:
        name = r.get("box") or r.get("domain")
        if r["level"]:
            full = r["level"] == 2
            hp_notify.alert("mail", f"mail:{name}:{day}:{r['level']}",
                            f"{name} günlük gönderim sınırına " + ("ulaştı" if full else f"yaklaştı (%{r['pct']})"),
                            f"{name} bugün {r['today']} alıcıya gönderdi, sınır {r['limit']}.\n"
                            + ("Bugün yeni gönderimler reddediliyor.\n" if full else "")
                            + "\nBeklenmedik bir artışsa kutunun şifresi ele geçirilmiş olabilir: panelde E-posta > "
                              "Kayıtlar bölümünden iletilere bak ve şifreyi değiştir.", every=2 * 86400)


# ---------------- posta kayıtları ----------------

QID = r"(?P<qid>[0-9A-Za-z]{6,20})"
_L_CLIENT = re.compile(rf"^{QID}: client=(?P<client>[^,]+)(?:.*sasl_username=(?P<user>\S+))?")
_L_FROM = re.compile(rf"^{QID}: from=<(?P<from>[^>]*)>, size=(?P<size>\d+)")
_L_TO = re.compile(rf"^{QID}: to=<(?P<to>[^>]*)>,(?: orig_to=<(?P<orig>[^>]*)>,)? relay=(?P<relay>[^,]+),.*?"
                   r"dsn=(?P<dsn>[\d.]+), status=(?P<status>\w+) \((?P<detail>.*)\)$")
_L_REJ = re.compile(r"^(?:NOQUEUE|[0-9A-Za-z]{6,20}): (?:milter-)?reject: (?P<stage>\S+) from (?P<client>\S+?): "
                    r"(?P<detail>.*?)(?:; from=<(?P<from>[^>]*)>)?(?: to=<(?P<to>[^>]*)>)?(?: proto=.*)?$")


def parse_log(records):
    """[(zaman, program, ileti)] -> teslim / ret satırları (yeniden eskiye)."""
    q, out = {}, []
    for ts, ident, msg in records:
        if not ident.startswith("postfix"):
            continue
        m = _L_TO.match(msg)
        if m:
            info = q.get(m["qid"], {})
            out.append({"ts": ts, "qid": m["qid"], "from": info.get("from", ""), "to": m["to"],
                        "orig": m["orig"] or "", "user": info.get("user", ""), "client": info.get("client", ""),
                        "size": info.get("size", 0), "relay": m["relay"], "dsn": m["dsn"], "status": m["status"],
                        "detail": m["detail"][:400], "dir": ("int" if info.get("user") else "in") if "dovecot-lmtp" in m["relay"] else "out"})
            continue
        m = _L_FROM.match(msg)
        if m:
            q.setdefault(m["qid"], {}).update({"from": m["from"], "size": int(m["size"])})
            continue
        m = _L_CLIENT.match(msg)
        if m:
            q.setdefault(m["qid"], {}).update({"client": m["client"], "user": m["user"] or ""})
            continue
        m = _L_REJ.match(msg)
        if m:
            sub = "submission" in ident or "smtps" in ident or "webmail" in ident
            out.append({"ts": ts, "qid": "", "from": m["from"] or "", "to": m["to"] or "", "orig": "", "user": "",
                        "client": m["client"], "size": 0, "relay": "", "dsn": "", "status": "rejected",
                        "detail": m["detail"][:400], "dir": "out" if sub else "in"})
    out.reverse()
    return out


def log(p):
    hours = check_int(p.get("hours", 24), 1, 24 * 30, "saat")
    limit = check_int(p.get("limit", 200), 1, 1000, "satir")
    status = p.get("status") or ""
    if status not in ("", "sent", "deferred", "bounced", "rejected"):
        raise HelperError("gecersiz durum")
    needle, since = str(p.get("q") or "").strip().lower()[:200], check_int(p.get("since") or 0, 0, 1 << 40, "zaman")
    d = check_domain(p["domain"]) if p.get("domain") else None
    cmd = ["journalctl", "-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE,SYSLOG_IDENTIFIER",
           "--since", f"-{hours}h", "-n", "300000", "SYSLOG_FACILITY=2"]
    recs = []
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(60, proc.kill)
    timer.start()
    try:
        for line in proc.stdout:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            msg, ident = j.get("MESSAGE"), j.get("SYSLOG_IDENTIFIER") or ""
            if isinstance(msg, str) and ident.startswith("postfix"):
                recs.append((int(j["__REALTIME_TIMESTAMP"]) // 1000000, ident, msg))
    finally:
        timer.cancel()
        proc.stdout.close()
        proc.wait()
    rows = parse_log([r for r in recs if r[0] >= since])
    if d:
        rows = [r for r in rows if any(r[k].lower().endswith("@" + d) for k in ("from", "to", "orig", "user"))]
        for r in rows:  # sunucudaki başka bir müşterinin giriş adı ve bağlantı adresi gösterilmez
            if r["user"] and not r["user"].endswith("@" + d):
                r["user"] = r["client"] = ""
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("sent", "deferred", "bounced", "rejected")}
    if status:
        rows = [r for r in rows if r["status"] == status]
    if needle:
        rows = [r for r in rows if any(needle in str(r[k]).lower()
                                       for k in ("from", "to", "orig", "user", "client", "detail", "qid"))]
    import hp_mailwhy
    for r in rows[:limit]:
        r["why"] = hp_mailwhy.why(r["status"], r["detail"], r["dsn"])
    return {"rows": rows[:limit], "total": len(rows), "counts": counts, "hours": hours}


def queue(p):
    rc, out = run(["postqueue", "-j"], timeout=60)
    rows = []
    for line in out.splitlines():
        try:
            j = json.loads(line)
        except ValueError:
            continue
        rcp = j.get("recipients") or []
        rows.append({"id": j.get("queue_id"), "queue": j.get("queue_name"), "ts": int(j.get("arrival_time") or 0),
                     "size": int(j.get("message_size") or 0), "from": j.get("sender") or "",
                     "to": [r.get("address") for r in rcp][:20], "n": len(rcp),
                     "reason": next((r.get("delay_reason") for r in rcp if r.get("delay_reason")), "") or ""})
    import hp_mailwhy
    rows.sort(key=lambda r: r["ts"])
    for r in rows if p.get("all") else rows[:500]:
        r["why"] = hp_mailwhy.why("deferred", r["reason"]) if r["reason"] else None
    return {"rows": rows if p.get("all") else rows[:500], "total": len(rows)}


def queue_action(p):
    op, qid = p.get("op"), str(p.get("id") or "")
    if op == "flush":
        must(["postqueue", "-f"], "kuyruk yeniden denenemedi")
        return {"flushed": True}
    if not re.fullmatch(r"[0-9A-Za-z]{6,20}", qid) or qid == "ALL":
        raise HelperError("gecersiz kuyruk numarasi")
    if op == "retry":
        must(["postqueue", "-i", qid], "ileti yeniden denenemedi")
    elif op == "delete":
        must(["postsuper", "-d", qid], "ileti silinemedi")
    else:
        raise HelperError("gecersiz islem")
    return {"id": qid}


# ---------------- yedek ----------------

def _webmail_copy():
    """Kişi, takvim, not ve ayarların tutarlı kopyası; oturumlar ve planlı iletilerin şifreleri yedeğe girmez."""
    import sqlite3
    src, dst = Path("/var/lib/hostpanel-webmail/webmail.db"), STATE.parent / "webmail-yedek.db"
    dst.unlink(missing_ok=True)
    if not src.exists():
        return None
    a, b = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30), sqlite3.connect(dst)
    try:
        os.chmod(dst, 0o600)
        a.backup(b)
        have = {r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in have & {"sessions", "scheduled", "imports"}:
            b.execute(f"DELETE FROM {t}")
        b.commit()
        b.execute("VACUUM")
    finally:
        a.close()
        b.close()
    return dst


def backup(job, out_root, keep=3):
    """Kutular, durum ve DKIM anahtarları: <yedek>/_mail/mail-<zaman>.tar.gz"""
    if not load()["domains"] or not VMAIL.is_dir():
        return None
    out = out_root / "_mail"
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    rc, du = run(["du", "-sb", str(VMAIL)], timeout=600)
    size = int(du.split()[0]) if rc == 0 and du else 0
    st = os.statvfs(out)
    if st.f_bavail * st.f_frsize < size + 2 * 1024 ** 3:
        raise HelperError("e-posta yedegi icin yeterli disk alani yok")
    f = out / f"mail-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    part = f.with_suffix(".part")
    web = _webmail_copy()
    try:
        # 1: okunurken değişen dosya (posta gelmeye devam eder), kabul edilir
        rc, msg = run(["tar", "-czf", str(part), "-C", "/", "var/vmail", "var/lib/rspamd/dkim",
                       str(STATE).lstrip("/"), *([str(web).lstrip("/")] if web else [])], timeout=7200)
        if rc not in (0, 1):
            raise HelperError("e-posta yedegi alinamadi: " + msg[-300:])
        os.chmod(part, 0o600)
        os.replace(part, f)
    finally:
        part.unlink(missing_ok=True)
        if web:
            web.unlink(missing_ok=True)
    for old in sorted(out.glob("mail-*.tar.gz"), reverse=True)[keep:]:
        old.unlink()
    job.log(f"E-posta yedegi: {f.name} ({f.stat().st_size // MB} MB)")
    return f.name


# ---------------- webmail servisi için sınırlı işlemler (ayrı soket) ----------------

def webmail_info(p):
    """Kutunun gönderebileceği adresler ve günlük sınır durumu."""
    u = check_email(p.get("username"))
    s = load()
    b = s["boxes"].get(u)
    if not s["active"] or not b or not b.get("active", True):
        raise HelperError("posta kutusu bulunamadi")
    if s["domains"].get(u.partition("@")[2], {}).get("pending"):
        raise HelperError("alan adinin MX kaydi henuz bu sunucuyu gostermiyor; e-posta gonderimi DNS tamamlaninca acilir")
    frm = [u] + sorted(a["address"] for a in s["aliases"]
                       if u in a["goto"] and a.get("active", True) and not a["address"].startswith("@"))
    r = next(r for r in usage(s, u.partition("@")[2])["boxes"] if r["box"] == u)
    return {"name": b.get("name", ""), "from": frm, "sent_today": r["today"], "limit": r["limit"],
            "created": b.get("created", 0), "sec": _sec_view(b)}


def _sec_view(b):
    import hp_mailsec
    return hp_mailsec.view(b)


_PW_FAIL = {}


def webmail_password(p):
    """Kutu sahibi kendi şifresini değiştirir: mevcut şifre burada yeniden doğrulanır."""
    u = check_email(p.get("username"))
    n, first = _PW_FAIL.get(u, (0, time.time()))
    if time.time() - first > 900:
        n, first = 0, time.time()
    if n >= 5:
        raise HelperError("cok fazla hatali deneme, 15 dakika sonra tekrar dene")
    b = load()["boxes"].get(u)
    if not b or not verify_pw(p.get("current"), b["hash"]):
        _PW_FAIL[u] = (n + 1, first)
        raise HelperError("mevcut sifre yanlis")
    _PW_FAIL.pop(u, None)
    mailbox_edit({"username": u, "password": check_pw(p.get("password"))})
    return {"username": u}


WEBMAIL_ACTIONS = {"webmail_info": webmail_info, "webmail_password": webmail_password}


# ---------------- durum ----------------

def status(p=None):
    s = load()
    st = {"installed": True, "configured": s["active"], "hostname": s["host"], "webmail": f"https://{s['host']}/",
          "version": "", "min_pw": 10}
    states = service_states() if LIVE else {}
    st["services"] = [{"name": k, "state": v} for k, v in states.items()]
    bad = [k for k, v in states.items() if v != "active"]
    st["ok"] = not bad
    if bad:
        st["error"] = "calismayan servisler: " + ", ".join(bad)
    st["tls"] = Path(f"/etc/letsencrypt/live/{s['host']}/fullchain.pem").exists()
    return st


def ssl_job(job):
    host = load()["host"]
    render_vhost(host)
    if not _issue_cert(job, host):
        raise HelperError(f"sertifika alinamadi; {host} DNS kaydi bu sunucuyu gosteriyor mu?")
    with MAIL_LOCK:
        render_services(load())
        validate()
    render_vhost(host)
    restart_all()
    return {"ssl": True}

