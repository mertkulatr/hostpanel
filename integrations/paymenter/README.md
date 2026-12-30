# Paymenter entegrasyonu

Bu klasörde Paymenter için Hostpanel sunucu eklentisi, Türkiye'ye uygun ödeme yöntemleri, kod yazmadan düzenlenebilen site düzenleyici ve Hostpanel teması bulunur.

## Tek komutla kurulum (boş sunucu)

Ubuntu 22.04 veya 24.04 yüklü boş bir sunucuda (alan adının DNS kaydı sunucuyu göstermeli):

```bash
curl -fsSL https://raw.githubusercontent.com/mertkulatr/hostpanel/main/integrations/paymenter/kur.sh | sudo bash -s -- --alan-adi musteri.ornek.com --eposta yonetici@ornek.com --firma "Firma Adı"
```

Kurulan: nginx, PHP 8.3, MariaDB 10.11, Redis, Node 22, Paymenter 1.6.2, kuyruk servisi, zamanlanmış görev, güvenlik duvarı (22/80/443), Let's Encrypt; bu klasördeki tüm eklentiler, Hostpanel teması, Türkçe çeviriler ve hosting varsayılanları (Türkçe, TL, Europe/Istanbul, KDV %20, departmanlar, proforma, 3 gün talep kapanması, bitişte askı). Sonunda yönetici e-posta/şifresi ekrana ve `/root/paymenter-kurulum.txt` dosyasına yazılır.

İsteğe bağlı: `--hostpanel-url https://panel.ornek.com --hostpanel-anahtar hp_...` (Hostpanel bağlantısını da kurar; anahtarın IP kısıtına bu sunucunun IP'si yazılmalı), `--sifre` (yönetici şifresi), `--ssl-yok`.

Aynı komut var olan bir kurulumda tekrar çalıştırılırsa yalnızca eklentileri, temayı ve çevirileri günceller; veriye dokunmaz. Yalnızca eklentileri güncellemek için depo kopyasından `sudo bash install.sh` de yeterlidir.

Kurulumdan sonra yönetimde yapılacaklar: ödeme yöntemleri (Havale/EFT banka bilgileri, iyzico/PayTR anahtarları), SMTP (Ayarlar > E-posta), ürünler ve Yapılandırma > Hesap türleri.

| Klasör | Ne işe yarar |
|---|---|
| `Hostpanel/` | Sunucu eklentisi: sipariş → Hostpanel hesabı, askıya alma, yükseltme, silme, tek tıkla giriş |
| `Gateways/HavaleEFT/` | Havale/EFT: banka hesapları, müşteri ödeme bildirimi, yönetici onayı (Havale/EFT onayları sayfası) |
| `Gateways/Iyzico/` | iyzico Ödeme Formu (kart, taksit) |
| `Gateways/PayTR/` | PayTR iFrame (kart, taksit); bildirim URL'si: `https://ALANADI/extensions/gateways/paytr/callback` |
| `Others/SiteEditor/` | Site düzenleyici: ana sayfa, müşteri paneli girişi ve serbest sayfalar blok blok yönetim panelinden düzenlenir |
| `theme/hostpanel/` | Tema (varsayılan temanın üzerine yazılan dosyalar): satış sayfası, fiyat kartları, panel, menü, alt bilgi |
| `lang/` | Paymenter'da İngilizce kalmış Türkçe metinlerin çevirisi |

## Havale / EFT akışı

1. Müşteri faturada "Havale / EFT"yi seçer, banka hesaplarını ve açıklamaya yazacağı fatura numarasını görür.
2. Ödeme yaptıktan sonra ödeme bildirimi formunu gönderir; faturaya "işleniyor" ödeme eklenir.
3. Yönetici **Havale/EFT onayları** sayfasında (bekleyen sayısı menüde rozetle görünür) **Onayla** ya da sebep yazarak **Reddet** der.
4. Onaylanınca fatura ödenir ve hizmet Hostpanel'de otomatik açılır.

## Site düzenleyici

Yönetim > Site düzenleyici > **Sayfalar ve bloklar**. Bloklar: kahraman alanı, rakamlar, ürün/fiyat kartları (ürünler Mağaza > Ürünler'den otomatik gelir), özellik kutuları, metin, görsel+metin, SSS, çağrı kutusu, duyuru, hızlı bağlantılar, özel HTML. Sayfa türleri: ana sayfa, müşteri paneli girişi, normal sayfa (`/sayfa/adres`, menüde/alt bilgide gösterilebilir). Renkler, üst duyuru çubuğu, iletişim, WhatsApp ve sosyal medya: Ayarlar > Tema.

## Hostpanel sunucu eklentisi

[Paymenter](https://paymenter.org) (açık kaynak faturalama / müşteri paneli, 1.x) için Hostpanel sunucu eklentisi.

Müşteri Paymenter'dan hosting paketi satın alıp ödeme onaylanınca Hostpanel'de otomatik olarak:

- müşteri (veya bayi) hesabı,
- siparişteki alan adı için web alanı,
- isteğe bağlı e-posta alan adı (mailcow) açılır.

Ödeme gecikince hesap askıya alınır, ödenince açılır, paket değişince kotalar güncellenir, hizmet bitince hesap
verileriyle silinir. Müşteri Paymenter'daki hizmet sayfasında **Hostpanel'e giriş** düğmesine basınca şifresiz
(120 saniyelik, tek kullanımlık SSO bağlantısıyla) kendi paneline geçer.

## Kurulum

1. Hostpanel'de **Müşteriler > API ve tek tıkla giriş** bölümünden bir API anahtarı oluştur. IP kısıtına Paymenter
   sunucusunun IP adresini yaz.
2. `Hostpanel/` klasörünü Paymenter'da `extensions/Servers/Hostpanel/` altına kopyala:
   ```bash
   cp -r Hostpanel /var/www/paymenter/extensions/Servers/
   chown -R www-data:www-data /var/www/paymenter/extensions/Servers/Hostpanel
   ```
3. Paymenter yönetim paneli > **Extensions > Servers** > yeni sunucu: eklenti **Hostpanel**, adres
   `https://panel.ornek.com`, API anahtarı. Kaydedince bağlantı test edilir.
4. Ürün oluştururken sunucu olarak Hostpanel'i seç ve paketi ayarla: hesap türü, disk (MB), site ve posta kutusu
   hakkı, e-posta açılsın mı, e-posta kotası, PHP sürümü. Müşteri sipariş sırasında alan adını yazar.

## Notlar

- Hostpanel kullanıcı adı alan adından üretilir: `ornek.com` + hizmet 12 → `ornek12`.
- Normal müşteride site kotası otomatiktir: disk − e-posta kotası.
- Paymenter'ın yapılandırma seçenekleri (config options) ürün ayarlarıyla aynı anahtarları kullanırsa
  (`disk_mb`, `max_sites`, `max_mailboxes`, `mail`, `mail_disk_mb`, `php`) siparişteki seçim ürün ayarının yerine geçer.

## Ayrı web / e-posta disk alanı
Üründe **Web disk alanı** (`disk_mb`) ve **E-posta disk alanı** (`mail_disk_mb`) ayrı girilir. Hostpanel'de
hesabın `mail_mb` değeri olur: site kotası web diskinin tamamıdır, e-posta alanı ayrı havuzdan düşer.
`mail_disk_mb = 0` ise eski ortak disk davranışı sürer.

## Türkçe yönetim + yönetici girişi (Others/Yonetim)
- Yönetim panelindeki sabit İngilizce metinler `Others/Yonetim/dict.php` sözlüğüyle Türkçeleşir
  (Paymenter kaynak koduna dokunulmaz; güncellemeden sonra `install.sh` yeniden çalıştırılır).
- Yöneticiye özel giriş sayfası: `/yonetim`. Oturumsuz `/admin` istekleri buraya yönlenir; yalnızca
  yönetici rolü olan hesaplar girebilir, 5 hatalı denemeden sonra 5 dakika bekletilir.
- `lang/apply-mail-tr.php` e-posta ve panel bildirim şablonlarını Türkçeye çevirir.

## Hosting firması ayarları (2026-12)
- **Destek departmanları**: Hosting Satış, Web Destek, Mail Destek, Öneri - Teşekkür. Aynı adlı roller (Hosting Satış,
  Web Destek, Mail Destek) yalnızca destek talepleri ve müşteri/hizmet/fatura görüntüleme yetkisiyle açılır.
  Yönetim > **Departman talepleri** sayfasında personel, rolüyle aynı adlı departmanın taleplerini en üstte görür;
  "Departmanım" filtresiyle yalnızca kendininkileri veya diğerlerini seçebilir.
- **KDV**: %20, fiyata eklenir (vitrinde "99 ₺ + KDV", ödemede KDV satırı). Ayarlar > Vergi bölümünden değiştirilir.
- **Proforma fatura**: yenileme faturası bitişten 30 gün önce proforma olarak kesilir, ödenince resmî numara alır
  ve hizmet süresi otomatik uzar. Hatırlatma 7 gün kala.
- **Fatura PDF'i**: `Others/Yonetim/resources/override/pdf/invoice.blade.php` — logo üstünde ÖDENDİ/ÖDENMEDİ damgası,
  KDV dökümü, ödemeler. Logo Ayarlar > Genel > Logo'dan yüklenir.
- `lang/setup-hosting.php` bu varsayılanları bir kez uygular (yalnızca Paymenter varsayılanı duruyorsa değiştirir).
- Hostpanel'e giriş düğmesi müşteri sayfasında ayrı sekmede açılır (`/hizmet/{id}/hostpanel`).

## Destek talepleri ve personel (Others/Yonetim, 2026-12-14)
- **Ekler:** Yalnızca izin listesindeki türler kabul edilir: resim (JPG/PNG/GIF/WEBP), PDF, metin (TXT/LOG/CSV), video (MP4/WEBM/MOV), ses (MP3/WAV/OGG), DOCX/XLSX/ODT/ODS. En fazla 10 dosya, her biri en fazla 10 MB.
  - Uzantının yanında dosyanın gerçek içeriği de denetlenir. Şunlar reddedilir: içinde betik olan resimler, JavaScript/Launch/gömülü dosya içeren PDF'ler, makrolu belgeler (vbaProject, Basic/), belge kılığında arşivler.
  - SVG, HTML, EXE, PHP ve arşiv dosyaları yüklenemez.
  - Müşteri tarafı Livewire `call` kancasıyla denetlenir (`Destek::kaydet`); çekirdek koda dokunulmaz. Yönetimdeki yanıt ekleri `FileUpload::configureUsing` ile sınırlanır.
- **Önizleme:** Eke tıklanınca ekranda açılır (`yonetim::ek-onizleme`); indirme düğmesi pencerenin içindedir.
  - Resim, PDF, metin, video ve ses dosyaları `/destek/ek/{uuid}` adresinden `inline` sunulur. Yanıtta `nosniff` ve (PDF dışında) `CSP sandbox` başlıkları vardır.
  - Diğer türler için yalnızca indirme seçeneği gösterilir.
- **Ek erişimi:** Çekirdek politika var olmayan `admin.tickets.view` yetkisini arıyordu. `EkPolitikasi` ile `admin.tickets.viewAny` yetkisi olan personel de ekleri açabilir. Müşteri yalnızca kendi talebinin eklerini açabilir.
- **Otomatik kapanma:** Personelin yanıtladığı talep, müşteriden `cronjob_close_ticket` gün (3) yanıt gelmezse kapanır. Müşteri kapalı talebe yazdığında talep yeniden açılır (çekirdek davranışı); talep sayfasında bu durum açıklanır.
- **Müşteriler / Kullanıcılar:** Yönetimdeki "Müşteriler" (çekirdeğin Users listesi) yalnızca rolü olmayan hesapları gösterir. "Kullanıcılar" (Yapılandırma) personeli listeler. Buradan yeni personel eklenir, bir müşteri personel yapılır, rol değiştirilir ya da hesap personellikten çıkarılır.
- **Tema:** `tickets/create|show|index` ve `components/ek-yukle` dosyaları eklendi.
  - Boş alanlar için form üstünde bir özet kutusu çıkar ve ilgili alan kırmızı çerçeveyle işaretlenir.
  - Durum ve öncelik Türkçe gösterilir; sayfalar mobil uyumludur.

## Hesap türleri, paket değiştirme, otomatik askı (2026-12-15)
- **Hesap türleri** (Yapılandırma > Hesap türleri, `Hostpanel/Admin/Pages/HesapTurleri.php`): Müşteri/Bayi × web / e-posta / ikisi. Varsayılan 6 tür; yenileri eklenip düzenlenebilir. Liste `settings` tablosunda `hostpanel_hesap_turleri` (JSON). Ürünün "Hesap türü" seçeneği buradan gelir; ürünlerde kullanılan tür silinemez. Hostpanel'e `services` (web/mail) olarak gider (Hostpanel 2.11+).
- **Paket değiştirme** (yükseltme/düşürme, veri korunur): müşteri hizmet sayfasındaki "Paketi değiştir" (çekirdek yükseltme ekranı + `theme/hostpanel/views/services/upgrade.blade.php`), yönetici Hizmetler > Düzenle > "Paketi değiştir" (`Hostpanel/Livewire/PaketDegistir.php`). İkisi de `Hostpanel::paketKontrol()` ile Hostpanel'deki gerçek kullanımı hedef paketle karşılaştırır; sığmıyorsa geçiş yapılmaz ve ne kadar yer açılması gerektiği yazılır. Yönetici tarafında Hostpanel reddederse Paymenter kaydı da geri alınır. Geçilebilecek paketler ürünün "upgrades" listesidir; Hesap türleri sayfasındaki "Tüm paketler arasında geçişi aç" hepsini birbirine bağlar.
- **Otomatik askı**: `cronjob_order_suspend` = 0 (bitiş tarihi geçince askıya alınır, ödeme gelince açılır; `lang/setup-hosting.php`).
- Yönetimde Livewire yanıtlarının **partials** alanı da çevrilir (Filament 5 pencereleri ve form parçaları burada gelir; "Eklenti işlemini tetikle" ve "Fiyatı yeniden hesapla" sonrası İngilizceye dönme bundandı).
- Personel oluşturma hatası: Filament closure parametreleri adıyla enjekte edilir (`$state`, `$data`, `$search`, `$value`).

## Hizmet sayfası, paket özellikleri, fatura tasarımı, döviz kurları (2026-12-15)

- **Ürün formu:** Sunucu > Hesap türü seçilince kapsam dışı alanlar pasif olur (yalnızca e-postada web disk alanı ve site hakkı,
  yalnızca webde posta kutusu ve e-posta disk alanı). Yalnızca e-posta türünde hesabın diski "E-posta disk alanı"dır.
- **Müşteri hizmet sayfası:** Hizmet detayları / Alan adı (kullanım özetiyle) / İşlemler kutuları. İşlemler: Hostpanel'e giriş,
  Paket yükseltme, Paket düşürme, Mevcut paketin özelliklerini değiştir, İptal et. Hizmetlerim listesinde alan adı ve fiyat görünür.
- **Paket özelliklerini değiştir:** Yapılandırma > Hesap türleri > "Özellik seçeneklerini oluştur" Web disk alanı, E-posta disk alanı
  ve Posta kutusu sayısı seçeneklerini ("Paketle gelen" + kademeler) oluşturup paketlere bağlar. Seçenekler **gizli** oluşur:
  Yapılandırma seçenekleri sayfasında kademe fiyatlarını girip "Gizli"yi kaldırın. Müşteri değişiklik yaptığında ücret farkı
  (dönemin kalanına göre) hizmetin ödenmemiş faturasına eklenir ve o faturadaki yenileme kalemi yeni fiyata güncellenir; ödenmemiş
  fatura yoksa ayrı proforma kesilir. Fatura ödenince değişiklik Hostpanel'e uygulanır. Kullanım yeni değere sığmıyorsa engellenir.
- **E-posta → web paketi:** yükseltme ödenince alan adının sitesi Hostpanel'de otomatik açılır (Hostpanel 2.12 gerekir).
- **Fatura tasarımı (Yapılandırma > Fatura tasarımı):** logo, renkler, logo altı yazı, Hizmeti sağlayan, Ödeme koşulları, proforma /
  fatura başlığı ve alt notu, imza görseli ve adı. PDF ile müşteri panelindeki fatura aynı şablonla çizilir; sayfada son faturayla önizleme.
- **Demo modu (Yapılandırma > Demo modu):** siteyi yalnızca tanıtım için gösterir. Yeni üyelik ve sipariş sunucu tarafında
  kapanır, vitrinde demo şeridi ve "örnek paket" notu çıkar, site arama motorlarına kapanır. Mevcut müşterilerin girişi, faturaları
  ve hizmetleri etkilenmez; kapatınca site eski haline döner.
- **Döviz kurları (Yapılandırma > Döviz kurları):** TCMB döviz satış kuru her gün 09:05 ve 15:45'te çekilir; USD ve EUR para birimleri
  oluşturulur ve tüm TL fiyatlardan (ürün + seçenek) USD/EUR fiyatları üretilir (isteğe bağlı kur farkı payı). Ana sayfadaki paketlerin
  üstünde kur şeridi ve ₺ / $ / € düğmeleri; seçilen para biriminde fiyatlar gösterilir, hizmet ücretlerinin yanında yaklaşık karşılığı yazar.
- **Bildirimler:** Hesabım > Bildirimler tercih metinleri ve eskiden İngilizce oluşmuş zil bildirimleri Türkçeleştirildi; "Free" → "Ücretsiz".

- **Onay pencereleri:** Tarayıcının "Are you sure?" kutusu yerine sayfa içi onay penceresi açılır; her onayda kısa bir bilgilendirme
  metni bulunur. Hizmet iptalinde veri silme / yedek / iade bilgilendirmesi gösterilir ve müşteri "okudum, kabul ediyorum" kutusunu
  işaretlemeden iptal edemez. Metinler Görünüm > Temalar > Hostpanel ayarlarından değiştirilebilir (boşsa varsayılan metin).
- **Posta kutusu başına kota:** Ürünün sunucu ayarlarında "Posta kutusu başına kota (MB)" doluysa her kutu bu kotayı aşamaz;
  e-posta alanı kota × posta kutusu hakkı olarak hesaplanır (web varsa web disk alanına eklenir). "Posta kutusu sayısı"
  seçeneğiyle kutu artınca toplam da artar. Paket değişiminde en dolu kutu yeni kotaya sığmıyorsa geçiş engellenir.

## Sipariş sayfası ve otomatik DNS talebi (2026-12-15)
- Sipariş sayfası (`theme/hostpanel/views/products/checkout.blade.php`): solda ürün bilgileri, sağda fatura dönemi kartları, alan adı / seçenekler, sipariş özeti, promosyon kodu, "Hemen satın al" (sepete gider) ve "Sepete ekle" (kategoriye döner).
- Promosyon kodu ve düğmeler `Others/Yonetim/Siparis.php` içinde Livewire `call` kancasıyla çalışır (çekirdeğe dokunmaz). Kod sayfada denenir, indirimli tutar gösterilir ve ürün eklenince sepete uygulanır.
- Hostpanel ürünü açılınca (`createServer`) Hostpanel'den `/accounts/{u}/dns` alınır ve müşteriye "DNS kayıtları: alan adı" destek talebi açılır. Bölüm web için "Web Destek", yalnızca e-posta için "Mail Destek" olur. Talep ilk yöneticinin adıyla yazılır ve hizmet başına bir kez açılır (`hp_dns_bileti` özelliği).


## Zam ve Fiyatlandırma (2026-12-15)

Paymenter yenileme faturasını ürünün güncel fiyatından değil, hizmete kayıtlı fiyattan keser; ürün fiyatını
değiştirmek yalnızca yeni satışları etkiler. Yönetim menüsündeki **Zam ve Fiyatlandırma** sayfası
(`Others/Yonetim/Admin/Pages/ZamFiyatlandirma.php`, mantık `Others/Yonetim/Zam.php`) mevcut hizmetlerin
fiyatını topluca günceller:

- Kapsam: kategori, ürün, fatura dönemi, para birimi ve hizmet durumu (boş = hepsi).
- Yöntem: yüzde zam (eksi = indirim), sabit tutar ekleme (para birimi seçilir) ya da ürünün güncel
  fiyatına eşitleme (seçenekler, kupon ve vergi dahil; planın o para biriminde fiyatı yoksa hizmet atlanır).
- İsteğe bağlı: yüzde yönteminde ürün plan fiyatları da aynı oranda artar (döviz otomatikse yalnız TL
  artırılır, USD/EUR kurdan yeniden üretilir); ödenmemiş ve hiç ödeme alınmamış yenileme faturalarının
  tutarı da güncellenir.
- Önce **Önizle** ile hizmet bazında eski/yeni fiyat gösterilir, **Zammı uygula** yalnızca önizlenen seçimi
  uygular. Önizlemeden sonra elle değiştirilmiş hizmetlere dokunulmaz.
- Her işlem `storage/app/yonetim-zam/` altına kaydedilir; **Geçmiş** bölümünden geri alınabilir (sonradan elle
  değiştirilen kayıtlar atlanır).
- Yetki: `admin.services.update`; ürün fiyatı seçeneği için ayrıca `admin.products.update`.

## Fatura görünümü ve güncel müşteri bilgisi (2026-12-15)

- Fatura belgesi (`Others/Yonetim/resources/views/fatura-belge.blade.php`, PDF ve müşteri paneli aynı) klasik hosting
  faturası düzeninde: logo + firma bilgisi, sağ üst köşede durum şeridi (ÖDENDİ / ÖDENMEDİ / İPTAL), gri başlık
  kutusunda fatura no ve tarihler, Fatura Sahibi ve (ödenmemişse) banka bilgileri, Açıklama/Toplam tablosu
  (Ara Toplam, KDV, Kredi, Toplam; vergili kalemler `*`), ödemelerin listelendiği **Defter** ve Bakiyeniz.
  Müşteri panelindeki ayrı işlemler tablosu kaldırıldı (ödemeler belgedeki Defter'de).
- Müşteri bilgisine isteğe bağlı **Vergi dairesi** (`tax_office`) ve **Vergi no / TC kimlik no** (`tax_number`)
  alanları eklenir (`lang/apply-mail-tr.php`, her kurulumda yoksa oluşturur); faturada Fatura Sahibi altında görünür.
- Paymenter fatura keserken müşteri bilgisinin kopyasını (snapshot) alır. Müşteri adını, adresini veya vergi bilgisini
  değiştirince **ödenmemiş** faturalarının kopyası güncel bilgiyle yenilenir (`Fatura::kaydet`, `bekleyenleriYenile`);
  ödenmemiş faturada Fatura Sahibi her zaman güncel bilgiden çizilir. Ödenmiş faturalar kesildiği andaki bilgiyle kalır.

## Site silme onayı ve SEO (2026-12-15)

- **Web sitesini sil ve paketi değiştir:** Hedef pakete sığmayan siteler (yalnızca e-posta paketine geçiş veya daha az site hakkı) varsa ayrı bir silme düğmesi yoktur; tek düğme "Web sitesini sil ve paketi değiştir" olur (yönetimde "Paketi değiştir" penceresinde ve müşterinin paket değiştirme ekranında). Siteler o an silinmez: seçim hizmete kaydedilir (`hostpanel_silinecek_siteler`) ve paket değişikliği uygulanırken Hostpanel'e `delete_sites` ile gönderilir. Ödeme gerekiyorsa ödemeden sonra, düşürme talebinde geçiş gününde silinir; müşteri vazgeçerse site yerinde kalır. Kayıt yalnızca aynı paket için ve 45 gün geçerlidir. Dosyalar ve veritabanı dökümleri Hostpanel sunucusunda arşivlenir.
- **Paket düşürme talebi:** Müşteri daha küçük pakete (özellik azaltma dahil) istediği zaman talep oluşturur; düşürme hemen yapılmaz, iade/kredi verilmez. Talep hizmete kaydedilir (`hostpanel_planli_paket`), hizmetin yenileme fiyatı ve bekleyen (ödenmemiş) yenileme faturası yeni paketin fiyatı ve adıyla düzenlenir. Geçiş, talep anındaki dönem sonunda (`expires_at`) zamanlayıcıyla otomatik yapılır (`schedule:run`, saatlik `hostpanel-planli-paket-gecisi`). Hostpanel değişikliği reddederse Paymenter kaydı geri alınır, talep hata notuyla bekler ve her saat yeniden denenir. Müşteri talebi hizmet sayfasından iptal edebilir (fiyat ve fatura eski pakete döner); talep varken başka paket değişikliği yapılamaz. Yöneticinin "Paketi değiştir" ile yaptığı değişiklik talebi iptal eder. Yükseltmeler eskisi gibi hemen (fark ödenerek) yapılır.
- Paketi değiştir penceresi Filament bileşenleri ve kendi stilleriyle çizilir (eklenti görünümleri Filament'in derlenmiş CSS'ine girmediği için renkler görünmüyordu). Yalnızca e-posta paketlerinde "Web disk" yerine "E-posta disk" gösterilir.
- **SEO (`Others/Yonetim/Seo.php`, tema `layouts/app.blade.php`):** sayfa başına başlık ve açıklama (ürün/kategori açıklaması, Site düzenleyici "Arama motoru açıklaması", Tema > SEO ayarları), kanonik adres, robots (yalnızca ana sayfa, kategori, ürün ve site sayfaları dizine girer; panel, sepet, ödeme, yönetim noindex), Open Graph + Twitter kartı, JSON-LD (Organization, WebSite, BreadcrumbList, Product/Offer), Google/Bing/Yandex doğrulama kodları. `/sitemap.xml` ve `/robots.txt` uygulamadan üretilir (kurulumda `public/robots.txt` /root altına taşınır).
- **Marka:** `marka/` klasörü `public/marka`'ya kopyalanır: HostPanel simgesi (favicon.svg, 32/192/512 PNG, apple-touch-icon), paylaşım görseli `og.png` (1200×630), `site.webmanifest`. Ayarlar'da logo yüklenmemişse menüde ve alt bilgide HostPanel simgesi ve iki renkli "HostPanel" yazısı görünür.
- Başlık yapısı: ürün sayfasında ürün adı h1; kahraman bloğu olmayan site sayfalarında sayfa başlığı h1; görsellerde alt metni ve geç yükleme; "İçeriğe geç" bağlantısı.

## Yasal metinler ve siparişte sözleşme onayı (Others/Yasal, 2026-12-16)

- Altı hazır metin gelir: Hosting Hizmet Sözleşmesi, Hizmet Kullanım Politikası (kötüye kullanım / abuse), KVKK Aydınlatma Metni,
  Kişisel Verilerin İşlenmesine İlişkin Taahhütname (veri işleyen), KVKK Politikası ve Başvuru, Çerez Politikası (`Others/Yasal/metinler`).
  Metinler `/yasal` ve `/yasal/{adres}` sayfalarında yayımlanır, alt bilgide bağlantı olarak görünür; yazdırılabilir.
- **Yönetim > Yasal metinler > Metinler**: metinleri zengin düzenleyiciyle düzenleme, yeni metin ekleme, yayından kaldırma,
  "Siparişte okutup onaylat" ve "Alt bilgide göster" seçenekleri. **Firma bilgileri** düğmesi: unvan, adres, vergi bilgileri,
  KVKK / abuse e-postası, KEP, yetkili mahkeme. Metinlerdeki `{firma_unvan}`, `{adres}`, `{kvkk_eposta}` gibi yer tutucular bu bilgilerle,
  `{askiya_alma}`, `{silme}`, `{fatura_gun}` ise Ayarlar > Cron değerleriyle doldurulur. Eksik bilgi sitede sarı `[köşeli parantez]` olarak görünür.
- İçeriğin metni her değiştiğinde sürüm numarası artar ve eski sürüm saklanır (`?surum=N` ile görüntülenir); yalnızca biçim değişikliği sürüm artırmaz.
- **Sepette onay**: "Siparişte onay" işaretli metinler sepette listelenir; "Ödemeye geç"e onay vermeden basılırsa metinler sekmeli bir
  pencerede açılır ("Okudum, kabul ediyorum" siparişi tamamlar). Sunucu tarafında da denetlenir (çekirdeğin `Cart::$tos` alanı).
  Sipariş oluştuğunda her metin için kullanıcı, sipariş, sürüm, metnin SHA-256 özeti, IP ve tarayıcı kaydedilir.
- **Yönetim > Yasal metinler > Onay kayıtları**: salt okunur liste; onaylanan sürüm tek tıkla açılır.
- `install.sh` eklentiyi etkinleştirir ve tablolarını oluşturur (`lang/eklentiler.php`). Tema `cart.blade.php` sepet onay kutusunu içerir.
- Metinler genel bir şablondur; yayımlamadan önce firma bilgilerini doldurup bir hukukçuya kontrol ettirmeniz önerilir.

## Ekip çalışma alanı (Others/Ekip, 2026-12-17)

Yönetim panelinde en üstte **Ekip** menüsü (yalnızca personel, yani rolü olan hesaplar görür):

- **Akış**: şirket içi duyurular. Gönderi herkese ya da seçilen departmanlara (alt departmanlarıyla) gösterilir; resim/dosya, beğeni ve tepki, yorum. "Önemli" ve "En üste sabitle" işaretleri. Panel ana sayfasında son duyurular, okunmamış mesaj ve bekleyen iç talep sayısı görünür.
  - `admin.ekip.duyuru` yetkisi: herkese / her departmana yazar, sabitler, başkalarının gönderilerini yönetir.
  - Departman yöneticisi (yönetici unvanlı): yönettiği departmanlara (ve alt departmanlarına) yazar, önemli işaretler.
  - Diğer personel: üyesi olduğu departmanlara yazar.
- **Mesajlar**: birebir sohbet, sohbet grupları (yönetici üye ekler/çıkarır, yönetici yapar, grubu siler; üye gruptan ayrılır) ve her departman için otomatik departman sohbeti. Dosya/resim gönderme (seçerek, sürükleyerek ya da yapıştırarak), mesaja yanıt (resimle yanıt dahil), tepki (👍 ❤️ 😂 😮 😢 🎉), kendi mesajını düzenleme/silme, çevrimiçi bilgisi, sohbet bazında bildirim kapatma.
- **İç talepler** (departmanlar arası): bir ya da birden çok departmana, istenirse ek kişilerle talep açılır; ilgili müşteri talebine bağlanabilir. Talep sayfasında departman değiştirme/ekleme, kişi ekleme/çıkarma, konu/öncelik, durum (Açık, İşlemde, Beklemede, Çözüldü). Her değişiklik talebin geçmişine yazılır. Çözülürken yazılan **çözüm notu**, "Bilgi bankası (çözülenler)" sekmesinde diğer departmanlar için aranabilir kalır. Talebi açan, eklenen kişiler ve talebin departmanlarının üyeleri görür; `admin.ekip.talepler` yetkisi hepsini görür.
- **Şirket yapısı**: departmanlar, alt departmanlar, unvanlarıyla üyeler; kişiye tıklayınca mesaj.
- **Departmanlar** / **Unvanlar** (`admin.ekip.departmanlar` yetkisi): departman ekle/düzenle (üst departman, renk, "müşteri destek departmanı", "iç talep alır"), üye ekle ve unvan ver. Unvanlar (Departman Yöneticisi, Departman Temsilcisi, Uzman, Personel; yenileri eklenebilir) "yönetici yetkisi" taşıyabilir.
  - "Müşteri destek departmanı" işaretli departmanlar Paymenter'ın talep departmanları ayarına otomatik yazılır; departman adı değişince açık müşteri talepleri de yeni ada geçer. İlk kurulumda mevcut talep departmanları Ekip departmanı olarak içeri alınır.
  - Yönetim > Departman talepleri sayfası, kişinin Ekip departman üyeliklerini de "departmanım" sayar.
- **Bildirimler**: üst çubukta zil (15 sn'de bir yoklar). Ses (açık/kapalı), masaüstü bildirimi (sekme arka plandayken) ve "Rahatsız etmeyin" kişi başına ayarlanır. Aynı sohbetten gelen mesajlar tek bildirimde toplanır; sohbeti o an açık olana bildirim gitmez. Bildirim üreten olaylar: mesaj, gruba eklenme, gönderi, yorum, iç talep (yeni, yanıt, durum, departman/kişi değişikliği), departmana eklenme, departmana yeni müşteri talebi, müşteri yanıtı (atanan kişiye, yoksa departmana), özel not.
- **Müşteri destek talebinde özel notlar**: talep sayfasının altında, müşterinin görmediği notlar (dosya eklenebilir, sabitlenebilir; kendi notunu düzenler/siler). Aynı bölümde "Departmana sor" (bağlı iç talep açar) ve bu talebe bağlı iç talepler listelenir.

Ekler `storage/app/ekip` altında herkese kapalı saklanır, `/admin/ekip/ek/{uuid}` adresinden yalnızca erişimi olan personele sunulur (Yönetim eklentisinin destek eki denetimleri uygulanır). Tablolar `ext_ekip_*`; eklenti kapatılıp kaldırılırsa geri alınır.

## Ek özellikler (Mevcut paketin özelliklerini değiştir)

Ortam değişkeni aşağıdakilerden biri olan yapılandırma seçenekleri paketin hakkının **üzerine eklenir**: `ek_disk_mb` (MB), `ek_dbs`, `ek_ftp`,
`ek_mailboxes`. Seçeneğin *yükseltilebilir* olması gerekir; değerin ortam değişkeni eklenecek miktardır. Sınırsız (0) haklar sınırsız kalır.

Örnek seçenekleri (disk, veritabanı, FTP hesabı, posta kutusu) örnek fiyatlarla kurmak için; var olanlara dokunmaz:

```bash
sudo -u www-data php lang/ek-ozellikler.php /var/www/paymenter
```

Artırma, ücreti ödenince uygulanır; azaltma dönem sonunda uygulanır, iade yapılmaz.
