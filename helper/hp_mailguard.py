"""Posta kutusu gözetimi: ani gönderim (spam) kısıtlaması ve bildirimi, yöneticinin destek için kutu açması.

Kısıtlamayı mail/policy.py verir ve kendi veritabanına yazar (held). Buradan yalnızca okunur; yöneticinin kararı (açma, elle
kapatma, denetim dışı bırakma) kutunun durumuna, oradan da policy'nin okuduğu limits.json'a yazılır.

Destek girişi: yönetici şifreyi görmez ve değiştirmez. Panel 60 saniyelik tek kullanımlık bağlantı üretir; webmail bununla
yalnızca IMAP ve süzgeç için, yalnızca 127.0.0.1'den geçerli, 30 dakikalık bir anahtar alır. Bu anahtarla ileti gönderilemez,
şifre ve güvenlik ayarları değiştirilemez. Her açılış kutu sahibine bildirilir ve kayda geçer.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import traceback

import hp_mailown as own
import hp_mailsec as sec
from hp_core import HelperError, atomic, run

SEEN = own.CONF_DIR / "mail-holds.json"
SUPPORT_TTL, TOKEN_TTL = 1800, 60
FOREVER = 9999999999
_LOCK, _TOKENS = threading.Lock(), {}


# ---------------- kısıtlamalar ----------------

def _rows(sql, *a):
    if not own.POLICY_DB.exists():
        return []
    try:
        c = sqlite3.connect(own.POLICY_DB, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA query_only=1")
            return [dict(r) for r in c.execute(sql, a)]
        finally:
            c.close()
    except sqlite3.Error:       # servis henüz yeni sürümle başlamamış olabilir
        return []


def holds(s=None):
    """{kutu: {by: "sistem"|yönetici, since, until (0 = yönetici açana kadar), rcpts, minutes}}: şu an kısıtlı olanlar"""
    s, out, now = s or own.load(), {}, time.time()
    for r in _rows("SELECT * FROM held WHERE until>? ORDER BY id", int(now)):
        b = s["boxes"].get(r["box"])
        if b and not b.get("trusted") and r["since"] >= b.get("released", 0) and r["since"] >= b.get("created", 0):
            out[r["box"]] = {"by": "sistem", "since": r["since"], "until": 0 if r["until"] == FOREVER else r["until"], "rcpts": r["rcpts"], "minutes": r["minutes"]}
    for a, b in s["boxes"].items():
        if b.get("held"):
            out[a] = {"by": b["held"]["by"], "since": b["held"]["at"], "until": 0, "rcpts": 0, "minutes": 0}
    return out


def _peers(s, u):
    """Kutunun gönderebildiği, başka kutuyla paylaşılmayan adresler."""
    return [u] + [a["address"] for a in s["aliases"] if [g for g in a["goto"] if g in s["boxes"]] == [u] and not a["address"].startswith("@")]


def hold_action(p):
    """hold: gönderimi durdur, release: aç, trust/untrust: ani gönderim denetimi dışında tut / yeniden denetle, purge: kuyruktaki iletilerini sil"""
    u, op, who = own.check_email(p.get("box")), p.get("op"), re.sub(r"[^A-Za-z0-9_.-]", "", str(p.get("by") or "yönetici"))[:64] or "yonetici"
    now = int(time.time())
    if op not in ("hold", "release", "trust", "untrust", "purge"):
        raise HelperError("gecersiz islem")
    if op == "purge":
        s = own.load()
        if u not in s["boxes"]:
            raise HelperError("posta kutusu bulunamadi")
        mine, n = set(_peers(s, u)), 0
        for r in own.queue({"all": True})["rows"]:
            if r["from"].lower() in mine:
                own.queue_action({"op": "delete", "id": r["id"]})
                n += 1
        return {"deleted": n}
    with own.change() as s:
        b = s["boxes"].get(u)
        if not b:
            raise HelperError("posta kutusu bulunamadi")
        if op == "hold":
            b["held"] = {"by": who, "at": now}
        elif op in ("release", "trust"):
            b.pop("held", None)
            b["released"] = now + 1     # aynı saniyede yazılmış kısıtlama da kalksın
        if op == "trust":
            b["trusted"] = True
        elif op == "untrust":
            b.pop("trusted", None)
    if op == "hold":
        sec.notice(u, "Gönderimin durduruldu", "Yönetici bu kutunun ileti göndermesini durdurdu. Gelen iletiler etkilenmez. Nedenini öğrenmek ve açtırmak için yöneticinle iletişime geç.", "")
    elif op != "untrust":
        sec.notice(u, "Gönderimin yeniden açıldı", "Yönetici kısıtlamayı kaldırdı; yeniden ileti gönderebilirsin.", "")
    return {"box": u}


def limits_extra(s):
    """limits.json'a eklenenler (mail/policy.py okur)."""
    lim = {k: s["limits"][k] for k in ("burst_rcpt", "burst_min", "burst_hold")}
    lim["trusted"] = sorted(a for a, b in s["boxes"].items() if b.get("trusted"))
    lim["held"] = sorted(a for a, b in s["boxes"].items() if b.get("held"))
    lim["released"] = {a: max(b.get("released", 0), b.get("created", 0)) for a, b in s["boxes"].items() if b.get("released") or b.get("created")}
    return lim


def _when(until):
    return "yönetici açana kadar" if until in (0, FOREVER) else time.strftime("%d.%m.%Y %H:%M", time.localtime(until)) + "'e kadar"


def _panel(path):
    from hp_core import PANEL_DOMAIN
    return f"https://{PANEL_DOMAIN}{path}" if PANEL_DOMAIN else ""


def _evidence(u, since):
    """Bildirime eklenecek kısa özet: nereden, kime."""
    import hp_events
    try:
        r = hp_events.box_report({"box": u, "days": 1})
    except (HelperError, sqlite3.Error, OSError):
        return ""
    out = []
    if r["ips"]:
        out.append("Bağlanılan adresler:\n" + "\n".join(f"  {x['ip'] or 'webmail'} ({x['proto']}): {x['n']} ileti" + ("" if x["old"] or not x["ip"] else ", daha önce görülmemiş adres") for x in r["ips"][:5]))
    if r["domains"]:
        out.append("Alıcıların alan adları:\n" + "\n".join(f"  {d}: {n}" for d, n, _ in r["domains"][:8]))
    return "\n\n" + "\n\n".join(out) if out else ""


def check_holds():
    """Yeni kısıtlamaları yöneticiye, kutuya ve hizmet sahibine bildirir."""
    import hp_notify as N
    try:
        last = json.loads(SEEN.read_text())["id"]
    except (OSError, ValueError, KeyError):
        last = None
    top = (_rows("SELECT max(id) m FROM held") or [{"m": 0}])[0]["m"] or 0
    if last is None or top < last:      # ilk çalışma ya da yenilenmiş veritabanı: geçmiş için bildirim yağmasın
        fresh = [] if last is None and top == 0 else _rows("SELECT * FROM held WHERE since>?", int(time.time()) - 600)
    else:
        fresh = _rows("SELECT * FROM held WHERE id>? ORDER BY id", last) if top > last else []
    if last != top:
        atomic(SEEN, json.dumps({"id": top}), 0o600)
    s = own.load()
    for r in fresh:
        u = r["box"]
        if u not in s["boxes"]:
            continue
        stopped = r["until"] > r["since"]
        what = f"{u} son {r['minutes']} dakikada {r['rcpts']} alıcıya ileti gönderdi."
        N.send("spam", f"{u}: ani gönderim artışı" + (", gönderim durduruldu" if stopped else ""),
               what + (f"\nSpam olabileceği için kutunun gönderimi {_when(r['until'])} durduruldu.\n" if stopped else "\nKısıtlama ayarı kapalı olduğu için gönderim sürüyor.\n")
               + _evidence(u, r["since"]) + "\n\nBu kutunun çıkan iletilerini ayrıntılı görmek, gönderimi açmak ya da kuyruktaki iletilerini silmek için:\n"
               + _panel(f"/mailsrv/box?u={u}") + "\n\nKutu sahibi göndermediyse şifre çalınmış demektir: önce şifreyi değiştir, sonra gönderimi aç.")
        if stopped:
            sec.notice(u, "Gönderimin geçici olarak durduruldu", f"Kutundan son {r['minutes']} dakikada {r['rcpts']} alıcıya ileti gönderildi. Spam olabileceği için gönderimin {_when(r['until'])} "
                       "durduruldu; gelen iletiler etkilenmez. Bu iletileri sen göndermediysen şifreni hemen değiştir. Sen gönderdiysen yöneticinle iletişime geç.")
            N.send_to("maillimit", N.owner_emails("maildomain", u.partition("@")[2]), f"{u} gönderimi durduruldu",
                      f"{what}\n\nSpam olabileceği için bu kutunun gönderimi {_when(r['until'])} durduruldu; gelen iletiler etkilenmez.\n\n"
                      "İletileri kutunun sahibi göndermediyse şifresi çalınmış olabilir: panelden şifreyi hemen değiştirin. Bilinçli bir toplu gönderimse hizmet sağlayıcınızla iletişime geçin.",
                      footer="Bu e-posta barındırma panelinizin posta güvenliği uyarısıdır.")


def check_bounces():
    """Son bir saatte iletilerinin çoğu geri dönen kutu: çalınmış hesapların en belirgin izi. Yalnızca bildirilir."""
    import hp_events
    import hp_notify as N
    c = hp_events._db()
    try:
        rows = c.execute("SELECT m.user, count(*) n, sum(r.status='bounced') b FROM rcpt r JOIN msg m ON m.id=r.mid WHERE m.user<>'' AND m.ts>? "
                         "GROUP BY m.user HAVING b>=15 AND b*100>=n*40", (int(time.time()) - 3600,)).fetchall()
    finally:
        c.close()
    s = own.load()
    for u, n, b in rows:
        if u in s["boxes"] and not s["boxes"][u].get("trusted"):
            N.alert("spam", f"donen:{u}", f"{u}: iletilerin çoğu geri dönüyor", f"{u} son bir saatte {n} alıcıya gönderdi, {b} tanesi geri döndü. Bu, spam gönderen çalınmış kutularda sık görülür."
                    + _evidence(u, 0) + "\n\nİletileri incelemek ya da gönderimi durdurmak için:\n" + _panel(f"/mailsrv/box?u={u}"), every=6 * 3600)


def loop():
    """Ani gönderim birkaç saniye içinde bildirilsin diye 5 dakikalık denetimden ayrıdır."""
    n = 0
    while True:
        time.sleep(15)
        try:
            if own.load()["active"]:
                check_holds()
                support_expire()
                n += 1
                if n % 20 == 0:
                    check_bounces()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


# ---------------- kutunun durumu ----------------

def box_info(s, u):
    b, d = s["boxes"][u], s["domains"].get(u.partition("@")[2], {})
    r = next(x for x in own.usage(s, u.partition("@")[2])["boxes"] if x["box"] == u)
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - 2 * 86400))
    cnt = {(x["day"], x["hour"]): (x["rcpts"], x["blocked"]) for x in _rows("SELECT day,hour,rcpts,blocked FROM sent WHERE box=? AND day>=?", u, since)}
    hours = []
    for i in range(47, -1, -1):
        t = time.localtime(time.time() - i * 3600)
        n, bl = cnt.get((time.strftime("%Y-%m-%d", t), t.tm_hour), (0, 0))
        hours.append({"t": int(time.time()) - i * 3600, "n": n, "blocked": bl})
    return {"usage": r, "hold": holds(s).get(u), "trusted": bool(b.get("trusted")), "active": b.get("active", True) and d.get("active", True), "twofa": bool(b.get("totp")),
            "name": b.get("name", ""), "hours": hours, "limits": s["limits"], "domain": u.partition("@")[2],
            "past": _rows("SELECT since, until, rcpts, minutes FROM held WHERE box=? AND since>=? ORDER BY id DESC LIMIT 10", u, b.get("created", 0)),
            "queued": sum(1 for x in own.queue({"all": True})["rows"] if x["from"].lower() in set(_peers(s, u))) if own.LIVE else 0}


def box_states(s, domain="", box=""):
    """Şu an süren sorunlar: kısıtlı, sınırı dolmuş, kutusu dolmuş, kapalı ya da DNS bekleyen kutular."""
    out, held = [], holds(s)
    add = lambda b, code, level, title, tip: out.append({"box": b, "code": code, "level": level, "title": title, "tip": tip})  # noqa: E731
    mine = lambda a: (not domain or a.endswith("@" + domain)) and (not box or a == box)  # noqa: E731
    qa = own._quota_all()
    for r in own.usage(s, domain or None)["boxes"]:
        a = r["box"]
        if not mine(a):
            continue
        b = s["boxes"][a]
        if a in held:
            h = held[a]
            add(a, "kisitli", "danger", "Gönderim kısıtlı", (f"{h['minutes']} dakikada {h['rcpts']} alıcıya gönderdiği için durduruldu" if h["by"] == "sistem" else "Yönetici durdurdu") + f", {_when(h['until'])}.")
        if r["limit"] and r["today"] >= r["limit"]:
            add(a, "sinir", "danger", "Günlük gönderim sınırı doldu", f"Bugün {r['today']} / {r['limit']} alıcı. Gece yarısı sıfırlanır.")
        used, total = qa.get(a, (0, 0))[0], (b.get("quota_mb") or 0) * own.MB
        if total and used >= total * .9:
            full = used >= total
            add(a, "dolu", "danger" if full else "warn", "Kutu doldu, yeni ileti alamıyor" if full else f"Kutunun %{int(100 * used / total)} kadarı dolu", "Büyük iletiler silinip çöp kutusu boşaltılmalı ya da kota artırılmalı.")
        if not b.get("active", True):
            add(a, "kapali", "warn", "Kutu pasif", "Bu kutuya girilemez ve posta gelmez. Düzenle bölümünden etkinleştirilebilir.")
    for d, x in s["domains"].items():
        if (domain and d != domain) or (box and not box.endswith("@" + d)):
            continue
        if x.get("pending"):
            add(d, "dns", "warn", "DNS bekleniyor", "MX kaydı bu sunucuyu göstermediği için posta akışı kapalı.")
        if not x.get("active", True):
            add(d, "kapali", "warn", "Alan adı pasif", "Bu alan adındaki kutuların hiçbiri çalışmaz.")
    return out


# ---------------- yöneticinin kutuyu açması ----------------

def support_open(p):
    """Panelden: tek kullanımlık bağlantı."""
    u, who = own.check_email(p.get("box")), re.sub(r"[^A-Za-z0-9_.-]", "", str(p.get("by") or ""))[:64]
    s = own.load()
    b, d = s["boxes"].get(u), s["domains"].get(u.partition("@")[2], {})
    if not s["active"] or not b or not who:
        raise HelperError("posta kutusu bulunamadi")
    if not b.get("active", True) or not d.get("active", True):
        raise HelperError("kutu ya da alan adi kapali; once etkinlestir")
    tok, now = secrets.token_urlsafe(32), time.time()
    with _LOCK:
        for k in [k for k, v in _TOKENS.items() if v[2] < now]:
            del _TOKENS[k]
        _TOKENS[hashlib.sha256(tok.encode()).hexdigest()] = (u, who, now + TOKEN_TTL)
    return {"url": f"https://{s['host']}/#destek/{tok}", "box": u}


def support_take(p):
    """Webmail'den: bağlantıyı bir kez geçerli anahtara çevirir."""
    with _LOCK:
        u, who, exp = _TOKENS.pop(hashlib.sha256(str(p.get("token") or "").encode()).hexdigest(), ("", "", 0))
    if not u or exp < time.time():
        raise HelperError("Bağlantının süresi dolmuş ya da kullanılmış; panelden yeniden aç.")
    key, until = secrets.token_urlsafe(32), int(time.time()) + SUPPORT_TTL
    with own.change() as s:
        if u not in s["boxes"]:
            raise HelperError("Posta kutusu bulunamadı.")
        s["boxes"][u]["support"] = {"hash": hashlib.sha256(key.encode()).hexdigest(), "until": until, "by": who}
    if sec.rate(("destek", u), 1, 6 * 3600):
        sec.notice(u, "Kutun destek için açıldı", f"Sunucu yöneticisi, sorun çözmek için kutunu {time.strftime('%d.%m.%Y %H:%M')} tarihinde açtı. Bu oturum en fazla 30 dakika sürer; "
                   "senin adına ileti gönderemez, şifreni göremez ve güvenlik ayarlarını değiştiremez. Bundan haberin yoksa yöneticine sor.", "")
    print(f"destek girisi: {who} -> {u}", flush=True)
    return {"username": u, "key": key, "by": who, "until": until}


def support_end(p):
    u = own.check_email(p.get("username"))
    if own.load()["boxes"].get(u, {}).get("support"):
        with own.change() as s:
            s["boxes"].get(u, {}).pop("support", None)
        own.kick(u)
    return {}


def support_expire():
    now = time.time()
    old = [a for a, b in own.load()["boxes"].items() if b.get("support") and b["support"]["until"] < now]
    if old:
        with own.change() as s:
            for a in old:
                s["boxes"].get(a, {}).pop("support", None)


def support_lines(logins):
    """Dovecot'un destek dosyası: anahtar yalnızca imap ve sieve hizmetinde, yalnızca bu sunucudan geçer (SMTP'de geçmez)."""
    now = time.time()
    return [f"{svc}/{a}:{{SHA256.HEX}}{b['support']['hash']}::::::allow_nets=127.0.0.1" for a, b in sorted(logins.items())
            if b.get("support") and b["support"]["until"] > now for svc in ("imap", "sieve")]


own.WEBMAIL_ACTIONS.update({"webmail_support": support_take, "webmail_support_end": support_end})
