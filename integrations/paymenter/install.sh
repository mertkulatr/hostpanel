#!/bin/bash
# Hostpanel <-> Paymenter eklentilerini kurar / günceller.
# Kullanım (Paymenter sunucusunda, bu klasörün içinden):  sudo bash install.sh [/var/www/paymenter]
set -euo pipefail
P=${1:-/var/www/paymenter}
H=$(cd "$(dirname "$0")" && pwd)
ts=$(date +%Y%m%d%H%M)
tar czf "/root/paymenter-pre-hp-$ts.tgz" -C "$P" extensions themes lang app/Models/Service.php app/Models/User.php app/Classes/Price.php 2>/dev/null || true

rm -rf "$P/extensions/Servers/Hostpanel"; cp -r "$H/Hostpanel" "$P/extensions/Servers/"
for g in HavaleEFT Iyzico PayTR; do rm -rf "$P/extensions/Gateways/$g"; cp -r "$H/Gateways/$g" "$P/extensions/Gateways/"; done
for o in SiteEditor Yonetim Yasal Ekip; do rm -rf "$P/extensions/Others/$o"; cp -r "$H/Others/$o" "$P/extensions/Others/"; done

# Tema: varsayılan temanın kopyası + Hostpanel dosyaları
rm -rf "$P/themes/hostpanel"; cp -r "$P/themes/default" "$P/themes/hostpanel"; cp -r "$H/theme/hostpanel/." "$P/themes/hostpanel/"
# SEO: ürün sayfasında ürün adı sayfanın h1 başlığı olur
sed -i 's|<h2 class="text-3xl font-bold">{{ \$product->name }}</h2>|<h1 class="text-3xl font-bold">{{ $product->name }}</h1>|' "$P/themes/hostpanel/views/products/show.blade.php"
# Demo modunda ürün sayfasındaki satın alma düğmeleri gizlenir (Yonetim/Demo.php)
sed -i 's/@if (\$product->stock !== 0 \&\& \$product->price()->available)/@if (!\\Paymenter\\Extensions\\Others\\Yonetim\\Demo::aktif() \&\& $product->stock !== 0 \&\& $product->price()->available)/' "$P/themes/hostpanel/views/products/show.blade.php"
sed -i "s/@if(!config('settings.registration_disabled', false))/@if(!config('settings.registration_disabled', false) \&\& !\\\\Paymenter\\\\Extensions\\\\Others\\\\Yonetim\\\\Demo::aktif())/" "$P/themes/hostpanel/views/auth/login.blade.php"
# HostPanel logosu, favicon ve paylaşım görseli (public/marka); robots.txt artık uygulamadan gelir (Yonetim/Seo.php)
rm -rf "$P/public/marka"; cp -r "$H/marka" "$P/public/marka"
if [ -f "$P/public/robots.txt" ]; then mv "$P/public/robots.txt" "/root/paymenter-robots.txt.pre-hp-$ts"; fi
# tarihler Türkçe ay adlarıyla (13 Ara 2026)
grep -rlE "format\('(d M Y|M d, Y)" "$P/themes/hostpanel/views" | xargs -r sed -i -E "s/->format\('(d M Y( H:i)?|M d, Y)'\)/->translatedFormat('d M Y\2')/g"
# vergi oranı Türkçe biçimde: "KDV (%20)"
grep -rlE "rate \}\}%\)" "$P/themes/hostpanel/views" | xargs -r sed -i -E 's/\(\{\{ ?(\\App\\Classes\\Settings::tax\(\)->rate|\$invoice->tax->rate) ?\}\}%\)/(%{{ +\1 }})/g'

php "$H/lang/apply-tr.php" "$P"
# www-data /root altını okuyamaz: betik geçici kopyadan çalıştırılır
t=$(mktemp --suffix=.php); cp "$H/lang/apply-mail-tr.php" "$t"; chmod 644 "$t"
sudo -u www-data php "$t" "$P" >/dev/null; rm -f "$t"
# hizmet faturası kalem tarihleri Türkçe (çekirdek: app/Models/Service.php, güncellemeden sonra yeniden uygulanır)
sed -i "s/->format('M d, Y')/->translatedFormat('d M Y')/g" "$P/app/Models/Service.php"
# fiyat metinleri Türkçe (çekirdek: app/Classes/Price.php)
sed -i -e "s/return 'Free';/return 'Ücretsiz';/" -e "s/return 'Not available in your currency';/return 'Bu para biriminde fiyat yok';/" "$P/app/Classes/Price.php"
# profil resmi Gravatar'dan alınmaz: müşterinin e-posta özeti ve IP'si yurt dışına gitmesin (çekirdek: app/Models/User.php)
sed -i "s#'https://www.gravatar.com/avatar/' \. .*,\$#\\\\Paymenter\\\\Extensions\\\\Others\\\\Yonetim\\\\Avatar::svg(\$this->first_name, \$this->last_name),#" "$P/app/Models/User.php"
chown -R www-data:www-data "$P/extensions" "$P/themes" "$P/lang"
cd "$P"
npm run build hostpanel >/dev/null
chown -R www-data:www-data public/hostpanel public/marka
sudo -u www-data php artisan optimize:clear >/dev/null
# eklentiler etkin + yeni tablolar (ör. Yasal metinler)
t=$(mktemp --suffix=.php); cp "$H/lang/eklentiler.php" "$t"; chmod 644 "$t"
sudo -u www-data php "$t" "$P"; rm -f "$t"
systemctl restart paymenter php8.3-fpm 2>/dev/null || true
echo "Tamam: eklentiler, tema ve Türkçe güncellendi. (Boş sunucuya tam kurulum için kur.sh; ilk kurulumda bir kez lang/kur-ayarlar.php ve lang/setup-hosting.php çalışır.)"
