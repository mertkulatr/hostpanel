"""Komut satırından yönetici ekler (ilk kurulum ve kurtarma için).

    cd /opt/hostpanel/app && sudo -u hostpanel ../venv/bin/python create_admin.py <kullanici>
    ... create_admin.py <kullanici> --random     # rastgele şifre üret, QR kodu terminale bas
"""
import getpass
import secrets
import sys
import time

import pyotp

from core import init_db, ph, q

args = [a for a in sys.argv[1:] if not a.startswith("--")]
rand = "--random" in sys.argv
init_db()
name = args[0] if args else "admin"
if q("SELECT 1 FROM admins WHERE username = ?", (name,), one=True):
    sys.exit("Bu kullanıcı zaten var.")
if rand:
    pw = secrets.token_urlsafe(15)
else:
    pw = getpass.getpass("Şifre (en az 12 karakter): ")
    if len(pw) < 12 or pw != getpass.getpass("Tekrar: "):
        sys.exit("Şifre kısa veya eşleşmedi.")
secret = pyotp.random_base32()
q("INSERT INTO admins(username, pw_hash, totp_secret, created, totp_last) VALUES(?,?,?,?,0)",
  (name, ph.hash(pw), secret, int(time.time())))
uri = pyotp.TOTP(secret).provisioning_uri(name=name, issuer_name="Hostpanel")
print("Kullanıcı oluşturuldu:", name)
if rand:
    print("Şifre:", pw)
print("TOTP gizli anahtarı (authenticator uygulamasına elle gir):", secret)
print("otpauth URI:", uri)
if rand:
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(uri)
        print("\nAuthenticator uygulamasıyla tara:")
        qr.print_ascii(invert=True)
    except Exception:  # noqa: BLE001 - QR basılamazsa anahtar yukarıda zaten var
        pass
