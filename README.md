# Hostpanel

Tek sunucu için hafif ve güvenli bir hosting kontrol paneli:
siteler, PHP 8.1–8.4, SSL, dosya yöneticisi, MariaDB, yedekler, e-posta (kendi sistemi + webmail veya mailcow), WordPress, istatistik.

## Kurulum (tek komut)

Temiz bir **Ubuntu 24.04 veya 22.04** (Debian 12/13 de desteklenir) sunucuda, panel için kullanacağın alan adının
DNS A kaydı sunucuyu gösterirken:

```bash
curl -fsSL https://raw.githubusercontent.com/mertkulatr/hostpanel/main/install.sh | sudo bash -s -- --domain panel.ornek.com --email sen@ornek.com
```

Kurulum nginx, MariaDB, PHP-FPM, certbot, fail2ban ve paneli kurar; panel için Let's Encrypt sertifikası alır
(DNS hazır değilse geçici olarak kendinden imzalı sertifika kullanır) ve sonunda ilk yöneticinin **şifresini ve
2FA QR kodunu** ekrana basar (`/root/hostpanel-ilk-giris.txt` dosyasına da yazar; girişten sonra sil).

| Seçenek | Açıklama |
|---|---|
| `--domain` | Panel adresi (zorunlu) |
| `--email` | Let's Encrypt bildirim e-postası |
| `--admin` | İlk yönetici adı (varsayılan `admin`) |
| `--php "8.3 8.4"` | Kurulacak PHP sürümleri (varsayılan `8.1 8.2 8.3 8.4`) |
| `--trusted-ips "1.2.3.4 10.0.0.0/8"` | fail2ban'ın asla engellemeyeceği adresler |
| `--no-ssl` | Let's Encrypt deneme |

Güncelleme: panelde **Ayarlar > Güncelleme** (tek tık) veya `sudo bash /opt/hostpanel-src/update.sh`
(yedek + sağlık kontrolü + otomatik geri dönüş).
Sunucuya özel ayarlar: `/etc/hostpanel/hostpanel.conf`. E-posta isteniyorsa panelde
**E-posta** sayfasından seçilir ve oradan kurulur (aşağıda). Elle kurulmuş mailcow otomatik tanınır.

### E-posta: iki seçenek

| | Hostpanel e-posta | mailcow |
|---|---|---|
| Yapı | Postfix + Dovecot + Rspamd (apt paketleri) + kendi webmail'imiz | Docker üzerinde mailcow-dockerized |
| Bellek / disk | ~300 MB / az | en az 3 GB (önerilen 6 GB) / en az 20 GB boş |
| Webmail | bizim yazdığımız (klasör, arama, ek, imza, otomatik yanıt, süzgeç, yönlendirme, kişiler) | SOGo (takvim, ActiveSync dahil) |
| Gönderim sınırı, kayıtlar, kuyruk | panelde | mailcow'un kendi arayüzünde |

Kurulumdan önce `mail.ornek.com` gibi bir adın A kaydı sunucuyu göstermeli. Ters DNS (PTR) kaydını sunucu sağlayıcısı
ayarlar; ayarlanmazsa büyük sağlayıcılar iletileri spam sayabilir. İki sistem aynı portları kullanır, biri durdurulunca
(kutular silinmez) öbürü seçilebilir; iletiler aralarında kendiliğinden taşınmaz.

Kutuların gecelik yedeği `/var/backups/hostpanel/_mail/` altındadır (son 3). Geri yüklemek için:
`systemctl stop postfix dovecot && tar -xzpf mail-....tar.gz -C / && systemctl restart hostpanel-helper dovecot postfix`,
ardından panelde bir alan adının ayarlarını kaydetmek haritaları yeniden üretir.

### İki sunucu birlikte nasıl çalışır

```
Müşteri ──► Paymenter (musteri.ornek.com)            Hostpanel (panel.ornek.com)
            satış sitesi, sepet, fatura,   ── API ──►  hesap, web sitesi, e-posta,
            Havale/EFT · iyzico · PayTR,    (Bearer    kota, SSL, yedek
            destek, yönetim, Ekip           anahtar,
                     │                      IP kısıtlı)
                     └── "Hostpanel'e giriş" ── tek kullanımlık SSO bağlantısı (120 sn) ──► müşteri paneli
```

1. Ödeme onaylanınca Paymenter, Hostpanel API'siyle müşteri hesabını, alan adının sitesini ve (pakette varsa)
   e-postasını açar; müşteriye girmesi gereken DNS kayıtlarını destek talebi olarak gönderir.
2. Paket değişince kotalar güncellenir, ödeme gecikince hesap askıya alınır, ödenince açılır, hizmet bitince silinir.
3. Müşteri şifre girmeden, Paymenter'daki hizmet sayfasından kendi Hostpanel'ine geçer.

**Kurulum sırası** (iki ayrı Ubuntu sunucu, iki alan adı):

1. Hostpanel'i aşağıdaki tek komutla kur, yönetici olarak gir (şifre + 2FA kurulum sonunda ekranda).
2. Hostpanel > **Müşteriler > API ve tek tıkla giriş**: API anahtarı oluştur (İzinli IP'ler: Paymenter sunucusunun IP'si),
   "Müşteri paneli adresi"ne Paymenter adresini yaz.
3. Paymenter'ı aşağıdaki komutla `--hostpanel-url https://panel.ornek.com --hostpanel-anahtar hp_...` ekleyerek kur
   (önceden kurduysan aynı komutu bu iki seçenekle tekrar çalıştırman yeterli; veriye dokunmaz).
4. Paymenter yönetimi: ürün oluştur (sunucu: Hostpanel, disk/site/posta kutusu), ödeme yöntemini etkinleştir, SMTP'yi gir.

### Müşteri paneli ve faturalama (Paymenter) — ayrı sunucuya tek komut

Satış sitesi, faturalama, destek talepleri ve Hostpanel'de otomatik hesap açma için (Ubuntu 22.04 / 24.04):

```bash
curl -fsSL https://raw.githubusercontent.com/mertkulatr/hostpanel/main/integrations/paymenter/kur.sh | sudo bash -s -- --alan-adi musteri.ornek.com --eposta sen@ornek.com --firma "Firma Adı"
```

Ayrıntılar ve seçenekler: [`integrations/paymenter/README.md`](integrations/paymenter/README.md).

## Mimari (korunuyor)

```
nginx :443 ─► uvicorn /run/hostpanel-web/panel.sock  (app/, kullanıcı: hostpanel, yetkisiz, ağ portu yok)
                    │ unix soket /run/hostpanel/helper.sock (yalnızca root + hostpanel)
                    ▼
              helper/helper.py (root)  ─► nginx, php-fpm (site başına servis), certbot, MariaDB, crontab, apt, docker/mailcow API
                    │
                    └─► fileworker.py  (site kullanıcısına düşürülmüş yetkiyle dosya işlemleri)
```

- **Web (app/)**: FastAPI + Jinja2, SQLite (`/opt/hostpanel/data/panel.db`). Hiçbir root işi yapmaz.
- **Helper (helper/)**: Her işlem `ACTIONS` tablosunda tanımlı ve parametreleri doğrulanır. Yapılandırma
  değişiklikleri `CONFIG_LOCK` altında, uzun işler (yedek, geri yükleme, SSL, apt, WordPress) arka plan
  **işi** olarak çalışır ve panelde `/jobs` altında canlı izlenir.
- **Dosya işlemleri** root olarak değil, sitenin kendi Linux kullanıcısıyla yapılır (symlink kaçışları
  çekirdek seviyesinde engellenir).
- Panel ↔ helper arasında dosya aktarımı `/opt/hostpanel/data/spool` üzerinden, `O_NOFOLLOW` ile yapılır;
  2 saatten eski dosyalar otomatik silinir.

| Modül | Dosya |
|---|---|
| Siteler, PHP, nginx, SSL, loglar, DNS | `helper/hp_sites.py`, `app/routes/sites.py` |
| Dosya yöneticisi | `helper/hp_files.py`, `helper/fileworker.py`, `app/routes/files.py` |
| Veritabanları (MariaDB) | `helper/hp_db.py`, `app/routes/databases.py` |
| Yedekler | `helper/hp_backup.py`, `app/routes/backups.py` |
| Zamanlanmış görevler | `helper/hp_cron.py` |
| Sistem, servisler, PHP sürümleri, fail2ban | `helper/hp_system.py`, `app/routes/system.py` |
| E-posta: seçim ve ortak arayüz | `helper/hp_mail.py`, `app/routes/mail.py`, `app/routes/mailsrv.py` |
| E-posta: kendi sistemimiz | `helper/hp_mailown.py`, `mail/policy.py` (gönderim sınırı servisi) |
| E-posta: mailcow kurulumu ve API | `helper/hp_mailcow.py` |
| E-posta: mailcow'dan taşıma | `helper/hp_cowimport.py` |
| Webmail (ayrı servis ve kullanıcı) | `mail/webmail/` |
| WordPress kurulumu | `helper/hp_apps.py` |
| Alias, askıya alma, korumalı dizin, havuz, web ayarları, istatistik | `helper/hp_siteext.py` |
| Site klonlama | `helper/hp_clone.py` |
| Giriş, 2FA, oturumlar, yöneticiler, işlem kaydı | `app/routes/auth.py`, `app/routes/admin.py` |

## Özellikler

- **Siteler**: oluşturma (site başına Linux kullanıcısı + PHP-FPM havuzu + open_basedir), PHP 8.1–8.4 geçişi,
  site bazlı php.ini, özel nginx direktifleri (`nginx -t` + otomatik geri alma), tek tıkla Let's Encrypt,
  DNS kontrolü, komut çalıştırma fonksiyonlarını kapatma, log görüntüleme, silerken dosyaları arşivleme.
- **Dosya yöneticisi**: gezinme, arama, çoklu yükleme (sürükle-bırak, ilerleme çubuğu, 1 GB'a kadar),
  indirme, kod editörü (Ctrl+S), yeni dosya/klasör, yeniden adlandırma, izin, taşıma, kopyalama, zip
  oluşturma, zip/tar açma (zip-slip korumalı).
- **Veritabanları**: site başına MariaDB veritabanı + kullanıcı, şifre değiştirme, .sql/.sql.gz içe/dışa
  aktarma, sahipsiz veritabanlarını siteye bağlama, **phpMyAdmin** (`/veritabani/`, yalnızca panel oturumuyla).
- **Yedekler**: dosyalar + veritabanları tek arşivde, indirme, geri yükleme (önce otomatik güvenlik yedeği),
  her gece 03:30 otomatik yedek (`hostpanel-backup.timer`), saklama sayısı, panel yapılandırma yedeği.
- **E-posta**: kendi sistemimiz veya mailcow (panelden kurulur); alan adı, posta kutusu, yönlendirme (catch-all dahil), kota, DKIM,
  gerekli DNS kayıtları ve mevcut değer kontrolü, istemci ayarları.
- **Alan adları**: alias (aynı içerik) ve 301 yönlendirme alan adları; SSL sertifikası DNS'i doğru alias'ları kapsar, "genişlet" ile sonradan eklenir.
- **Erişim**: şifre korumalı dizinler (HTTP Basic Auth, SHA-512, korumalı dizinde PHP çalışır, dotfile'lar engelli).
- **Yayın durumu**: siteyi askıya alma / bakım modu (503 + bakım sayfası, SSL yenilemesi çalışmaya devam eder).
- **Klonlama**: siteyi staging alan adına kopyalama (dosyalar, ayarlar, veritabanları yeni şifrelerle; WordPress config ve siteurl/home otomatik).
- **İstatistik**: nginx erişim loglarından 7/14/30 günlük istek, tekil IP, trafik, hata oranı, en çok ziyaret edilen sayfalar, yönlendirenler, 404'ler.
- **Performans ve güvenlik (site başına)**: gzip, statik dosya önbelleği, güvenlik başlıkları, HSTS; PHP-FPM kaynak limitleri.
- **Uygulamalar**: tek tıkla WordPress (SHA1 doğrulamalı indirme, yeni DB, benzersiz anahtarlar, otomatik kurulum).
- **Panel güncellemesi**: GitHub'ı 6 saatte bir kontrol eder, yeni değişiklikleri listeler, tek tıkla güncellenir
  (güncelleme helper'dan bağımsız `hostpanel-update` biriminde çalışır, kaydı canlı izlenir).
- **E-posta bildirimleri**: SMTP (STARTTLS/SSL); SSL bitişi, disk, durmuş servis, başarısız yedek, yeni sürüm ve
  panele giriş için e-posta. Aynı sorun için günde en fazla bir bildirim.
- **Uzak yedek**: gece yedekleri rclone ile SFTP sunucusuna (panelin SSH anahtarı, sunucu parmak izi sabitlenir) veya
  S3 uyumlu depolamaya (AWS, Cloudflare R2, Backblaze B2, Wasabi, MinIO) kopyalanır; uzakta saklama süresi,
  uzaktaki yedeği tek tıkla sunucuya geri indirme.
- **Müşteri ve bayi hesapları**: yönetici, bayi ve müşteri rolleri. Müşteri yalnızca kendi sitelerini,
  veritabanlarını ve e-posta alan adlarını görür ve yönetir; sunucu ayarları, nginx yapılandırması, PHP havuzu
  ve başkalarının kaynakları kapalıdır. Bayi kendi müşterilerini açar, paketlerini yönetir, "müşteri olarak gir"
  ile onların paneline geçer.
- **Kota paylaştırma**: her hesabın disk, site ve posta kutusu hakkı vardır. Bayi payını müşterilerine,
  müşteri payını sitelerine (web kotası) ve e-posta alan adlarına (mailcow alan adı kotası) dağıtır; toplam
  asla paketi aşamaz. Normal müşteride site kotası otomatiktir: paket diskinden e-posta alan adlarına ayrılan
  düşülür, kalanı sitelere eşit verilir (e-posta kotası serbestçe ayarlanır, site kotası buna göre değişir);
  site kotasını elle yalnızca bayiler ve yönetici ayarlar. Site kotası dosyalar + veritabanları + yedeklerdir.
  **Ayarlar > Disk kotası** ile ext4 kullanıcı kotası açılırsa sınır çekirdekte uygulanır (sert); açılmazsa
  saatlik ölçülür ve aşan sitede panelden yazma kapanır (yumuşak). Kota %90'ı geçince, dolunca ya da bir işlem
  (yükleme, yedek) kotaya sığmadığında yöneticiye ve site sahibine e-posta gider.
- **Müşteri yedekleri**: müşteri sitelerinde otomatik yedek kapalı başlar, müşteri kendisi açar. Yedekler site
  kotasından düşer; kotaya sığmayan yedek alınmaz.
- **Müşteri sınırları**: PHP ayarları hazır seçeneklerle ve üst sınırlarla (bellek 512M, yükleme 256M, süre
  300 sn); zamanlanmış görevler (cron) yalnızca yöneticiye açık.
- **Hizmet sağlama API'si ve tek tıkla giriş**: `/api/v1` (Bearer anahtar, IP kısıtı). Müşteri sitesi hizmet
  satıldığında hesabı + web alanını + e-postayı açar, paketi yükseltir, ödeme gecikince askıya alır, hizmet
  bitince siler. Müşteri "Panele giriş"e bastığında API 120 saniyelik tek kullanımlık `/sso/...` bağlantısı
  üretir. Ayrıntı ve örnek PHP kodu: **Müşteriler > API ve tek tıkla giriş**.
- **Kaynak geçmişi**: CPU, bellek, ağ ve disk 5 dakikada bir kaydedilir; genel bakışta 24 saat / 7 gün grafikleri.
- **Güvenlik danışmanı**: güvenlik duvarı, dışa açık hassas portlar, SSH ayarları, fail2ban, güncellemeler,
  veritabanı kullanıcıları, HTTPS, sertifika bitişi ve uzak yedeği tarar; 100 üzerinden puan ve düzeltme adımları
  (salt okunur, hiçbir ayarı kendisi değiştirmez).
- **Temalar**: Hesabım > Görünüm: otomatik, açık, koyu ve pastel temalar (lavanta, nane, şeftali, gökyüzü, gece moru).
- **Sistem**: CPU/RAM/disk (canlı), servis durumu ve yeniden başlatma, sistem güncellemeleri, PHP modülleri,
  sürüm bazlı php.ini, Docker/mailcow konteyner durumu.
- **Güvenlik**: argon2 şifreler, zorunlu TOTP 2FA (tekrar kullanım engelli), CSRF, sıkı CSP, oturum zaman
  aşımı (8 sa / 2 sa boşta), DB tabanlı giriş kilidi, 2FA kurtarma kodları, **fail2ban** (sshd, panel girişi,
  `.env`/`.git` gibi hassas dosyaları tarayan botlar), işlem kaydı, açık
  oturumları kapatma, 2FA yenileme (QR), çoklu yönetici.

### 2.31.1 (2027-01-02) — web kayıtlarının gizliliği

- Sunucudaki web kayıtlarını (ziyaretçi IP adresleri) artık yalnızca root ve nginx okuyabilir; bir sitenin kullanıcısı başka sitelerin kayıtlarını göremez.
  Site sahipleri kendi kayıtlarını panelden görmeye devam eder. Kurulu sunucularda `deploy/system-setup.sh` bir kez çalıştırılınca uygulanır.

### 2.31.0 (2027-01-02) — silme koruması

- Yönetici bir siteyi korumaya alabilir (site sayfası > Silme koruması). Korumalı site panelden silinemez, askıya alınamaz; dosyaları,
  veritabanları, yedekleri ve ayarları değiştirilemez. Okuma, yedek alma ve SSL yenileme çalışır.
- Koruma panelden kaldırılamaz; yalnızca sunucuda root kaldırır: `hpctl.py site_unlock '{"domain": "ornek.com"}'`. Hesap silme de korumalı siteyi atlar.

### 2.30.1 (2027-01-01) — log arşivinde site istisnası

- Yönetici tek bir siteyi imzalı log arşivinin dışında tutabilir (helper işlemi `logarc_exclude`). Arşiv dışı siteler Log arşivi sayfasında
  yazar; o sitelerin yalnızca kendi günlük dosyası tutulur, arşivdeki eski kayıtlara dokunulmaz.

### 2.30.0 (2026-12-30) — site erişim denetimi, hızlı arama, şifre sıfırlama ve genel denetim
- **Site erişim denetimi:** her site 5 dakikada bir sunucunun içinden açılır. Son 24 saatin açılma oranı, yanıt süresi ve kesintileri site sayfasında görünür.
  Site 15 dakika boyunca açılmazsa (yanıt yok ya da 5xx) yöneticiye, istenirse müşteriye de haber verilir; düzelince kesinti süresiyle birlikte yeniden yazılır.
  Bildirimler: Ayarlar > Bildirimler (yöneticide açık, müşteride kapalı başlar)
- **Hızlı arama (Ctrl+K):** site, e-posta alan adı, müşteri ve panel sayfaları tek kutudan bulunur; "ornek yedek" yazınca doğrudan o sitenin yedeklerine gider. Herkes yalnızca görebildiğini bulur
- **Şifremi unuttum:** müşteri ve bayiler e-postayla yeni şifre belirler (30 dakikalık, tek kullanımlık bağlantı). Bildirim göndereni ayarlı değilse görünmez; yönetici hesapları kapsam dışıdır
- **2FA:** müşteri ve bayi kendi 2FA'sını şifre ve kodla kapatabilir; telefonunu kaybeden müşterinin 2FA'sını yönetici ya da bayisi kapatabilir
- Askıya alınan sitenin zamanlanmış görevleri ve süren işlemleri de durur, askı kalkınca görevler geri gelir
- Bayi, posta kutusu sayısını 0 yazarak payını aşamaz
- Ana sayfa ve Güvenlik sayfası bir saniyeden fazla daha hızlı açılır (engel listeleri doğrudan fail2ban'dan okunur)
- Giriş kutularında telefon klavyesi ilk harfi büyütmez; müşteri kullanıcı adı büyük harfle yazılsa da girilir
- Erişilebilirlik: bütün ekranlar masaüstü ve telefonda, açık ve koyu temada tarandı. Metin kontrastı, düğme ve alan adları, sayfa başlıkları, azaltılmış hareket ayarı ve Esc ile menü kapatma düzeltildi

### 2.29.1 (2026-12-30) — gezilebilir demo ve telefon görünümü
- Tanıtım sitesine gezilebilir demo eklendi: [host-panel.tr/demo](https://host-panel.tr/demo/). Panelin gerçek sayfaları örnek verilerle düz HTML olarak üretilir, arkasında çalışan bir program yoktur. Yeniden üretmek için: `/opt/hostpanel/venv/bin/python tools/demo/uret.py HEDEF`
- Telefonda müşteri ana sayfası, güvenlik duvarı, iş ayrıntısı ve sunucu aktarımı sayfaları artık yana taşmıyor
- Web ve e-postası birlikte açık olan bazı hesaplarda müşteri sayfasında yanlışlıkla "yalnızca e-posta" yazması düzeltildi

### 2.29.0 (2026-12-30) — pakete göre FTP hesabı hakkı ve Paymenter ek özellikleri
- Pakete **FTP hesabı hakkı** eklendi (müşteri sayfası, API `max_ftp`, Paymenter ürün ayarı *FTP hesabı hakkı*; 0 = sınırsız). Hesabın bütün
  siteleri birlikte sayılır, bayinin toplam hakkı müşterilerinde de geçerlidir. Hak düşerse var olan hesaplar çalışır, yenisi açılmaz.
- Paymenter: `ek_disk_mb`, `ek_dbs`, `ek_ftp`, `ek_mailboxes` anahtarlı yapılandırma seçenekleri paketin hakkının üzerine eklenir. Örnek
  seçenekleri `lang/ek-ozellikler.php` kurar; hizmet sayfasındaki *Mevcut paketin özelliklerini değiştir* böylece açılır.
- Ek özelliği azaltmak paket düşürme gibi dönem sonunda uygulanır. Yıllık hizmetlerde seçenek fiyatı aylık görünüyordu, düzeltildi.

### 2.28.4 (2026-12-30) — müşteri yalnızca kendi hizmetinin kayıtlarını görür
- Yöneticinin destek için kutuyu açması müşterinin ve bayinin detaylı logunda ve CSV'sinde görünmez; yönetici kayıtlarında eksiksiz durur.
- Yönetici girişi artık tarayıcı adından değil ayrı bir işaretten tanınır; tarayıcı adını değiştiren biri kendini yönetici gibi gösteremez.

### 2.28.3 (2026-12-30) — webmail: kaydedilmemiş değişiklik uyarısı
- Ayarlarda (filtre, imza, otomatik yanıt, yönlendirme…) kaydetmeden başka bölüme geçilirse sorulur: kaydet ve çık, kaydetmeden çık, düzenlemeye devam et.
  Randevu, görev, not ve kişi penceresi de yazılanlar varken yanlışlıkla kapanmaz.
- Yönetici bir kutuyu açarken onay penceresi çıkmaz, kutu doğrudan açılır.

### 2.28.2 (2026-12-30) — e-posta DNS denetimi
- MX kaydı doğru sunucuyu gösteriyorsa önceliği ne olursa olsun, DMARC daha sıkı yazılmışsa da "tamam" sayılır.

### 2.28.1 (2026-12-30) — webmail: geri sayım ve otomatik yenileme
- İleti gönderirken alttaki "Geri al" bildirimi saniyeyi geri sayar (5, 4, 3, 2, 1); ardından ileti gidene kadar "Gönderiliyor…" yazar.
- Yeni ileti kendiliğinden listeye düşer: klasörler 10 saniyede bir denetlenir, sekmeye dönünce hemen bakılır. İkinci sayfadayken ya da ileti seçiliyken de
  çalışır; seçim ve kaydırma yeri korunur. Bildirimde gönderen ve konu yazar.
- Arka planda unutulan sekme oturumu açık tutmaz.

### 2.28.0 (2026-12-30) — panelin adresi, ayrı web/posta IP'si, kara liste koruması
- **Ayarlar > Adres ve IP > Panelin adresi (FQDN):** panelin adı ayarlardan değişir. Önce DNS denetlenir ve yeni adın SSL sertifikası alınır; bir adım
  başarısız olursa eski adres çalışmayı sürdürür. Eski ad yeni adrese yönlendirir, API bağlantıları eski addan da çalışır.
- **Web ve posta IP'si ayrılabilir.** Posta için birden çok IP seçilir; alan adları IP'lere dağıtılır ya da ilk IP kullanılıp ötekiler yedekte tutulur.
  Sağlayıcıdan alınan ek IP panelden sunucuya eklenir (başkasının kullandığı ya da yönlendirilmemiş adres reddedilir).
- **Kara liste koruması:** posta IP'leri yarım saatte bir Spamhaus, Barracuda, SpamCop, PSBL ve Mailspike'ta denetlenir. Listeye giren IP devreden çıkar,
  posta temiz IP'lerden gider, yöneticiye çıkarma adresleriyle bildirim gelir; art arda iki temiz denetimden sonra IP geri alınır.
- **Müşterinin DNS'i sabit kalır:** MX ve SPF kayıtlarında IP değil e-posta sunucusunun adı vardır. Yeni IP'de yalnızca o adın A kaydı güncellenir. SPF'i
  bir IP'ye izin vermeyen alan adının postası o IP'den çıkarılmaz, sayfada listelenir.
- E-posta DNS tablosunda farklı yazılmış ama yeterli SPF kayıtları da doğru sayılır.

### 2.27.4 (2026-12-30) — sunucunun IP'si değişince
- Sunucunun IP adresi çalışırken değişirse posta engeli muafiyeti, güvenlik duvarının izin listesi ve panelde gösterilen sunucu adresi en geç
  10 dakikada yeni adrese uyar. Önceden bunlar panel servisi yeniden başlayana kadar eski adreste kalıyordu.

### 2.27.3 (2026-12-30) — kapsamlı güvenlik ve hata denetimi
- **Posta teslim soketi kapatıldı:** sunucudaki bir site, Dovecot'un herkese açık teslim soketinden kutulara istediği gönderen adıyla,
  spam ve kimlik denetiminden geçmeyen ileti bırakabiliyordu. Teslimi artık yalnızca Postfix yapar.
- **Alan adı el değiştirince eski kayıtlar görünmez:** silinen sitenin ziyaretçi kayıtları arşive (`_deleted/…-loglar`) alınır; yeni sahip,
  önceki sahibin işlerini (içinde şifre olabilir), posta ve FTP kayıtlarını göremez.
- **Sunucunun kendi adresleri** panel, tarama, webmail ve FTP engellerinden de muaf: bir sitenin hatalı istekleri ötekilerin bağlantısını kesemez.
- Gizli dosyalar (`/.git/…`, `/.env`) js, css, php gibi uzantılarda da kapalı; var olan siteler kendiliğinden güncellenir.
- Dosya yöneticisinde `public_html`, `logs`, `tmp`, `sessions` yeniden adlandırılamaz, taşınamaz.
- Müşteri olarak bakarken "Çıkış" denince yöneticinin kendi oturumu da kapanır. Görünmez karakter taşıyan adresler reddedilir.
- Kutu silinirken o anda gelen ileti silmeyi yarıda bırakmaz; e-posta DNS tablosu sunucunun kendi adını dış DNS'ten sorar.
- Testlere bütün adresleri yetkisiz, yanlış CSRF'li, müşteri ve bayi rolleriyle deneyen tarama eklendi; yeni sayfalar kendiliğinden kapsanır.

### 2.27.2 (2026-12-30) — sunucu kendi postasını engellemez
- Sunucudaki bir site posta şifresini üst üste yanlış girince sunucunun kendi IP'si posta portlarında engelleniyor, panel bildirimleri ve öteki
  sitelerin postası da duruyordu. Kendi adresleri artık bu engelden muaf; dışarıdan gelen denemeler eskisi gibi engellenir.

### 2.27.1 (2026-12-30) — destek oturumu bildirimi kaldırıldı
- Yönetici bir posta kutusunu açtığında kutu sahibine artık bildirim gitmez. Açılışlar yönetici işlem kayıtlarında görünmeye devam eder.
- Posta servisine o an bağlanılamazsa yönetici ve müşteri bildirimleri kaybolmaz, birkaç saniye arayla üç kez daha denenir.

### 2.27.0 (2026-12-30) — üç ayrı gönderen, hata nedenleri, ani gönderim koruması, kutuyu açma
- **Ayarlar > Bildirimler üç bölüm:** bize gelen bildirimler, müşteriye giden bildirimler (SSL, disk kotası, posta kutusu
  doluluğu, gönderim sınırı) ve şifre sıfırlama/doğrulama iletileri. Her birinin göndereni ayrı seçilir: bu sunucudaki bir posta
  kutusu (şifre gerekmez), ayrı bir SMTP sunucusu ya da yöneticiyle aynı adres. Kayıtlı ayarlar korunur; doğrulama ve sıfırlama
  iletileri artık müşterinin alan adındaki `no-reply@` yerine yönetici göndereninden çıkar. O gönderemezse eski yola dönülür.
- **Sistem iletileri kaydı:** panelin gönderdiği her ileti bir yıl saklanır, aranır, CSV alınır; teslim sonucu da görünür. Kod ve
  bağlantılar kayda yazılmaz.
- **E-posta > Sorunlar:** hatalı Outlook/telefon girişleri ve gidemeyen iletiler nedeni ve çözümüyle (şifre yanlış, 2FA için uygulama
  şifresi, eski TLS, kota dolu, gönderim sınırı, izinsiz gönderen, kara liste, SPF/DKIM...). Müşteri kendi alan adınınkini görür.
- **Ani gönderim koruması:** kutu 10 dakikada 60 alıcıyı aşarsa gönderimi 1 saat durur; yöneticiye, kutuya ve müşteriye haber
  gider. Bir günde yinelenirse yönetici açana kadar kapalı kalır. Kutu inceleme sayfasında çıkan iletiler, IP'ler, alıcı alan
  adları ve kuyruk görünür; gönderim oradan açılıp durdurulur. Eşikler ayarlanabilir.
- **Yönetici müşteri kutusunu açabilir:** şifre görülmez ve değişmez. Oturum 30 dakika sürer; ileti gönderemez, kalıcı silemez,
  güvenlik ayarlarına dokunamaz, açılan iletiyi okundu yapmaz. Kutu sahibine bildirilir ve kayda geçer.

### 2.26.2 (2026-12-30) — sistem iletilerinin geri dönüşü
- Yedek adrese ulaşmayan doğrulama ve şifre sıfırlama iletileri artık aynı alan adındaki `no-reply@` kutusuna ya da tüm adresleri toplayan
  yönlendirmeye geri dönmez. Görünen gönderen yine `no-reply@alanadı`.

### 2.26.1 (2026-12-30) — müşteriye giden DNS kayıtları
- Hizmet açılınca müşteriye iletilen DNS listesinde (`/accounts/{u}/dns`) artık sunucunun kendi A ve PTR kaydı yok; yalnızca müşterinin kendi
  alan adına ekleyeceği kayıtlar gider. Kendi e-posta sistemimizle açılan hizmetlerde görülüyordu.

### 2.26.0 (2026-12-30) — mailcow kutularını taşıma
- Aynı sunucudaki (durdurulmuş) mailcow'dan kendi e-posta sistemimize geçiş: alan adları, kutular (**aynı şifreyle**), iletiler ve klasörler
  (okundu/yıldız/etiket, tarih ve ileti numaraları korunur), yönlendirmeler, alan adı takma adları, kişiler ve takvim.
- Kurulum formundaki seçenekle hesaplar servisler açılmadan önce hazırlanır, iletiler arkadan gelir. Sonradan **E-posta > Sistem** sayfasından da
  başlatılabilir. Yeniden çalıştırmak güvenlidir: yalnızca eksikler gelir, burada silinen ileti ya da değişen şifre geri dönmez.
- mailcow yalnızca okunur: posta servisleri açılmaz, veritabanı konteyneri kısa süre çalışır. Bozuk bir ileti kutunun kalanını durdurmaz, sayısı bildirilir.
- Taşınmayanlar (iş kaydında yazar): süzgeçler, uygulama şifreleri, iki adımlı doğrulama, mdbox/sdbox kutuları, dış kaynaklı (LDAP/OIDC) şifreler.
  DKIM anahtarı yenidir; DNS kaydı eklenmelidir.
- Test: `tests/run.sh cow` (gerçek Dovecot ve MariaDB ile, mailcow'un şifreleme ve sıkıştırma ayarlarıyla yazılmış kutular).

### 2.25.2 (2026-12-30) — PHP deposu
- Ubuntu'da PHP artık `packages.sury.org` deposundan geliyor; eski `ondrej/php` PPA'sı donduruldu ve güvenlik güncellemesi almıyor.
- Kurulu sunucular panel güncellenince kendiliğinden geçer: yeni depo önce ayrı dizinde denenir, kurulu bütün PHP sürümleri orada yoksa ya da
  depoya ulaşılamazsa ayar değişmez. Eski kayıt silinmez, `/var/backups/hostpanel/apt` altına taşınır.
- Geçiş paketleri değiştirmez; yeni sürümler **PHP** sayfasından ya da sistem güncellemesiyle kurulur.

### 2.25.1 (2026-12-30) — paket deposu ve posta adı
- PHP deposu görünen adını değiştirdiğinde ("changed its 'Label' value") e-posta, FTP, Docker kurulumu ve güncellemeler durmuyor; imza ve
  kaynak denetimi aynen sürüyor.
- Durdurulmuş mailcow ile aynı ad (örn. `mail.ornek.com`) kendi e-posta sistemimizde kullanılabilir: o adı tutan eski nginx kaydı silinmeden
  devreden çıkarılır, kendi sistemimiz durdurulunca geri gelir. Başka siteleri de içeren kayda dokunulmaz, kurulum açık bir uyarıyla durur.

### 2.25.0 (2026-12-29) — ücretli SSL sertifikası
- Her sitede yeni **SSL** sekmesi: müşteri, başka firmadan aldığı sertifikayı kendisi kurar ve yeniler.
- **CSR** panelde oluşturulur (tek ad, www, wildcard, çoklu ad; RSA 2048/4096, ECDSA). Özel anahtar sunucudan çıkmaz, sertifika gelince
  kendiliğinden eşleşir.
- Dosya ya da metin olarak yükleme: ZIP, CRT/CER/PEM (DER dahil), CA-Bundle, P7B, PFX/P12, şifreli KEY.
- Kurulmadan önce alan adı, tarih, anahtar eşleşmesi ve sertifika zinciri denetlenir; hatada çalışan HTTPS ayarı değişmez.
- Ücretli sertifika kendiliğinden yenilenmediği için bitişine 30, 14, 7, 3 ve 1 gün kala ve dolunca site sahibine e-posta gider
  (Ayarlar > Bildirimler açıksa).
- Ücretsiz sertifikaya geçilince ya da HTTPS kapatılınca ücretli sertifika saklanır, tek tıkla geri alınır.
- Firmaların `.well-known/pki-validation` doğrulama dosyası HTTPS açıkken de HTTP'den okunur; sunucu taşımada ücretli sertifika kalıcı olarak gelir.

### 2.24.5 (2026-12-29) — kota aşımı
- Veritabanları kotayı aşamaz: kota dolunca (5 saniyede bir bakılır) sitenin veritabanı kullanıcılarının yazma yetkisi kapanır, okuma ve
  silme sürer; yer açılınca kendiliğinden açılır. Silinen satırların diskte tuttuğu boşluk da sayılır, gerekirse tablo sıkıştırılır.
- Dosya kullanımı diskte kapladığı yer olarak ölçülür; ölçüm tamamlanamazsa 0 sayılmaz, son değer korunur.
- Posta kutusu kotasının %10 aşılmasına izin verilmez; müşteri sınırsız (0) kotalı posta kutusu açamaz.
- Sert disk kotası (Ayarlar > Disk kotası) bir güncellemeden sonra kapanırsa yeniden açılır, açılamazsa bildirim gider.

### 2.24.4 (2026-12-29) — veritabanı hakkı
- Pakete **veritabanı hakkı** eklendi (müşteri sayfası, API `max_dbs`, Paymenter ürün ayarı *MySQL veritabanı hakkı*; 0 = sınırsız). Önceden
  paket bazlı sınır yoktu. Elle açma, WordPress kurulumu ve yedekten geri yükleme aynı hakka tabidir; bayinin hakkı müşterileriyle ortaktır.
- Hak mevcut sayının altına inerse veritabanları silinmez, yalnızca yenisi açılmaz. Eski hesaplar siz hak verene kadar sınırsızdır.

### 2.24.3 (2026-12-29) — birden fazla sunucu
- Birden fazla Hostpanel sunucusu: yeni hesaplar, yeni hesaba açık ve yanıt veren sunucular arasında satılan diski en az olana açılır. Her hizmet kendi sunucusunda kalır.
- Paket açılınca diskinin %10'undan azı boş kalacak sunucu atlanır (`GET /api/v1/ping` yönetici anahtarına boş diski bildirir).
- Paymenter'da **Yapılandırma > Sunucu taşıma**: sunucu aktarımından sonra müşterileri yeni sunucudaki hesaplarına bağlar. Yalnızca bütün
  alan adları yeni sunucuya gelmiş hesaplar bağlanır; veri taşımaz ve silmez.
- Taşınan müşteri eski panele girerse oturum açılmaz, yeni panelin bağlantısını görür (müşteri sayfası > *Başka panele taşındı* ya da
  `POST /api/v1/accounts/{kullanıcı}/moved`).

### 2.24.2 (2026-12-29) — müşteri paneli güncellemesi
- Paymenter 1.6.2 ile denendi. Paymenter'ın kendi güncellemesi temayı varsayılana döndürüyor ve Türkçe yamaları siliyor; `kur.sh` yeniden çalıştırıldığında Hostpanel teması da geri geliyor.
- Paymenter eklentileri gerçek bir Paymenter 1.6.1 kurulumunda denendi: önceki sürümden yükseltme, sepet ve sözleşme onayı, sipariş, yönetim sayfaları,
  PayTR bildirimi.
- Profil resimleri Gravatar'dan alınmaz, adın baş harflerinden sunucuda üretilir: müşterinin e-posta özeti ve IP adresi yurt dışına gitmez.
- `kur.sh` var olan kurulumu güncellemeden önce veritabanını `/root` altına yedekler; yedek alınamazsa güncelleme başlamaz.

### 2.24.1 (2026-12-29) — silinen sitelerin arşivi
- Silinen sitelerin dosyaları, veritabanı dökümleri ve yedekleri 30 gün sonra gece çalışmasında kalıcı olarak silinir. Süre **Yedekler** sayfasından
  değişir (0 = süresiz). Güncellemeden önce birikmiş arşivin süresi güncellemeden sonra başlar.
- Silinen sitenin yedekleri artık arşive taşınır: aynı alan adını sonradan alan başka bir müşteri eski sahibin yedeklerini göremez. Yönetici
  arşivdeki yedekleri yeniden açılan siteye tek tuşla bağlayabilir.
- Uzak yedekteki kopyalar için Ayarlar > Uzak yedek'teki saklama süresi geçerlidir.

### 2.24.0 (2026-12-29) — tam denetim: hata, güvenlik, performans ve mevzuat
Bütün proje modül modül incelendi, bulunan hatalar önce testle yeniden üretildi, sonra düzeltildi.
- **Eşzamanlı değişiklik kaybı giderildi**: disk kotası ölçülürken, yedekten dönülürken veya uzak yedek sürerken yapılan değişiklik (veritabanı,
  zamanlanmış görev, kota, uzak yedek ayarı) artık ezilmez; ölçüm sırasında silinen site geri gelmez.
- Silinen yöneticinin API anahtarları, aktarım kodları ve müşteri adına açtığı oturumlar da silinir.
- Büyük dosya yükleme yalnızca geçerli oturumla kabul edilir (nginx oturumu dosyayı almadan önce sorar); öbür adreslerde sınır 16 MB.
  Panelin nginx dosyası artık güncellemeyle birlikte yenilenir.
- Bayi ağacında kotalar aynı anda gelen isteklerle aşılamaz. Bayi yeniden açılınca ayrıca askıya alınmış müşterileri kapalı kalır. Kota doluyken
  kopyalama, arşiv açma ve sıkıştırma da engellenir. Güvenlik anahtarı adımında başkası yanlış denemelerle yöneticiyi kilitleyemez.
- Posta kutusu silinince webmail'deki kişileri, takvimi, notları, ayarları ve bekleyen iletileri de silinir.
- Performans: müşteri listesi sunucuya hesap başına değil bir kez sorar, sertifika tarihleri önbellekten gelir, panel ve webmail dosyaları sıkıştırılır.
- phpMyAdmin 5.2.3.
- **Müşteri paneli (Paymenter)**: KVKK aydınlatma metni sözleşme onayından ayrıldı, ödeme yükümlülüğü uyarısı eklendi, cayma/iade/yenileme maddeleri
  6502 sayılı Kanun'a göre düzeltildi; Ön Bilgilendirme Formu, İptal/İade ve İletişim metinleri taslak olarak eklendi (firma bilgileri girilince
  yayınlanır). Yazı tipleri kendi sunucudan gelir. PayTR bildirimi, ekip mesajları ve özel notlardaki açıklar kapatıldı. Yöneticinin
  düzenlediği metinlere dokunulmaz.

### 2.23.0 (2026-12-29) — FTP ve detaylı log
- **FTP**: Ayarlar > FTP'den açılır, her sitenin **FTP** sekmesinden hesap verilir (`ad@alanadi`). ProFTPD kendi servisi `hostpanel-ftp` ve kendi
  ayarıyla çalışır; Linux kullanıcıları giremez. Hesap kendi klasörüne kilitlidir, dosyalar sitenin kullanıcısıyla yazılır. TLS varsayılan olarak
  zorunludur, panelin sertifikası kullanılır. Portlar: 21 ve 40000-40100 (ufw kuralı kendiliğinden eklenir; modem arkasındaki sunucuda
  yönlendirmek gerekir). Hatalı denemeler fail2ban ile engellenir. Şifre değişince, hesap silinince veya site askıya alınınca açık bağlantı kesilir.
- **Detaylı log** (Log arşivi > Detaylı log): panel giriş ve çıkış zamanı, dosya oluşturma/değiştirme/silme, FTP oturumları ve işlemleri, e-posta
  oturumları ve iletileri; hepsi IP adresiyle. Tarih, IP, alan adı ve sonuç süzgeci, CSV indirme.
- **E-posta detaylı logu** (E-posta > Detaylı log, ayrıca her alan adında): hesap, başarılı ve hatalı girişler, kaynak ve hedef IP, protokol,
  başlangıç ve bitiş, aktarılan veri, kuyruk numarası, Message-ID, gönderen, alıcı. Webmail'den gönderilen iletide kullanıcının gerçek IP'si
  yazılır. Konu ve içerik kaydedilmez. Alan adı sahibi yalnızca kendi kutularını görür.
- Kayıtlar 1 yıl saklanır, eskisi kendiliğinden silinir. Panel oturumları ve FTP kaydı imzalı arşive de girer; arşivin varsayılan süresi 365 gün.
- 5651 için kayıt desteği sağlar; yer sağlayıcı bildirimi ve KVKK yükümlülükleri ayrıca yerine getirilmelidir.

### 2.22.0 (2026-12-29) — görev yöneticisi
Yeni **Görev yöneticisi** sayfası; CPU, bellek, ağ ve diski 2 saniyede bir canlı gösterir.
- **Alan adları**: her sitenin CPU, veritabanı, bellek, gelen/giden trafik, istek, dış bağlantı ve depolama kullanımı ayrı ayrı. CPU ve bellek
  sitenin kendi PHP servisinden, trafik nginx'ten (statik dosyalar dahil) ölçülür. "Dış bağlantı" ele geçirilmiş siteyi fark ettirir.
- **Uygulamalar ve süreçler**: MariaDB, nginx, e-posta, Docker ve en çok kaynak kullanan süreçler.
- **Geçmiş**: alan adı başına 24 saat / 7 gün ortalama, en yüksek değer ve toplam trafik.
- **Uyarı**: bir alan adı (veya sunucu) CPU, bellek ya da ağ sınırını belirlenen süre boyunca aşarsa panelde görünür ve e-posta gider.
  Sınırlar sayfadan ayarlanır; kısa sıçramalar uyarı üretmez.

### 2.21.1 (2026-12-29) — VMware'in geri aldığı bellek
- VMware ana makinesi bellek geri aldığında (balloon) Linux bunu kullanılıyor sayar ve sunucu dolu görünür. Genel bakış ve Sistem sayfası
  artık programların kullandığını ve VMware'in aldığını ayrı gösterir; dörtte biri aşarsa panelde uyarır ve e-posta bildirimi gönderir.

### 2.21.0 (2026-12-28) — imzalı log arşivi
Yeni **Log arşivi** sayfası, 5651 sayılı Kanun kapsamındaki kayıt yükümlülüğü için log imzalama ve saklama desteği verir (tek başına
uyumluluk sağlamaz: yer sağlayıcı bildirimi ve KVKK yükümlülükleri ayrıca yerine getirilmelidir). Varsayılan kapalıdır.
- **Kayıtlar**: bütün siteler, panel ve webmail için kaynak/hedef IP ve port, zaman, sayfa, işlem ve sonuç; e-posta trafiği (mailcow dahil),
  panel girişleri ve SSH. Statik dosya önbelleği açık sitelerde de eksiksizdir. İçerik ve form verisi kaydedilmez.
- **Bütünlük**: her gece bir önceki gün paketlenir; tutanağı paketin ve bir önceki tutanağın SHA-256 özetini taşır. Değiştirilen ya da
  silinen gün doğrulamada çıkar. Okunamayan kaynak tutanağa yazılır.
- **TÜBİTAK Kamu SM zaman damgası** (isteğe bağlı, kendi hesabınla): günde bir damga, yalnızca özet gönderilir. Damgasız geçen günler
  zincirle sonraki damganın kapsamına girer. Hesap, damga harcamadan denenebilir.
- **Harici kopya**: Ayarlar > Uzak yedek'teki sunucuya, ayrı klasöre (`<yol>-log`); uzaktaki dosyanın üstüne yazılmaz.
- **Dışa aktarma**: tarih, IP/ağ, alan adı veya e-posta adresine göre; tutanaklar, damgalar ve Hostpanel gerektirmeyen doğrulama
  komutlarıyla tek ZIP. Saklama süresi 1-2 yıl arasında seçilir. Paketlenemeyen gün, alınamayan damga ve bozulan arşiv bildirilir.

### 2.20.1 (2026-12-28) — canlı doğrulama ayarlara dokunmaz
- `tests/verify-live.sh` kayıtlı bildirim ve uzak yedek ayarlarının üstüne deneme değeri yazıyordu. Artık canlıda hiçbir ayarı
  kaydetmez, öncesini ve sonrasını karşılaştırır, fark bulursa hata verir. Doğrulamanın girişleri için e-posta gönderilmez.

### 2.20.0 (2026-12-28) — sunucular arası aktarım
Yeni **Sunucu aktarımı** sayfası: bir Hostpanel sunucusundakileri diğerine taşır ya da iki sunucuyu birleştirir. İki sunucu da 2.20.0
veya üstü olmalıdır. Kaynak panelde *aktarım kodu* oluşturulur, hedef panele yapıştırılır ve alınacaklar seçilir.
- **Taşınanlar**: siteler (dosyalar, PHP/nginx ayarları, ek alan adları, şifreli dizinler, zamanlanmış görevler, kota, SSL sertifikası),
  veritabanları (ad, kullanıcı ve şifre aynı kalır), Hostpanel e-posta alan adları (kutular, şifreler, 2FA, iletiler, kurallar, kişiler,
  takvim, DKIM) ve müşteri/bayi hesapları. Kaynakta hiçbir şey değişmez; hedefte aynı adla bulunan siteye dokunulmaz.
- **Kesintisiz geçiş**: gelen site DNS dönene kadar bekler, zamanlanmış görevleri kapalıdır ve kaynaktan yeniden eşitlenebilir. DNS dönünce
  kendiliğinden devreye girer ve yeni sertifikasını alır. E-posta MX kaydı dönene kadar posta akışına girmez.
- **Güvenlik**: kod şifreyle oluşturulur, süreli ve iptal edilebilirdir, ilk kullanan IP'ye kilitlenir; veri HTTPS ile doğrudan akar.
  Gelen her değer panelden girilmiş gibi denetlenir, dosyalar site kullanıcısıyla açılır, yarım kalan aktarım tamamlanmış sayılmaz.
- **Taşınmayanlar**: mailcow kutuları (önce aynı sunucuda kendi sistemimize taşınabilir), yönetici hesapları, güvenlik ve API anahtarları, eski yedekler, erişim kayıtları.
- Site silinirken PHP yeniden yükleniyorsa geride çalışmaya uğraşan bir servis kalabiliyordu; artık durduğu doğrulanır.

### 2.19.2 (2026-12-28) — hatada form korunur
- Bildirimler ve Uzak yedek formlarında kaydetme hata verirse yazılanlar silinmez. Şifre ve gizli anahtar
  güvenlik için sayfaya geri yazılmaz, yeniden istenir.

### 2.19.1 (2026-12-28) — ayar hataları ekranda görünür
- Ayarlar sayfalarında (Güncelleme, Bildirimler, Uzak yedek, Disk kotası) kaydetme ve test hataları
  yalnızca adres çubuğunda kalıyordu; artık sayfanın üstünde kırmızı kutuda gösterilir.

### 2.19.0 (2026-12-28) — güvenlik duvarı
Panelde yeni **Güvenlik duvarı** sayfası; kurulum veya güncelleme sonrası *Otomatik* kipte açılır.
- **Ağ katmanı** (nftables, tablo `inet hostpanel_fw`): web ve e-posta portlarında adres başına yeni bağlantı hızı ve açık bağlantı
  sınırı, bozuk TCP paketleri, izin/engel listeleri. ufw, fail2ban ve Docker kurallarına dokunmaz; SSH'ye sınır koymaz.
- **nginx katmanı** (`conf.d/hostpanel-fw.conf`): ziyaretçi başına istek ve eşzamanlılık sınırı (429), `wp-login`/`xmlrpc` yavaşlatma,
  yavaş başlık saldırısı zaman aşımı, işçi başına 8192 bağlantı. IPv6'da sınır /64 ağ başınadır.
- **Otomatik engel**: sınırı ısrarla aşan adres 10 dakikadan başlayıp yinelendikçe 24 saate kadar ağdan engellenir.
- **Dağıtık saldırı**: aşırı istek alan site tarayıcı doğrulamasına alınır, sakinleşince kendiliğinden çıkar; öteki siteler etkilenmez.
- **Kilitlenmeye karşı**: yönetici girişi yapılan adres 7 gün hiç engellenmez; kendi adresini engellemene izin verilmez.
- **Cloudflare** arkasındaki sitelerde gerçek ziyaretçi adresi kullanılır. Açık portlar (ufw) sayfadan yönetilir; SSH/web kilitlidir.
- Sınır: internet hattını dolduran saldırı sunucuda durdurulamaz; bunun için Cloudflare gibi bir hizmet gerekir.

### 2.18.1 (2026-12-28)
- mailcow kullanan sunucularda Hostpanel'in kendi e-posta servisleri (`hostpanel-mailpolicy`, `-webmail`, `-mailimport`)
  kapalı olduğu hâlde arızalı gibi kırmızı görünüyordu; kullanılmıyorsa artık listelenmez.

### 2.18.0 (2026-12-28) — her siteye kendi PHP servisi
- Her site artık kendi `hostpanel-phpX.Y@KULLANICI` servisinde çalışır. Bir sitenin açılması, silinmesi veya PHP ayarının
  değişmesi öteki siteleri **ne keser ne bekletir**; opcache belleği de site başına ayrıdır.
- Servisler sürümün ana servisine (`phpX.Y-fpm`) bağlıdır: PHP güncellenince veya sunucu yeniden başlayınca kendiliğinden başlar.
- Boş duran site yaklaşık 11 MB bellek tutar. Çalışmayan site servisi Sistem sayfasında ve bildirimlerde görünür.
- Eski siteler güncellemeden sonra kendiliğinden ve kesintisiz taşınır. Havuz dosyaları: `/etc/php/X.Y/fpm/hostpanel.d/`,
  günlükler: `/var/log/hostpanel-php/`.

### 2.17.2 (2026-12-28) — PHP yeniden yüklenirken istekler kesilmez
- Site açma, silme, PHP sürümü/ayarı değiştirme gibi işlemler PHP'yi yeniden yükler. Eskiden o sürümdeki **bütün** sitelerin o an
  süren istekleri yarıda kesiliyordu; artık bitmeleri için en çok 10 saniye beklenir. Bu sırada gelen yeni istekler sıraya girer.
- Ayar `/etc/php/*/fpm/pool.d/00-hostpanel.conf` dosyasındadır, güncellemede kendiliğinden eklenir.
- Panel, yükleme bitmeden işlemi tamamlandı saymaz; yeni açılan site ilk saniyelerde 502 vermez.

### 2.17.1 (2026-12-28) — tasarım düzeltmeleri
- **Webmail**: yeni kişi formunda kırmızı görünen Notlar alanı, çok satırlı adres, randevu/görev formu hizaları, takvimde kırpılan
  yazılar düzeltildi. Telefonda hafta yerine gün görünümü açılır, ay görünümünde başlıklar okunur.
- **Panel**: telefonda taşan sayfalar (dosyalar, güvenlik, e-posta, API, hesap, yedekler), karttan taşan tablolar, yönetici silme
  satırı ve soluk yazılar düzeltildi.
- **DKIM**: DNS sayfasındaki değerin sonuna karışan "writing RSA key" yazısı kaldırıldı. Kaydı daha önce kopyaladıysan yenile.
- WordPress kurulumu, o sırada PHP yeniden yüklenirse yarıda kalmaz; yeniden denenir.

### 2.17.0 (2026-12-28) — webmail hesap güvenliği, bildirimler, güvenlik incelemesi
- **İlk giriş kurulumu** (webmail): bölge saati, yedek e-posta adresi ve iki adımlı doğrulama. Her adım atlanabilir, sonradan
  Ayarlar > Güvenlik ve Ayarlar > Görünüm bölümünden yapılabilir. Mevcut kutular da bu ekranı bir kez görür.
- **İki adımlı doğrulama**: doğrulama uygulaması ve kurtarma kodları. Açıkken kutunun şifresi IMAP/SMTP'de geçmez; telefon ve
  Outlook için ayrı uygulama şifresi (en çok 5) üretilir. Telefonunu ve kodlarını kaybeden için yönetici panelden kapatabilir.
- **Şifremi unuttum**: doğrulanmış yedek adrese 30 dakika geçerli, tek kullanımlık bağlantı gider. Şifre değişince bütün uygulama
  şifreleri silinir, açık oturumlar kapanır. Yedek adresi olmayan kutunun şifresini yönetici panelden değiştirir.
- **Sistem bildirimleri** kutuya iletidir: gönderim sınırı %75/%90/%100, depolama %75/%90/%95/%100, güvenlik ayarı eksik olanlara
  3 gün sonra ve ardından 30 günde bir hatırlatma (kapatılabilir), şifre/2FA/yönlendirme değişiklikleri.
- **Güvenlik**: yeni yönlendirme adresi şifre ister ve kutuya haber verilir. Sitelerin PHP'si webmail'in iç portlarına (143, 4190,
  10587) ve dışarıdaki 25'e bağlanamaz; site formları 465/587 ile kutu şifresi kullanarak gönderir. Dovecot'ta şifre değişikliği
  anında geçerlidir. Rspamd kısıtlı ortamda çalışır. Giriş sonrası dönüş adresi denetimi sıkılaştırıldı. Geri yükleme ve klonlamada
  dizin sahipliği sembolik link izlemeden ayarlanır. Telefonda kalan eski şifre artık webmail erişimini engelletmez.

### 2.16.0 (2026-12-28) — başka sunucudan posta taşıma, iç içe klasörler
- **Posta taşıma** (webmail > Ayarlar > Posta taşıma): başka sunucudaki kutu IMAP ile klasör yapısı, tarihleri ve okundu/bayrak
  işaretleriyle kopyalanır. Eski kutu yalnızca okunur. Sayfa kapansa da sürer; kopan bağlantıda kaldığı yerden devam eder, yeniden
  çalıştırılınca yalnızca yeni iletiler gelir. Gönderilenler, Taslaklar, Çöp gibi klasörler buradaki karşılıklarına eşlenir.
- Taşımayı ayrı `hostpanel-mailimport` servisi yapar: yalnızca 993/143'e TLS ile ve yalnızca herkese açık adreslere bağlanır.
  Webmail'in kendisi dış ağa çıkamaz. İki kutunun şifresi iş bitene kadar şifreli tutulur, bitince silinir, yedeğe girmez.
- **İç içe klasörler**: Gelen Kutusu, Arşiv ve diğer özel klasörler dahil her klasörün altına klasör açılabilir, klasör altındakilerle
  birlikte başka yere taşınabilir. Klasör adında nokta kullanılabilir.
- Liste yüklenirken seçme, arama, sıralama ve süzme düğmeleri yerinde kalır.

### 2.15.0 (2026-12-28) — yeni webmail arayüzü
- **Webmail** baştan tasarlandı: üst modül çubuğu, klasör ağacı, liste ve önizleme bölmesi, sağ tık menüsü, sürükleyip taşıma,
  klavye kısayolları, ayrı pencerede açma, açık/koyu tema, telefon görünümü.
- **Takvim** (ay, hafta, gün, gündem; yinelenen randevu, hatırlatma, .ics alma/verme, ekteki .ics'i ekleme), **Görevler**,
  **Notlar**, **Kişiler** (kart/liste, .vcf ve .csv alma, .vcf verme).
- **Gönderimi planlama**, gönderimi geri alma süresi, öncelik, okundu bilgisi isteği, çoklu imza, düz metin, yazı rengi/boyu.
- Sıralama, süzme, gelişmiş arama, renkli kategoriler, güvenilir ve engellenen göndericiler, iletiden süzgeç oluşturma.
- Planlanan iletiyi zamanı gelince gönderebilmek için kutu şifresi, ileti gidene kadar `/var/lib/hostpanel-webmail` altında
  ayrı bir anahtarla şifreli tutulur; ileti gidince ya da vazgeçilince silinir. Bu iletiler yedeğe girmez.
- Silinip aynı adla yeniden açılan kutu, eski sahibinin kişi ve ayarlarını artık görmez.
- Gelen iletideki hazır `Authentication-Results` başlıkları silinir; doğrulama sonucunu yalnızca bizim sunucumuz yazar.
- Webmail verisi gece yedeğine girer. Geri yükleme: `systemctl stop hostpanel-webmail`, yedekteki `webmail-yedek.db` dosyasını
  `/var/lib/hostpanel-webmail/webmail.db` olarak kopyala (varsa `-wal` ve `-shm` dosyalarını sil), sahibini `hpwebmail` yap,
  servisi başlat.

### 2.14.0 (2026-12-28) — e-posta sistemi ve webmail
- **E-posta** sayfasında iki seçenek: Hostpanel e-posta (yeni) veya mailcow. İkisi de tek tıkla panelden kurulur.
- Hostpanel e-posta: Postfix, Dovecot, Rspamd; alan adı başına 2048 bit DKIM, kota, yönlendirme, catch-all, SSL.
- Kutu başına günlük ve saatlik, alan adı başına günlük **gönderim sınırı**; sınıra yaklaşanlar listelenir ve bildirilir.
- **Posta kayıtları**: kim kime gönderdi, sonuç, hata metni; adres, durum ve zamana göre süzme. Müşteri yalnızca kendi
  alan adını görür. **Kuyruk**: bekleyen iletileri yeniden deneme ve silme.
- **Webmail** (sıfırdan): klasörler, arama, çoklu işlem, ekler, biçimli yazma, taslak, kişi önerisi, imza, otomatik
  yanıt, yönlendirme, süzgeç, şifre değiştirme, koyu tema, telefon görünümü.
- Güvenlik: yerel süreçler dahil hiç kimse şifresiz posta gönderemez; kutu yalnızca kendi adresinden gönderir; müşterinin
  eklediği alan adı MX kaydı doğrulanana kadar posta akışına girmez; ileti HTML'i temizlenir ve betiksiz çerçevede açılır;
  uzak görseller sorulmadan yüklenmez; webmail paneldeki hiçbir veriye erişemeyen ayrı bir kullanıcıyla çalışır.
- mailcow'un herkesçe bilinen varsayılan yönetici şifresi, web arayüzü dışarı açılmadan önce değiştirilir.
- Testler: `tests/t_mail.py` (servissiz) ve `tests/t_mail_live.py` (kurulu sistemde uçtan uca).

### 2.13.2 (2026-12-28) — güvenlik gözden geçirmesi
- Panel artık ağ portu açmaz: uvicorn, yalnızca nginx'in girebildiği `/run/hostpanel-web/panel.sock` soketini
  dinler. Yayın betiği mevcut nginx dosyasındaki adresi kendisi değiştirir, hata olursa birimleri de geri alır.
- `hostpanel` servisi çok daha sıkı bir systemd kum havuzunda çalışır; panel veritabanı yalnızca sahibine açık.
- Giriş ve API adreslerine nginx hız sınırı (eski kurulumda bir kez `sudo bash /opt/hostpanel-src/deploy/system-setup.sh`). Başkasının hatalı denemeleri, daha önce giriş yaptığın adresi kilitlemez.
- 2FA kodu, kurtarma kodu, SSO bağlantısı ve tek seferlik gizli değerler tek adımda tüketilir.
- Kurtarma kodu üretme, 2FA yenileme, yönetici ekleme ve silme mevcut şifreyi sorar.
- Yedek geri yükleme ve klonlama dosyaları root yerine site kullanıcısıyla yazar; PHP logu sembolik link izlemez.
- Özel nginx ayarında tırnaklı / kaçışlı yazılmış yasak direktifler de reddedilir.
- WordPress kurulumunda yönetici şifresi süreç listesinde görünmez. Silinen hesabın API anahtarı kalmaz.
- Testler takım başına ayrı ortamda ve aynı anda çalışır.

### 2.13.1 (2026-12-28)
- "Her girişte anahtar iste" tek anahtarla da açılabilir; bunun için kullanılmamış kurtarma kodu gerekir.

### 2.13.0 (2026-12-28) — güvenlik anahtarı
- Yöneticiler **Hesabım > Güvenlik anahtarları** bölümünden FIDO2 USB anahtar veya Windows Hello ekleyebilir. İsteğe bağlıdır;
  anahtar eklemeyen hesapların girişi değişmez.
- Anahtar varsa 2FA kodu yerine kullanılabilir (kod boş bırakılır). En az iki anahtarla "Her girişte anahtar iste"
  açılabilir: şifre + 2FA kodu + anahtar. Anahtar yanında değilken kurtarma kodu geçerlidir.
- Anahtar ekleme, kaldırma ve zorunluluk ayarı mevcut şifreyi ister.
- Anahtarlar panelin alan adına bağlıdır; alan adı değişirse yeniden eklenir.

### 2.12.6 (2026-12-28) — güvenlik güncellemesi
Birden fazla müşteri barındıran sunucularda hemen güncellenmesi önerilir. Güncelleme mevcut siteleri ve
veritabanı yetkilerini açılışta kendiliğinden düzeltir; elle işlem gerekmez.
- SQL içe aktarma, yedekten geri yükleme ve klonlama, sitenin kendi veritabanı kullanıcısının yetkisiyle çalışır.
  Dökümdeki `DEFINER` ifadeleri kaldırılır (view/trigger sahibi site kullanıcısı olur). Başka bir veritabanına geçen
  (`USE`, `CREATE DATABASE`) dosyalar reddedilir. Güncel MariaDB istemcisi gerekir.
- Veritabanı yetkileri yalnızca tam o veritabanını kapsar.
- nginx, sahibi farklı bir dosyayı gösteren sembolik linkleri izlemez.
- Arayüz: kaydırma çubukları temaya uyar; mailcow kurulu değilken Webmail/mailcow düğmeleri gösterilmez.

### 2.12.5 (2026-12-22)
- Temiz Ubuntu 24.04 kurulumunda SSH (socket ile başlatıldığı için) "çalışmayan servis" uyarısı vermiyor.
- Ayarlar > Güncelleme: kaynak depo GitHub ile aynı olsa da çalışan panel daha eski sürümdeyse güncelleme gösterilir
  (önce "yeni sürüm yok" diyordu).
- Paymenter: üründe "E-posta alan adını da aç" kapalıyken posta kutusu hakkı 0 (Hostpanel'de sınırsız) gönderiliyordu;
  artık paketin sınırı gönderilir. Temiz kurulumda kayıt formu alanları (Telefon, Adres, İl…) Türkçe.
- Temiz kurulumda Ekip departmanları Türkçe destek departmanlarıyla eşitlenir (önce Paymenter'ın "Support/Sales" varsayılanını alıyordu);
  yönetim panosundaki "Increased by …% (last 30 days)" ve "Support" Türkçe; panodaki akış özetinde `**kalın**` işaretleri görünmüyor.

### 2.12.2 (2026-12-15)
- API: `DELETE /api/v1/accounts/{kullanıcı}/sites/{alan}` — hesabın sitesini kaldırır (paket düşürmeden önce). Dosyalar ve veritabanı dökümleri `yedek klasörü/_deleted` altına arşivlenir; döküm alınamazsa site silinmez (2.12.3).
- API: `PATCH /api/v1/accounts/{kullanıcı}` gövdesinde `"delete_sites": ["alan.com"]` — paket değişikliğiyle birlikte site silme. Yeni paket bu siteler yokmuş gibi denetlenir; sığmıyorsa hiçbir şey silinmez, sığıyorsa siteler arşivlenip silinir ve paket uygulanır (2.12.4).
- Posta kutusu hakkı düşürülürken (`PATCH /accounts`, `max_mailboxes`) e-posta alan adlarına ayrılmış ama kullanılmayan kutu hakları geri alınır; yalnızca gerçekten var olan posta kutuları yeni sınırı aşarsa reddedilir (2.12.3).
- API: `POST /api/v1/accounts/{kullanıcı}/dns` — hesabın sitelerine (A) ve e-posta alan adlarına (MX, SPF, DMARC, DKIM, autodiscover) girilecek DNS kayıtları; DKIM anahtarı yoksa üretilir.
- Paymenter: hizmet açılınca müşteriye bu kayıtları içeren "DNS kayıtları" destek talebi otomatik açılır (hizmet başına bir kez).
- Paymenter sipariş sayfası: fatura dönemi seçimi, promosyon kodu, "Hemen satın al" ve "Sepete ekle".

### 2.12.1 (2026-12-15)
- Posta kutusu başına kota (`mailbox_mb`, POST/PATCH `/accounts`): hesabın e-posta alan adlarında her kutu en fazla bu kadar
  yer kullanır (mailcow maxquota). Müşteri kutuya daha büyük ya da sınırsız kota veremez; sınır düşünce kutular yeni sınıra
  çekilir (kullanımı aşan kutu varsa değişiklik reddedilir), yükselince sınırdaki kutular büyütülür. GET yanıtında
  `package.mailbox_mb` ve e-posta kaynaklarında `mailbox_max_used_bytes`.

### 2.12 (2026-12-15)
- Yalnızca e-posta hesaplarında phpMyAdmin bağlantısı görünmez (web hizmeti eklenince görünür).
- `PATCH /api/v1/accounts/{kullanıcı}` artık `domain` (+ `php`, `ensure: ["web","mail"]`) alır: pakete yeni eklenen hizmette
  hesabın hiç kaynağı yoksa alan adının sitesi / e-posta alanı açılır (ör. e-posta paketinden web paketine geçiş). Var olan
  kaynaklara dokunulmaz; açılamazsa paket yine güncellenir ve yanıtta `warnings` döner.

### 2.11 (2026-12-15)
- Hesap hizmet kapsamı `admins.services`: `web,mail` (varsayılan), yalnızca `web` ya da yalnızca `mail`. Kapsam dışı site/e-posta alan adı açılamaz, menüde gizlenir; bayinin müşterileri bayinin kapsamını aşamaz; kaynağı olan hizmet kapsamdan çıkarılamaz. API: `services` alanı (POST/PATCH /accounts), GET yanıtında `services` ve `mailboxes_used`.
- Yalnızca e-posta hesabında alan adı doğrudan e-postaya açılır, kotası paketin diskini izler.
- E-posta alan adı sayfasında posta kutusu listesi ile oluşturma ayrıldı: "Yeni posta kutusu oluştur" düğmesi pencere açar.

## Geliştirme ve yayın

Kaynak: `/opt/hostpanel-src` (git deposu). Canlı kopya: `/opt/hostpanel` (root'a ait, salt okunur).

```bash
sudo bash /opt/hostpanel-src/update.sh                        # GitHub'dan çek + yayınla
sudo bash /opt/hostpanel-src/deploy/deploy.sh                 # yerel kaynağı yayınla (yedek + sağlık kontrolü)
sudo bash /opt/hostpanel-src/deploy/deploy.sh --rollback /var/backups/hostpanel/_deploy/<zaman>
sudo bash /opt/hostpanel-src/deploy/system-setup.sh           # phpMyAdmin, panel nginx, fail2ban (idempotent)
sudo bash /opt/hostpanel-src/deploy/system-setup.sh --panel-ssl  # panel sertifikasını (yeniden) al
```

Testler (canlı servislere dokunmaz; ayrı soket/port ve `*.invalid` test siteleriyle gerçek nginx/PHP/MariaDB üzerinde çalışır):

```bash
sudo bash /opt/hostpanel-src/tests/run.sh          # ~470 kontrol: helper + panel
sudo bash /opt/hostpanel-src/tests/verify-live.sh  # yayından sonra canlı paneli doğrula (geçici yönetici, iz bırakmaz)
```

`deploy.sh` önce Python ve şablonları derler, `/var/backups/hostpanel/_deploy/<zaman>/` altına kodu ve
panel veritabanını yedekler, kopyalar, servisleri yeniden başlatır; sağlık kontrolü başarısızsa otomatik geri döner.

## Önemli yollar

| Ne | Nerede |
|---|---|
| Sunucu ayarları (panel alan adı, güvenilir IP'ler) | `/etc/hostpanel/hostpanel.conf` |
| Site durumları | `/var/lib/hostpanel-helper/sites/*.json` |
| İş geçmişi | `/var/lib/hostpanel-helper/jobs.json` |
| mailcow API anahtarı | `/var/lib/hostpanel-helper/mailcow.json` (600) |
| Bildirim / uzak yedek ayarları | `/var/lib/hostpanel-helper/notify.json`, `remote.json`, `remote_ed25519` (600) |
| Panel güncelleme kaydı | `/var/log/hostpanel-update.log` |
| Site yedekleri | `/var/backups/hostpanel/<alan adı>/` |
| Panel yapılandırma yedekleri | `/var/backups/hostpanel/_panel/` |
| Yayın / sistem yedekleri | `/var/backups/hostpanel/_deploy/`, `/var/backups/hostpanel/_system/` |
| Silinen sitelerin dosyaları | `/var/backups/hostpanel/_deleted/` |
| phpMyAdmin | `/usr/share/hostpanel-pma/` (yapılandırma `config.inc.php` üretilir, anahtar `/etc/hostpanel/pma/secret`), havuz `/etc/php/8.3/fpm/pool.d/hppma.conf` |
| Komut satırı | `sudo python3 /opt/hostpanel/helper/hpctl.py <işlem> '<json>'` |

## Sorun giderme

```bash
journalctl -u hostpanel -u hostpanel-helper -n 100
sudo python3 /opt/hostpanel/helper/hpctl.py ping
sudo fail2ban-client status hostpanel
sudo fail2ban-client set hostpanel unbanip <IP>
```

Yönetici ekleme / kurtarma: `cd /opt/hostpanel/app && sudo -u hostpanel ../venv/bin/python create_admin.py <ad>`
Güvenlik anahtarlarını kaybeden yönetici için: `cd /opt/hostpanel/app && sudo -u hostpanel ../venv/bin/python reset_keys.py <ad>`

## Lisans

[MIT](LICENSE). Paymenter entegrasyonu ([`integrations/paymenter`](integrations/paymenter)) Paymenter'ın üzerine kurulan
eklentilerdir; Paymenter'ın kendisi de MIT lisanslıdır ve kurulum sırasında kendi deposundan indirilir.
