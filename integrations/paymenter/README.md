# Paymenter entegrasyonu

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
  (`disk_mb`, `max_sites`, `max_mailboxes`, `mail`, `mail_quota_mb`, `php`) siparişteki seçim ürün ayarının yerine geçer.
