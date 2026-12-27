"""Anahtarlarını kaybeden yöneticinin güvenlik anahtarlarını kaldırır (şifre ve 2FA değişmez).

    cd /opt/hostpanel/app && sudo -u hostpanel ../venv/bin/python reset_keys.py <kullanici>
"""
import sys

import seckeys
from core import init_db, q

if len(sys.argv) != 2:
    sys.exit("Kullanım: reset_keys.py <kullanici>")
init_db()
row = q("SELECT id FROM admins WHERE username = ?", (sys.argv[1],), one=True)
if not row:
    sys.exit("Böyle bir kullanıcı yok.")
n = len(seckeys.listing(row["id"]))
seckeys.forget(row["id"])
print(f"{n} anahtar kaldırıldı; giriş artık şifre + 2FA kodu ile yapılır.")
