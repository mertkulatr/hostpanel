"""t_transfer için panel test veritabanında bayi, müşteri ve aynı adlı yabancı müşteri açar."""
import sqlite3
import time

from argon2 import PasswordHasher

HASH = PasswordHasher().hash("MusteriSifre1")
COLS = "username,pw_hash,totp_secret,created,totp_last,role,parent_id,email,name,disk_mb,max_sites,max_mailboxes,suspended,totp_on,services"


def _add(c, user, role, parent, email, disk, pw=HASH):
    c.execute(f"INSERT INTO admins({COLS}) VALUES(?,?,?,?,0,?,?,?,?,?,3,9,0,0,'mail,web')",
              (user, pw, "JBSWY3DPEHPK3PXP", int(time.time()), role, parent, email, user.title(), disk))
    return c.execute("SELECT id FROM admins WHERE username=?", (user,)).fetchone()[0]


def setup(db, site, mail):
    with sqlite3.connect(db, timeout=10) as c:
        c.execute("DELETE FROM admins WHERE username LIKE 'aktar%'")
        r = _add(c, "aktarbayi", "reseller", None, "bayi@example.com", 20000)
        m = _add(c, "aktarmust", "customer", r, "must@example.com", 5000)
        for kind, name, n in (("site", site, 0), ("maildomain", mail, 5)):
            c.execute("INSERT OR REPLACE INTO owned(kind,name,account_id,quota_mb,count,created) VALUES(?,?,?,1000,?,1)", (kind, name, m, n))


def stranger(db):
    with sqlite3.connect(db, timeout=10) as c:
        _add(c, "aktarmust", "customer", None, "baskasi@example.com", 100, PasswordHasher().hash("Yabanci123456"))
