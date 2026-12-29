"""Posta sunucularının İngilizce ve kısaltılmış hata metinlerini nedene ve yapılacak işe çevirir.

why(durum, metin, dsn) -> {code, title, tip, side} ya da None (teslim edilmiş ileti). side: sorunun kimde olduğu:
  biz (bu sunucunun ayarı ya da sınırı), kutu (kutu sahibinin düzeltebileceği), karsi (alıcının sunucusu), gonderen (dışarıdaki gönderen)
Kural sırası önemlidir: özel olan önce gelir.
"""
import re

RULES = [
    # --- bizim koyduğumuz sınırlar (mail/policy.py metinleri)
    ("kisitli", "biz", r"gonderim kisitlandi",
     "Gönderim kısıtlandı", "Kısa sürede çok sayıda ileti çıktığı için kutunun gönderimi durduruldu. Yönetici kutunun iletilerine bakıp gönderimi yeniden açabilir. "
     "İletileri kutu sahibi göndermediyse önce şifre değiştirilmeli."),
    ("sinir-saat", "biz", r"saatlik gonderim sinir",
     "Saatlik gönderim sınırı doldu", "Sonraki saat başında kendiliğinden açılır. Toplu gönderim için yönetici sınırı artırabilir."),
    ("sinir-alan", "biz", r"alan adinin gunluk gonderim sinir",
     "Alan adının günlük gönderim sınırı doldu", "Aynı alan adındaki bütün kutuların toplamı sınıra ulaştı. Gece yarısı sıfırlanır; yönetici sınırı artırabilir."),
    ("sinir-gun", "biz", r"gunluk gonderim sinir",
     "Günlük gönderim sınırı doldu", "Gece yarısı sıfırlanır; yönetici kutunun sınırını artırabilir. Bu kadar ileti gönderilmediyse kutunun şifresini değiştir."),
    ("sayac", "biz", r"gonderim sayaci gecici", "Gönderim sayacı çalışmıyor", "Geçici bir sunucu sorunu; ileti yeniden denenir. Sürerse yönetici hostpanel-mailpolicy servisine bakmalı."),
    ("kutu-dolu", "kutu", r"posta kutusu dolu", "Alıcının kutusu dolu",
     "Kutu sahibi büyük iletileri silip çöp kutusunu boşaltmalı ya da kutunun kotası artırılmalı."),
    # --- gönderirken
    ("adres-izni", "kutu", r"sender address rejected: not (owned|logged)|sender address rejected.*not owned by user",
     "Bu adresten gönderme izni yok", "Programdaki \"gönderen adresi\" giriş yapılan kutudan farklı. Outlook'ta hesabın e-posta adresini ve kullanıcı adını aynı yap; "
     "başka bir adresten göndermek için o adresi bu kutuya yönlendirme olarak ekle."),
    ("giris-yok", "kutu", r"relay access denied|authentication required|client host rejected: access denied",
     "Giriş yapılmadan gönderilmeye çalışıldı", "Outlook'ta \"Giden sunucum (SMTP) için kimlik doğrulaması gerekiyor\" seçeneği açılmalı; giden sunucu portu 465 (SSL) ya da 587 (STARTTLS) olmalı."),
    ("alici-yok-yerel", "gonderen", r"recipient address rejected: (user unknown|undeliverable)|user unknown in virtual mailbox",
     "Bu sunucuda böyle bir kutu yok", "Adres yanlış yazılmış ya da kutu silinmiş. Gerekliyse kutuyu oluştur ya da adrese yönlendirme ekle."),
    ("gonderen-dns", "gonderen", r"sender address rejected: domain (not found|.* does not accept mail)|sender address rejected.*malformed dns",
     "Gönderenin alan adı bulunamadı", "Gönderenin alan adında DNS kaydı yok; genellikle sahte gönderendir."),
    ("alici-dns", "kutu", r"recipient address rejected: domain not found|host or domain name not found|name service error|domain not found|no mail server|nullmx|does not accept mail",
     "Alıcının alan adı posta almıyor", "Adresteki alan adı yanlış yazılmış ya da posta kaydı (MX) yok. Adresi kontrol et."),
    ("kara-liste", "karsi", r"spamhaus|barracuda|spamcop|sorbs|\brbl\b|dnsbl|black ?list|block ?list|blocked using|s3140|s3150|banned sending ip|poor reputation|ip.{0,30}reputation",
     "Sunucunun IP adresi kara listede", "Karşı taraf IP adresimizi engelliyor. Yönetici, metinde adı geçen listeden çıkarma başvurusu yapmalı ve spam gönderen kutu olup olmadığına bakmalı."),
    ("ptr", "karsi", r"reverse dns|ptr record|\brdns\b|5\.7\.25",
     "Sunucunun ters DNS (PTR) kaydı eksik", "Yönetici, sunucu sağlayıcısının panelinden PTR kaydını posta sunucusunun adına ayarlamalı."),
    ("dogrulama", "biz", r"unauthenticated|\bspf\b|\bdkim\b|\bdmarc\b|5\.7\.(26|23)\b|sender policy",
     "SPF, DKIM ya da DMARC doğrulaması başarısız", "Alan adının DNS kayıtları eksik ya da hatalı. Panelde E-posta sayfasındaki SPF, DKIM ve DMARC kayıtlarını alan adı sağlayıcısına ekle."),
    ("spam", "karsi", r"spam|gtube|unsolicited|content rejected|message rejected as|policy violation|5\.7\.1.*(content|blocked)|junk mail|virus|malware",
     "İleti spam ya da zararlı sayıldı", "Karşı taraf içeriği reddetti. Bağlantıları, ekleri ve konuyu sadeleştir; toplu gönderimse alıcı sayısını azalt."),
    ("hiz", "karsi", r"rate limit|too many (messages|connections|recipients|emails)|throttl|sending rate|4\.7\.28|try again later.*limit|unusual rate|temporarily deferred due to",
     "Karşı taraf gönderimi yavaşlattı", "Kısa sürede çok ileti gittiği için alıcının sunucusu bekletiyor. İleti kendiliğinden yeniden denenir."),
    ("karsi-dolu", "karsi", r"mailbox (is )?full|over ?quota|quota exceeded|insufficient (system )?storage|out of storage|storage.*exceeded|mailbox size limit|552.{0,8}5\.2\.2|\b[45]\.2\.2\b",
     "Alıcının kutusu dolu", "Alıcı kutusunda yer açmalı; ona başka bir yoldan haber ver."),
    ("alici-yok", "karsi", r"user unknown|unknown user|no such user|does not exist|doesn't exist|user not found|mailbox (unavailable|not found)|invalid recipient|unknown recipient|recipient not found|unrouteable address|"
     r"recipientnotfound|address rejected|no mailbox|account .*disabled|inactive|\b5\.1\.(0|1|10)\b",
     "Alıcı adresi yok", "Adres yanlış yazılmış ya da kutu kapatılmış. Doğru adresi kontrol edip yeniden gönder."),
    ("buyuk", "kutu", r"message (size|too large|too big)|exceeds.*size|size limit|5\.3\.4|too large",
     "İleti çok büyük", "Ekleri küçült ya da bir bağlantıyla paylaş; sınır genellikle 25 MB'tır."),
    ("bekletme", "karsi", r"greylist|grey-list|graylist|try again|temporarily (rejected|deferred|unavailable)|4\.7\.1|please retry",
     "Karşı taraf geçici olarak bekletiyor", "Tanımadığı sunucudan gelen ilk iletiyi bekleten bir önlemdir. İleti birkaç dakika içinde kendiliğinden yeniden denenir."),
    ("tls", "karsi", r"\btls\b|\bssl\b|certificate|handshake",
     "Şifreli bağlantı kurulamadı", "Karşı sunucunun sertifikasında ya da şifreleme ayarında sorun var; ileti yeniden denenir."),
    ("ulasilamadi", "karsi", r"connection timed out|connection refused|no route to host|network is unreachable|lost connection|timed out|connection reset",
     "Alıcının sunucusuna ulaşılamadı", "Karşı sunucu kapalı ya da bağlantıyı engelliyor. İleti 5 gün boyunca yeniden denenir."),
    ("helo", "gonderen", r"helo command rejected|need fully-qualified",
     "Bağlanan sunucu kendini yanlış tanıttı", "Dışarıdaki göndericinin ayarı hatalı; genellikle spam yazılımıdır."),
    ("hat-hizi", "kutu", r"too much mail|too many (errors|auth)|rate from|error: too many",
     "Çok sık bağlantı denendi", "Aynı adresten çok sık deneme yapıldı. Programdaki hatalı hesabı düzelt, birkaç dakika sonra yeniden dene."),
    ("engelli", "karsi", r"access denied|not authorized|blocked|prohibited|refused|denied|5\.7\.1\b",
     "Karşı taraf iletiyi reddetti", "Alıcının sunucusu bizi ya da göndereni engelliyor. Alıcıdan adresini güvenli listeye almasını iste."),
]
RULES = [(c, side, re.compile(rx, re.I), t, tip) for c, side, rx, t, tip in RULES]
OTHER = {"deferred": ("bekliyor", "karsi", "İleti bekliyor", "Geçici bir sorun var; ileti 5 gün boyunca kendiliğinden yeniden denenir."),
         "bounced": ("dondu", "karsi", "İleti geri döndü", "Karşı sunucu iletiyi kabul etmedi; ayrıntı sunucunun yanıtında yazıyor."),
         "expired": ("dondu", "karsi", "Teslim süresi doldu", "İleti 5 gün boyunca teslim edilemedi ve gönderene geri döndü."),
         "rejected": ("red", "gonderen", "Sunucu iletiyi kabul etmedi", "Ayrıntı sunucunun yanıtında yazıyor.")}
LOGIN = {
    "sifre": ("Şifre yanlış", "Programda kayıtlı şifre eski ya da hatalı. Şifreyi yeniden yaz; kullanıcı adı olarak e-posta adresinin tamamını kullan."),
    "2fa": ("İki adımlı doğrulama açık, uygulama şifresi gerekli", "Bu kutuda kutunun kendi şifresi Outlook, telefon gibi programlarda geçmez. Webmail > Ayarlar > Güvenlik bölümünden uygulama şifresi oluşturulup programa o yazılmalı."),
    "yok": ("Bu adreste kutu yok", "Kullanıcı adı yanlış yazılmış ya da kutu silinmiş. Kullanıcı adı e-posta adresinin tamamı olmalı."),
    "adres": ("Kullanıcı adı eksik", "Kullanıcı adı olarak yalnızca @ işaretinden önceki kısım yazılmış; e-posta adresinin tamamı yazılmalı."),
    "kapali": ("Kutu ya da alan adı kapalı", "Kutu panelde pasif yapılmış. Yönetici kutuyu yeniden etkinleştirebilir."),
    "tls": ("Şifreli bağlantı kurulamadı", "Program eski bir şifreleme (TLS 1.0/1.1) kullanıyor ya da sunucu adını sertifikadakiyle aynı yazmamış. Outlook ve Windows güncellenmeli, "
            "sunucu adı olarak panelde yazan posta sunucusu adı kullanılmalı."),
}


def why(status, detail, dsn=""):
    if status in ("sent", "", None):
        return None
    text = f"{dsn or ''} {detail or ''}"
    for code, side, rx, title, tip in RULES:
        if rx.search(text):
            return {"code": code, "side": side, "title": title, "tip": tip}
    code, side, title, tip = OTHER.get(status, OTHER["rejected"])
    return {"code": code, "side": side, "title": title, "tip": tip}


def login(code):
    t = LOGIN.get(code) or LOGIN["sifre"]
    return {"code": "giris-" + (code if code in LOGIN else "sifre"), "side": "kutu", "title": t[0], "tip": t[1]}


def login_code(state, user):
    """Hatalı girişin nedeni, kutunun o anki durumundan: Dovecot her şifre listesi için ayrı ve çelişkili satır yazar."""
    if not user:
        return "sifre"
    if "@" not in user:
        return "adres"
    b, d = state["boxes"].get(user), state["domains"].get(user.partition("@")[2])
    if not b or not d:
        return "yok"
    if not b.get("active", True) or not d.get("active", True):
        return "kapali"
    return "2fa" if b.get("totp") else "sifre"
