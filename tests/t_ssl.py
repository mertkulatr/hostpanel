"""Ücretli SSL: CSR, her biçimde sertifika yükleme, hatalı girdiler, ücretsiz sertifikaya geçiş, taşıma, yetki. Sertifikaları
burada kurulan deneme kökü imzalar; sonuç gerçek nginx'e TLS ile bağlanılarak denetlenir. tests/run.sh ssl ile çalışır."""
import datetime
import http.client
import io
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

import pyotp

sys.path.append("/usr/lib/python3/dist-packages")
from cryptography import x509  # noqa: E402
from cryptography.hazmat.backends import default_backend  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, rsa  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

BASE, SOCK, CA = os.environ["HP_BASE"], os.environ["HP_SOCK"], Path(os.environ["HP_CERT_CA"])
A, B = "hpssl1.invalid", "hpssl2.invalid"
STORE = Path("/etc/hostpanel/tls-ozel")
BK = default_backend()
bad = 0


def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {str(extra)[:900]}"))
    bad += not cond


def helper(_action, **p):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(300)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": p}) + "\n").encode())
        r = json.loads(s.makefile("rb").readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Web:
    def __init__(self):
        self.c, self.csrf, self.o = {}, "", urllib.request.build_opener(NoRedirect)

    def __call__(self, path, data=None, files=None):
        h, raw = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.c.items())}, None
        if files is not None:
            bnd, out = uuid.uuid4().hex, b""
            for k, v in {"csrf": self.csrf, **(data or {})}.items():
                out += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
            for n, b in files:
                out += f'--{bnd}\r\nContent-Disposition: form-data; name="files"; filename="{n}"\r\n\r\n'.encode() + b + b"\r\n"
            raw, h["Content-Type"] = out + f"--{bnd}--\r\n".encode(), f"multipart/form-data; boundary={bnd}"
        elif data is not None:
            raw = urllib.parse.urlencode({"csrf": self.csrf, **data}).encode()
        try:
            r = self.o.open(urllib.request.Request(BASE + path, data=raw, headers=h), timeout=300)
        except urllib.error.HTTPError as e:
            r = e
        b = r.read().decode("utf-8", "replace")
        for sc in r.headers.get_all("set-cookie") or []:
            k, v = sc.split(";")[0].split("=", 1)
            self.c[k] = v
        return r.status, urllib.parse.unquote_plus(r.headers.get("location") or ""), b

    def login(self, user, pw, totp=None):
        self("/login", {"username": user, "password": pw, "next": "/", "otp": pyotp.TOTP(totp).now() if totp else ""})
        m = re.search(r'name="csrf" value="([^"]+)"', self("/account")[2])
        self.csrf = m[1] if m else ""


# ---- deneme sertifika kurumu
def newkey(bits=0):
    return rsa.generate_private_key(65537, bits, BK) if bits else ec.generate_private_key(ec.SECP256R1(), BK)


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Deneme SSL"), x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def sign(cn, pub, issuer, ikey, san=None, ca=False, start=-1, days=90):
    now = datetime.datetime.utcnow()
    b = (x509.CertificateBuilder().subject_name(name(cn)).issuer_name(issuer).public_key(pub).serial_number(x509.random_serial_number())
         .not_valid_before(now + datetime.timedelta(days=start)).not_valid_after(now + datetime.timedelta(days=days))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), True))
    if san:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in san]), False)
    return b.sign(ikey, hashes.SHA256(), BK)


def pem(o):
    if hasattr(o, "private_bytes"):
        return o.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption())
    return o.public_bytes(serialization.Encoding.PEM)


def der(o):
    return o.public_bytes(serialization.Encoding.DER)


rk, ik = newkey(2048), newkey(2048)
root = sign("Deneme Kok", rk.public_key(), name("Deneme Kok"), rk, ca=True)
inter = sign("Deneme Ara", ik.public_key(), root.subject, rk, ca=True)
CA.write_bytes(pem(root))
leaf = lambda key, san, **k: sign(san[0], key.public_key(), inter.subject, ik, san, **k)  # noqa: E731


def tls(host, sni=None):
    """Gerçek nginx'e bağlanır; zinciri deneme köküyle doğrular. (seri no, HTTP kodu)"""
    c = ssl.create_default_context(cafile=str(CA))
    with socket.create_connection(("127.0.0.1", 443), 10) as s, c.wrap_socket(s, server_hostname=host) as t:
        serial = x509.load_der_x509_certificate(t.getpeercert(True), BK).serial_number
        t.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
        return serial, int(t.recv(4096).split()[1])


def http_get(host, path="/"):
    c = http.client.HTTPConnection("127.0.0.1", 80, timeout=10)
    c.request("GET", path, headers={"Host": host})
    r = c.getresponse()
    return r.status, r.getheader("location"), r.read()


def live(host, crt, code=200):
    for _ in range(20):
        try:
            r = tls(host)
            if r == (crt.serial_number, code):
                return True
        except (OSError, ssl.SSLError) as e:
            r = e
        time.sleep(0.2)
    print("     ", r)
    return False


def until(fn, want):
    """nginx yenilenirken eski süreç kısa süre daha yanıtlayabilir."""
    for _ in range(20):
        if fn() == want:
            return True
        time.sleep(0.2)
    return False


def dirs(d=A):
    return sorted(p.name for p in (STORE / d).iterdir()) if (STORE / d).exists() else []


def up(w, files=(), d=A, **f):
    r = w(f"/sites/{d}/ssl/custom", f, list(files))
    if r[0] == 303:
        return "ok" if "ok=" in r[1] else r[1]
    m = re.search(r'class="alert (?:danger|err)[^"]*"[^>]*>(.*?)</div>', r[2], re.S)
    return re.sub(r"<[^>]+>|\s+", " ", m[1]).strip() if m else f"{r[0]} {r[2][:300]}"


adm = Web()
adm.login("tester", "TestSifre12345", "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")
for d in (A, B):
    try:
        helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
    except RuntimeError:
        pass
    helper("site_create", domain=d, php=helper("php_versions")[-1], with_db=False)
helper("alias_add", domain=A, name="alias.hpssl1.invalid", mode="serve")
helper("alias_add", domain=A, name="diger-hpssl.invalid", mode="redirect")

# ---- CSR ile normal akış
st, _, b = adm(f"/sites/{A}/ssl")
check("SSL sayfasi acilir", st == 200 and "CSR oluştur" in b and "Denetle ve kur" in b, b[:300])
adm(f"/sites/{A}/ssl/csr", {"scope": "www", "key": "rsa2048", "org": "Çiçek & Oğlu Ltd", "city": "İzmir", "state": "", "country": "tr"})
st, _, txt = adm(f"/sites/{A}/ssl/csr.txt")
csr = x509.load_pem_x509_csr(txt.encode(), BK)
san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
check("CSR adlari ve firma bilgisi dogru", csr.is_signature_valid and san == [A, f"www.{A}"] and "Çiçek & Oğlu Ltd" in str(csr.subject), csr.subject)
check("anahtar yalniz root okur", (STORE / A / "talep/key.pem").stat().st_mode & 0o777 == 0o600 and STORE.stat().st_mode & 0o777 == 0o700)
check("ozel anahtar panele hic gitmez", "PRIVATE" not in json.dumps(helper("ssl_info", domain=A)))
Path(f"/var/www/{A}/public_html/.well-known/pki-validation").mkdir(parents=True)
Path(f"/var/www/{A}/public_html/.well-known/pki-validation/dogrula.txt").write_text("kod123")
Path(f"/var/www/{A}/public_html/index.html").write_text("merhaba")
subprocess.run(["chown", "-R", helper("site_get", domain=A)["user"] + ":", f"/var/www/{A}/public_html/.well-known", f"/var/www/{A}/public_html/index.html"], check=True)
PKI = "/.well-known/pki-validation/dogrula.txt"
check("dogrulama dosyasi HTTP'den okunur", http_get(A, PKI)[::2] == (200, b"kod123"), http_get(A, PKI))

c1 = sign(A, csr.public_key(), inter.subject, ik, [A, f"www.{A}"])
r = up(adm, cert=pem(c1).decode())
check("ara sertifika eksikse anlasilir hata", "ara sertifikayı" in r and not helper("site_get", domain=A)["ssl"], r)
check("  basarisiz denemede dosya kalmaz", dirs() == ["talep"], dirs())
r = up(adm, cert=pem(c1).decode(), chain=(pem(root) + pem(inter)).decode())
check("CSR ile alinan sertifika kurulur", r == "ok", r)
check("  https calisir, zincir tam", live(A, c1) and live(f"www.{A}", c1))
check("  kok sertifika gonderilmez", (STORE / A / dirs()[0] / "fullchain.pem").read_text().count("BEGIN CERT") == 2)
check("  http https'e yonlenir", http_get(A)[:2] == (301, f"https://{A}/"), http_get(A))
check("  dogrulama dosyasi https acikken de HTTP'den okunur", http_get(A, PKI)[::2] == (200, b"kod123"), http_get(A, PKI))
check("  kapsanmayan alias HTTP'de kalir", http_get("alias.hpssl1.invalid")[0] == 200)
check("  bekleyen talep temizlenir", len(dirs()) == 1 and "talep" not in dirs(), dirs())
st, _, b = adm(f"/sites/{A}/ssl")
check("  sayfa vereni gosterir", "Deneme SSL (Deneme Ara)" in b and "Ücretsiz sertifikaya geç" in b)
check("  genel ve alan adlari sayfasi", "Ücretli sertifika" in adm(f"/sites/{A}")[2] and "SSL sertifikasını genişlet" not in adm(f"/sites/{A}/domains")[2])
check("  genisletme anlasilir hata", "ücretli" in adm(f"/sites/{A}/ssl/expand", {})[1])
c2 = sign(A, csr.public_key(), inter.subject, ik, [A, f"www.{A}"])
r = up(adm, [("yeni.crt", pem(c2)), ("ca.ca-bundle", pem(inter))])
check("ayni anahtarla yenileme, anahtar istemeden", r == "ok" and live(A, c2) and len(dirs()) == 1, r)

# ---- hatalı girdiler: çalışan sertifika hiç değişmez
k = newkey()
good = leaf(k, [A, f"www.{A}"])
kp, chain = pem(k).decode(), pem(inter).decode()
small = newkey(1024)
enc = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(b"Gizli1")).decode()
for ad, want, kw in (
    ("bos form", "sertifika bulunamadı", {}),
    ("anahtar yok", "özel anahtarı burada yok", dict(cert=pem(good).decode(), chain=chain)),
    ("baska anahtar", "ait değil", dict(cert=pem(good).decode(), chain=chain, key=pem(newkey()).decode())),
    ("baska alan adi", "için değil", dict(cert=pem(leaf(k, ["baska.com"])).decode(), chain=chain, key=kp)),
    ("alt alan adi jokeri ana adi kapsamaz", "için değil", dict(cert=pem(leaf(k, [f"*.{A}"])).decode(), chain=chain, key=kp)),
    ("suresi dolmus", "dolmuş", dict(cert=pem(leaf(k, [A], start=-90, days=-2)).decode(), chain=chain, key=kp)),
    ("henuz gecerli degil", "geçerli olacak", dict(cert=pem(leaf(k, [A], start=3)).decode(), chain=chain, key=kp)),
    ("kisa anahtar", "2048", dict(cert=pem(leaf(small, [A])).decode(), chain=chain, key=pem(small).decode())),
    ("bozuk metin", "bulunamadı", dict(cert="merhaba dunya")),
    ("yarim sertifika", "okunamadı", dict(cert=pem(good).decode()[:200] + "\n-----END CERTIFICATE-----", key=kp)),
    ("sifreli anahtar, sifresiz", "şifreli", dict(cert=pem(good).decode(), chain=chain, key=enc)),
    ("sifreli anahtar, yanlis sifre", "yanlış", dict(cert=pem(good).decode(), chain=chain, key=enc, password="yok")),
):
    r = up(adm, **kw)
    check(f"red: {ad}", want in r, r)
r = up(adm, [("bozuk.zip", b"PK\x03\x04bozuk"), ])
check("red: bozuk zip", "ZIP" in r, r)
r = up(adm, [("buyuk.crt", b"a" * 300000)])
check("red: buyuk dosya", "çok büyük" in r, r)
page = adm(f"/sites/{A}/ssl/custom", {"cert": "merhaba <b>x</b>", "key": "GIZLIANAHTAR"}, [])[2]
check("hatada metin korunur, anahtar geri yazilmaz", "merhaba &lt;b&gt;x&lt;/b&gt;" in page and "GIZLIANAHTAR" not in page)
check("hatalardan sonra eski sertifika calisir", live(A, c2) and len(dirs()) == 1, dirs())

# ---- biçimler
kf, cf, inf, out = (CA.parent / n for n in ("k.pem", "c.pem", "i.pem", "o.bin"))


def bundle(*cmd):
    subprocess.run(["openssl", *cmd, "-out", str(out)], check=True, capture_output=True)
    return out.read_bytes()


def fresh(san=(A, f"www.{A}")):
    kk = newkey(2048)
    cc = leaf(kk, list(san))
    kf.write_bytes(pem(kk)), cf.write_bytes(pem(cc)), inf.write_bytes(pem(inter))
    return kk, cc


kk, cc = fresh()
z = io.BytesIO()
with zipfile.ZipFile(z, "w") as f:
    f.writestr("oku.txt", "Merhaba")
    f.writestr("ssl/site.crt", pem(cc))
    f.writestr("ssl/ara.crt", pem(inter))
    f.writestr("ssl/site.key", pem(kk))
r = up(adm, [("sertifika.zip", z.getvalue())])
check("ZIP", r == "ok" and live(A, cc), r)
kk, cc = fresh()
r = up(adm, [("s.p7b", bundle("crl2pkcs7", "-nocrl", "-certfile", str(cf), "-certfile", str(inf))), ("s.key", pem(kk))])
check("P7B + KEY", r == "ok" and live(A, cc), r)
kk, cc = fresh()
r = up(adm, [("s.cer", der(cc)), ("a.cer", der(inter)), ("s.key", pem(kk).replace(b"\n", b"\r\n"))])
check("DER CER + Windows satir sonlari", r == "ok" and live(A, cc), r)
for ad, ex in (("yeni", []), ("eski RC2/3DES", ["-legacy"])):
    kk, cc = fresh()
    p12 = bundle("pkcs12", "-export", *ex, "-inkey", str(kf), "-in", str(cf), "-certfile", str(inf), "-passout", "pass:Pfx şifre")
    r = up(adm, [("s.pfx", p12)], password="yanlis")
    check(f"PFX {ad}: yanlis sifre", "şifresi yanlış" in r, r)
    r = up(adm, [("s.pfx", p12)], password="Pfx şifre")
    check(f"PFX {ad}", r == "ok" and live(A, cc), r)
r = up(adm, cert=pem(good).decode(), chain=chain, key=enc, password="Gizli1")
check("sifreli anahtar + ECDSA", r == "ok" and live(A, good), r)
self_k = newkey()
own = sign(A, self_k.public_key(), name(A), self_k, [A])
r = up(adm, cert=pem(own).decode(), key=pem(self_k).decode())
check("kendinden imzali, onaysiz reddedilir", "tamamlanamadı" in r, r)
r = up(adm, cert=pem(own).decode(), key=pem(self_k).decode(), untrusted="1")
check("kendinden imzali, onayla kurulur", r == "ok", r)
check("  www kapsanmiyorsa ana adrese gider", until(lambda: http_get(f"www.{A}")[:2], (301, f"https://{A}/")), http_get(f"www.{A}"))

# ---- wildcard + çoklu ad
kk, cc = fresh([f"*.{A}", A, "diger-hpssl.invalid"])
r = up(adm, [("c.crt", pem(cc) + pem(inter)), ("k.key", pem(kk))])
check("wildcard alias'i da kapsar", r == "ok" and live("alias.hpssl1.invalid", cc) and live("diger-hpssl.invalid", cc, 301), r)
helper("alias_add", domain=A, name="yeni.hpssl1.invalid", mode="serve")
check("sonradan eklenen alias wildcard ile hemen https", live("yeni.hpssl1.invalid", cc))

# ---- kapat / yeniden kullan / sil
adm(f"/sites/{A}/ssl/off", {})
s = helper("site_get", domain=A)
check("kapatinca sertifika saklanir", not s["ssl"] and helper("ssl_info", domain=A)["off"] and len(dirs()) == 1 and "saklanıyor" in adm(f"/sites/{A}/ssl")[2])
check("yeniden kullan", "ok=" in adm(f"/sites/{A}/ssl/on", {})[1] and live(A, cc))
check("ucretsiz sertifikaya gecis istegi alinir (DNS yok)", "DNS" in adm(f"/sites/{A}/ssl", {"replace": "1"})[1] and live(A, cc))
sys.path.insert(0, "/opt/hostpanel-src/helper")
import hp_cert, hp_core, hp_notify, hp_sites, hp_transfer  # noqa: E402,E401

# certbot başarılı olmuş gibi: ücretli sertifika kenara ayrılır
real_run, real_vhost = hp_sites.run, hp_sites.apply_vhost
hp_sites.run, hp_sites.apply_vhost = lambda c, **k: (0, "tamam") if c[0] == "certbot" else real_run(c, **k), lambda st: None
J = type("J", (), {"log": lambda self, x: None})()
hp_sites._ssl_job(J, A, False, [A])
s = hp_core.load(A)
check("ucretsize gecince ucretli saklanir", not s["ssl"].get("custom") and s["ssl_off"]["custom"] and len(dirs()) == 1, s.get("ssl"))
hp_sites.run, hp_sites.apply_vhost = real_run, real_vhost
check("ucretliye geri donulur", "ok=" in adm(f"/sites/{A}/ssl/on", {})[1] and live(A, cc))

# ---- hatırlatma: her eşik için bir e-posta
sent = []
hp_notify.send_to = lambda kind, to, subj, body, footer="": sent.append((to, subj)) or True
st_ = hp_core.load(A)
st_["quota_notify"] = ["musteri@example.com"]
hp_core.save(st_)
real_exp = hp_sites.ssl_expiry
for ends in (40, 29.5, 29.5, 13.5, 0.5, -1):
    hp_sites.ssl_expiry = lambda d, s, x=int(time.time()) + int(ends * 86400): x
    hp_cert.remind()
check("hatirlatma: 30, 14, 1 gun ve bitince, tekrarsiz", [x[1].split("süresi ")[1] for x in sent]
      == ["29 gün sonra doluyor", "13 gün sonra doluyor", "bugün doluyor", "doldu"], sent)
hp_sites.ssl_expiry = real_exp

# ---- taşıma
x = hp_transfer.a_xfer_site({"domain": A})
check("aktarimda ucretli oldugu soylenir", x["ssl"]["custom"] is True and "BEGIN" in x["ssl"]["key"])
imp = hp_transfer._import_cert(A, x["ssl"])
check("hedefte kalici ucretli sertifika olur", imp["custom"] and (STORE / A / imp["dir"] / "privkey.pem").exists())
try:
    hp_transfer._import_cert(B, x["ssl"])
    r = ""
except hp_core.HelperError as e:
    r = str(e)
check("baska siteye tasinamaz", "için değil" in r, r)

# ---- yetki
sys.path.insert(1, "/opt/hostpanel-src/tests")
import accounts_tool  # noqa: E402
accounts_tool.setup(os.environ["HP_TEST_DB"], A, "hpposta.invalid")
m = Web()
m.login("aktarmust", "MusteriSifre1", None)
check("musteri kendi SSL sayfasini acar", m(f"/sites/{A}/ssl")[0] == 200, m(f"/sites/{A}/ssl"))
kk, cc = fresh()
r = up(m, [("c.crt", pem(cc) + pem(inter)), ("k.key", pem(kk))])
check("musteri kendi sitesine kurar", r == "ok" and live(A, cc), r)
check("baskasinin sitesine erisemez", m(f"/sites/{B}/ssl")[0] == 404 and m(f"/sites/{B}/ssl/csr", {"scope": "www"})[0] == 404 and m(f"/sites/{B}/ssl/csr.txt")[0] == 404)
m.csrf = "yanlis"
check("CSRF'siz istek reddedilir", m(f"/sites/{A}/ssl/csr", {"scope": "www"})[0] in (400, 403))

# ---- silme
for d in (A, B):
    helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
check("site silinince sertifika ve anahtar da silinir", not (STORE / A).exists() and not (STORE / B).exists())
print("\nSONUC:", "HATA VAR" if bad else "HEPSI GECTI")
sys.exit(1 if bad else 0)
