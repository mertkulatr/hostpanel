"""Ücretli (başka firmadan alınmış) SSL sertifikaları: CSR üretimi, doğrulama, kurulum.

Dosyalar /etc/hostpanel/tls-ozel/<site>/ altındadır (yalnızca root): talep/ bekleyen CSR ve özel anahtarı, <zaman>/ kurulu
sertifika. Yeni sertifika ayrı dizine yazılır; nginx kabul etmezse eskisi olduğu gibi çalışmaya devam eder.
Özel anahtar panele hiçbir zaman geri gönderilmez.
"""
import base64
import binascii
import datetime
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

import hp_sites
from hp_core import HelperError, all_states, atomic, check_bool, check_domain, load, run, save

BASE = hp_sites.PAID_TLS
CA = Path(os.environ.get("HP_CERT_CA", "/etc/ssl/certs/ca-certificates.crt"))
PEM_RE = re.compile(rb"-----BEGIN ([A-Z0-9 ]{3,40})-----.*?-----END \1-----", re.S)
MAX_FILE, MAX_FILES = 256 * 1024, 12
_B = default_backend()


# ---------------- gelen dosyaları ayıklama ----------------

def _pfx(raw, password):
    r = subprocess.run(["openssl", "pkcs12", "-legacy", "-nodes", "-passin", "env:HP_PFX"], input=raw, capture_output=True,
                       timeout=30, cwd="/", env={"PATH": "/usr/bin:/bin", "HP_PFX": password or ""})
    if r.returncode:
        raise HelperError("PFX dosyası açılamadı: şifresi yanlış ya da eksik" if b"mac verify" in r.stderr.lower() or b"password" in r.stderr.lower()
                          else "PFX dosyası okunamadı")
    return r.stdout


def _key(raw, password, der=False):
    fn = serialization.load_der_private_key if der else serialization.load_pem_private_key
    try:
        return fn(raw, None, _B)
    except TypeError:
        if not password:
            raise HelperError("özel anahtar şifreli; şifresini de yaz")
        try:
            return fn(raw, password.encode(), _B)
        except (ValueError, TypeError):
            raise HelperError("özel anahtarın şifresi yanlış")


def collect(blobs, password=""):
    """Metin, .crt/.cer, .ca-bundle, .p7b, .pfx/.p12, .key ve bunları içeren ZIP'ten sertifikaları ve anahtarları çıkarır."""
    certs, keys, todo = [], [], []
    for b in blobs:
        if len(b) > MAX_FILE:
            raise HelperError("dosya çok büyük; sertifika dosyası en fazla 256 KB olabilir")
        if b[:4] == b"PK\x03\x04":
            try:
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    for i in z.infolist()[:40]:
                        if not i.is_dir() and i.file_size <= MAX_FILE and not i.filename.startswith("__MACOSX") and len(todo) < 40:
                            with z.open(i) as f:
                                todo.append((f.read(MAX_FILE), True))
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, binascii.Error):
                raise HelperError("ZIP dosyası açılamadı")
        elif b.strip():
            todo.append((b, False))
    while todo:
        b, optional = todo.pop(0)
        found = False
        for m in PEM_RE.finditer(b):
            kind, block = m.group(1), m.group(0) + b"\n"
            try:
                if kind in (b"CERTIFICATE", b"X509 CERTIFICATE"):
                    certs.append(x509.load_pem_x509_certificate(block.replace(b"X509 CERTIFICATE", b"CERTIFICATE"), _B))
                elif kind == b"PKCS7":
                    certs += pkcs7.load_pem_pkcs7_certificates(block)
                elif kind.endswith(b"PRIVATE KEY"):
                    keys.append(_key(block, password))
                elif kind not in (b"CERTIFICATE REQUEST", b"NEW CERTIFICATE REQUEST", b"EC PARAMETERS", b"DH PARAMETERS", b"PUBLIC KEY"):
                    continue
                found = True
            except HelperError:
                raise
            except Exception:  # noqa: BLE001 - kütüphane bozuk veride çok farklı hatalar verir
                raise HelperError("özel anahtar okunamadı; eksik kopyalanmış olabilir" if b"KEY" in kind
                                  else "sertifika okunamadı; BEGIN ve END satırlarıyla birlikte eksiksiz kopyala")
        if found:
            continue
        for fn in (lambda: certs.append(x509.load_der_x509_certificate(b, _B)),
                   lambda: certs.extend(pkcs7.load_der_pkcs7_certificates(b)),
                   lambda: keys.append(_key(b, password, der=True))):
            try:
                fn()
                found = True
                break
            except HelperError:
                raise
            except Exception:  # noqa: BLE001
                continue
        if not found and b[:1] == b"\x30":
            todo.insert(0, (_pfx(b, password), True))
        elif not found and not optional:
            raise HelperError("dosyada ya da metinde sertifika bulunamadı; -----BEGIN CERTIFICATE----- satırıyla başlamalı")
    return certs, keys


# ---------------- doğrulama ----------------

def _pub(k):
    return k.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _signed_by(c, issuer):
    if c.issuer != issuer.subject:
        return False
    k = issuer.public_key()
    try:
        if isinstance(k, rsa.RSAPublicKey):
            k.verify(c.signature, c.tbs_certificate_bytes, padding.PKCS1v15(), c.signature_hash_algorithm)
        elif isinstance(k, ec.EllipticCurvePublicKey):
            k.verify(c.signature, c.tbs_certificate_bytes, ec.ECDSA(c.signature_hash_algorithm))
        else:
            return False
        return True
    except Exception:  # noqa: BLE001 - imza tutmadı ya da desteklenmeyen algoritma
        return False


def _san(c):
    try:
        v = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    except Exception:  # noqa: BLE001 - uzantı yok ya da bozuk
        return []
    return sorted({x.lower() for x in v if re.fullmatch(r"(\*\.)?[a-z0-9.-]{1,253}", x.lower())})


def _name(n):
    def get(oid):
        v = n.get_attributes_for_oid(oid)
        return v[0].value if v else ""
    o, cn = get(NameOID.ORGANIZATION_NAME), get(NameOID.COMMON_NAME)
    return (f"{o} ({cn})" if o and cn and o not in cn else cn or o)[:160]


def _when(c, side):
    """Başlangıç/bitiş (UTC). Yeni cryptography sürümlerinde adı *_utc oldu."""
    v = getattr(c, f"not_valid_{side}_utc", None) or getattr(c, f"not_valid_{side}")
    return v.replace(tzinfo=datetime.timezone.utc)


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _pem(c):
    return c.public_bytes(serialization.Encoding.PEM).decode()


def _trusted(leaf, chain):
    with tempfile.TemporaryDirectory(prefix="hp-tls-") as t:
        a, b = Path(t, "leaf.pem"), Path(t, "chain.pem")
        a.write_text(_pem(leaf))
        b.write_text("".join(map(_pem, chain)))
        rc, _ = run(["openssl", "verify", "-purpose", "sslserver", "-CAfile", str(CA), "-no-CApath",
                     *(["-untrusted", str(b)] if chain else []), str(a)], timeout=30)
        return rc == 0


def examine(d, certs, keys, spare=(), allow_untrusted=False):
    """Anahtara ait sertifikayı bulur, zinciri sıralar, siteye uygunluğunu denetler. (yaprak, zincir, anahtar) döndürür."""
    if not certs:
        raise HelperError("sertifika bulunamadı; firmanın verdiği sertifikayı (CRT) yapıştır ya da dosyasını seç")
    leaf = key = None
    for k in [*keys, *spare]:
        p = _pub(k.public_key())
        leaf = next((c for c in certs if _pub(c.public_key()) == p), None)
        if leaf:
            key = k
            break
    if not leaf:
        raise HelperError("özel anahtar bu sertifikaya ait değil" if keys else
                          "bu sertifikanın özel anahtarı burada yok: sertifikayı bu sayfadaki CSR ile almadıysan özel anahtarını (KEY) da ekle")
    if isinstance(key, rsa.RSAPrivateKey):
        if key.key_size < 2048:
            raise HelperError("RSA anahtarı en az 2048 bit olmalı")
    elif not (isinstance(key, ec.EllipticCurvePrivateKey) and key.curve.name in ("secp256r1", "secp384r1")):
        raise HelperError("desteklenmeyen anahtar türü: RSA (2048+) ya da ECDSA (P-256, P-384) olmalı")
    now, start, end = _now(), _when(leaf, "before"), _when(leaf, "after")
    if end <= now:
        raise HelperError(f"sertifikanın süresi {end:%d.%m.%Y} tarihinde dolmuş")
    if start > now + datetime.timedelta(minutes=10):
        raise HelperError(f"sertifika {start:%d.%m.%Y %H:%M} (UTC) tarihinde geçerli olacak")
    san = _san(leaf)
    if not hp_sites.name_match(san, d):
        raise HelperError(f"sertifika {d} için değil" + (f"; kapsadığı adlar: {', '.join(san[:6])}" if san else "; içinde alan adı (SAN) yok"))
    chain, rest = [], [c for c in certs if c is not leaf]
    while len(chain) < 8:
        nxt = next((c for c in rest if _signed_by((chain or [leaf])[-1], c)), None)
        if not nxt or nxt.issuer == nxt.subject:   # kök sertifika gönderilmez, tarayıcıda zaten var
            break
        chain.append(nxt)
        rest.remove(nxt)
    if not allow_untrusted and not _trusted(leaf, chain):
        raise HelperError("sertifika zinciri tamamlanamadı: firmanın verdiği ara sertifikayı (CA Bundle / Intermediate) da ekle. "
                          "Kendi imzaladığın ya da Cloudflare Origin sertifikasıysa alttaki kutuyu işaretle")
    return leaf, chain, key


# ---------------- kurulum ----------------

def _dir(d):
    BASE.mkdir(parents=True, exist_ok=True)
    os.chmod(BASE, 0o700)
    p = BASE / d
    p.mkdir(exist_ok=True)
    return p


def _load_key(path):
    try:
        return [serialization.load_pem_private_key(Path(path).read_bytes(), None, _B)]
    except (OSError, ValueError, TypeError):
        return []


def store(d, leaf, chain, key):
    """Sertifikayı yeni bir dizine yazar; site durumuna konacak kaydı döndürür."""
    name = f"{int(time.time())}-{os.urandom(3).hex()}"
    c = _dir(d) / name
    c.mkdir(mode=0o700)
    atomic(c / "fullchain.pem", _pem(leaf) + "".join(map(_pem, chain)), 0o644)
    atomic(c / "privkey.pem", key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()).decode(), 0o600)
    san = _san(leaf)
    return {"custom": True, "dir": name, "san": san, "www": hp_sites.name_match(san, f"www.{d}"), "issuer": _name(leaf.issuer)}


def prune(st):
    keep = {"talep"} | {(st.get(k) or {}).get("dir") for k in ("ssl", "ssl_off")}
    p = BASE / st["domain"]
    for x in p.iterdir() if p.is_dir() else []:
        if x.name not in keep:
            shutil.rmtree(x, ignore_errors=True)


def imported(d, x):
    """Başka Hostpanel'den taşınan ücretli sertifika."""
    certs, keys = collect([str(x["cert"]).encode(), str(x["key"]).encode()])
    return store(d, *examine(d, certs, keys, allow_untrusted=True))


def _tls_ready():
    for f in ("/etc/letsencrypt/options-ssl-nginx.conf", "/etc/letsencrypt/ssl-dhparams.pem"):
        if not Path(f).exists():
            raise HelperError("certbot nginx ayar dosyalari eksik")


def _switch(st, new):
    """Siteyi verilen sertifika kaydına geçirir; nginx kabul etmezse hiçbir şey değişmez."""
    old = st.get("ssl")
    st["ssl"] = new
    try:
        hp_sites.apply_vhost(st)
    except HelperError:
        st["ssl"] = old
        raise
    st.pop("ssl_off", None)
    (st.get("moved") or {}).pop("ssl", None)
    save(st)
    shutil.rmtree(hp_sites.IMPORTED_TLS / st["domain"], ignore_errors=True)
    prune(st)


def a_custom_set(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    _tls_ready()
    blobs = p.get("blobs")
    if not isinstance(blobs, list) or len(blobs) > MAX_FILES:
        raise HelperError(f"en fazla {MAX_FILES} dosya yüklenebilir")
    try:
        raw = [base64.b64decode(x, validate=True) for x in blobs]
    except (ValueError, TypeError):
        raise HelperError("geçersiz dosya")
    certs, keys = collect(raw, str(p.get("password") or "")[:200])
    if len(certs) > 30 or len(keys) > 10:
        raise HelperError("çok fazla sertifika var; yalnızca bu siteye ait olanları ekle")
    pending = BASE / d / "talep"
    spare = _load_key(pending / "key.pem")
    for k in ("ssl", "ssl_off"):   # aynı anahtarla yenilenen sertifika
        if (st.get(k) or {}).get("custom"):
            spare += _load_key(BASE / d / st[k]["dir"] / "privkey.pem")
    leaf, chain, key = examine(d, certs, keys, spare, check_bool(p.get("allow_untrusted", False), "allow_untrusted"))
    new = store(d, leaf, chain, key)
    try:
        _switch(st, new)
    except HelperError:
        shutil.rmtree(BASE / d / new["dir"], ignore_errors=True)
        raise
    mine = _load_key(pending / "key.pem")
    if mine and _pub(mine[0].public_key()) == _pub(key.public_key()):
        shutil.rmtree(pending, ignore_errors=True)
    return {"names": hp_sites.cert_names(st), "expires": int(_when(leaf, "after").timestamp()), "issuer": new["issuer"]}


def a_custom_on(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    off = st.get("ssl_off")
    f = BASE / d / (off or {}).get("dir", "-") / "fullchain.pem"
    if not off or not f.is_file():
        raise HelperError("kayıtlı ücretli sertifika yok")
    if _when(x509.load_pem_x509_certificate(f.read_bytes(), _B), "after") <= _now():
        raise HelperError("kayıtlı sertifikanın süresi dolmuş; yenisini yükle")
    _switch(st, off)
    return {"names": hp_sites.cert_names(st)}


def a_custom_forget(p):
    """Kullanılmayan ücretli sertifikayı ve özel anahtarını siler."""
    d = check_domain(p.get("domain"))
    st = load(d)
    if not st.pop("ssl_off", None):
        raise HelperError("kayıtlı ücretli sertifika yok")
    save(st)
    prune(st)
    return {"forgotten": True}


# ---------------- CSR ----------------

def _text(v, label, n=64):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    if len(v) > n or re.search(r"[\x00-\x1f\x7f]", v):
        raise HelperError(f"{label} en fazla {n} karakter olabilir")
    return v


def a_csr_create(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    scope = p.get("scope", "www")
    if scope not in ("single", "www", "wildcard", "all"):
        raise HelperError("geçersiz kapsam")
    names = {"single": [d], "www": [d, f"www.{d}"], "wildcard": [f"*.{d}", d]}.get(scope) or \
        [d, f"www.{d}"] + [a["name"] for a in st.get("aliases", [])]
    if len(names[0]) > 64:
        raise HelperError("alan adı CSR için çok uzun (en fazla 64 karakter)")
    country = str(p.get("country") or "").strip().upper()
    if country and not re.fullmatch(r"[A-Z]{2}", country):
        raise HelperError("ülke iki harfli kod olmalı (ör. TR)")
    attrs = [(NameOID.COUNTRY_NAME, country), (NameOID.STATE_OR_PROVINCE_NAME, _text(p.get("state"), "il")),
             (NameOID.LOCALITY_NAME, _text(p.get("city"), "ilçe / şehir")), (NameOID.ORGANIZATION_NAME, _text(p.get("org"), "firma adı")),
             (NameOID.COMMON_NAME, names[0])]
    kind = p.get("key", "rsa2048")
    if kind == "ec256":
        key = ec.generate_private_key(ec.SECP256R1(), _B)
    elif kind in ("rsa2048", "rsa4096"):
        key = rsa.generate_private_key(65537, int(kind[3:]), _B)
    else:
        raise HelperError("geçersiz anahtar türü")
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(o, v) for o, v in attrs if v]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in dict.fromkeys(names)]), critical=False)
           .sign(key, hashes.SHA256(), _B))
    t = _dir(d) / "talep"
    t.mkdir(mode=0o700, exist_ok=True)
    atomic(t / "key.pem", key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption()).decode(), 0o600)
    atomic(t / "csr.pem", csr.public_bytes(serialization.Encoding.PEM).decode(), 0o600)
    return a_ssl_info({"domain": d})["csr"]


def _csr(d):
    f = BASE / d / "talep" / "csr.pem"
    try:
        c = x509.load_pem_x509_csr(f.read_bytes(), _B)
    except (OSError, ValueError):
        return None
    k = c.public_key()
    return {"pem": f.read_text(), "names": _san(c), "created": int(f.stat().st_mtime),
            "key": f"RSA {k.key_size}" if isinstance(k, rsa.RSAPublicKey) else "ECDSA P-256", "org": _name(c.subject)}


def _info(path):
    try:
        c = x509.load_pem_x509_certificate(Path(path).read_bytes(), _B)
    except (OSError, ValueError):
        return None
    return {"issuer": _name(c.issuer), "names": _san(c), "starts": int(_when(c, "before").timestamp()), "ends": int(_when(c, "after").timestamp())}


def a_ssl_info(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    off = st.get("ssl_off")
    return {"csr": _csr(d), "cert": _info(hp_sites.cert_dir(st) / "fullchain.pem") if st.get("ssl") else None,
            "off": _info(BASE / d / off["dir"] / "fullchain.pem") if off else None}


# ---------------- süre bitiş hatırlatması ----------------

def remind():
    """Ücretli sertifika kendiliğinden yenilenmez: 30, 14, 7, 3 ve 1 gün kala site sahibine e-posta gider. Ücretsiz olan
    bitişe 30 gün kala yenilenir; 7 günün altına düştüyse yenileme başarısızdır, o zaman haber verilir."""
    import hp_notify
    for st in all_states():
        if not st.get("ssl") or not st.get("quota_notify"):
            continue
        d, end, custom = st["domain"], hp_sites.ssl_expiry(st["domain"], st), bool(st["ssl"].get("custom"))
        left = int((end - time.time()) // 86400) if end else None
        step = next((x for x in ((1, 3, 7, 14, 30) if custom else (1, 7)) if left is not None and left <= x), None)
        if step is None:
            continue
        if not custom:
            hp_notify.send_once("ssl", f"ssl-sahip:{d}:{end}:{step}", st["quota_notify"], f"{d} SSL sertifikası yenilenemedi",
                                f"{d} sitesinin ücretsiz SSL sertifikası " + ("doldu" if left < 0 else f"{left} gün sonra doluyor" if left else "bugün doluyor")
                                + " ve kendiliğinden yenilenemedi.\n\nEn sık nedeni alan adının DNS kaydının artık bu sunucuyu göstermemesidir. Kaydı kontrol edin, sonra panelde sitenin "
                                "Genel sekmesinden sertifikayı yeniden alın. Sertifika dolunca ziyaretçiler güvenlik uyarısı görür.")
            continue
        hp_notify.send_once("ssl", f"ssl-sahip:{d}:{end}:{step}", st["quota_notify"],
                            f"{d} SSL sertifikanın süresi " + ("doldu" if left < 0 else f"{left} gün sonra doluyor" if left else "bugün doluyor"),
                            f"{d} sitesindeki ücretli SSL sertifikası ({st['ssl'].get('issuer', '')}) kendiliğinden yenilenmez.\n\n"
                            "Sertifikayı aldığın firmadan yenile, sonra panelde sitenin SSL sekmesinden yeni sertifikayı yükle. "
                            "İstersen aynı sayfadan ücretsiz ve otomatik yenilenen sertifikaya geçebilirsin.")


ACTIONS = {
    "ssl_info": (a_ssl_info, "free"),
    "ssl_csr": (a_csr_create, "lock"),
    "ssl_custom_set": (a_custom_set, "lock"),
    "ssl_custom_on": (a_custom_on, "lock"),
    "ssl_custom_forget": (a_custom_forget, "lock"),
}
