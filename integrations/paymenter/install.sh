#!/bin/bash
# Hostpanel <-> Paymenter eklentilerini kurar / günceller.
# Kullanım (Paymenter sunucusunda, bu klasörün içinden):  sudo bash install.sh [/var/www/paymenter]
set -euo pipefail
P=${1:-/var/www/paymenter}
H=$(cd "$(dirname "$0")" && pwd)
ts=$(date +%Y%m%d%H%M)
tar czf "/root/paymenter-pre-hp-$ts.tgz" -C "$P" extensions themes lang 2>/dev/null || true

rm -rf "$P/extensions/Servers/Hostpanel"; cp -r "$H/Hostpanel" "$P/extensions/Servers/"
for g in HavaleEFT Iyzico PayTR; do rm -rf "$P/extensions/Gateways/$g"; cp -r "$H/Gateways/$g" "$P/extensions/Gateways/"; done
rm -rf "$P/extensions/Others/SiteEditor"; cp -r "$H/Others/SiteEditor" "$P/extensions/Others/"

# Tema: varsayılan temanın kopyası + Hostpanel dosyaları
rm -rf "$P/themes/hostpanel"; cp -r "$P/themes/default" "$P/themes/hostpanel"; cp -r "$H/theme/hostpanel/." "$P/themes/hostpanel/"

php "$H/lang/apply-tr.php" "$P"
chown -R www-data:www-data "$P/extensions" "$P/themes" "$P/lang"
cd "$P"
npm run build hostpanel >/dev/null
chown -R www-data:www-data public/hostpanel
sudo -u www-data php artisan optimize:clear >/dev/null
systemctl restart paymenter php8.3-fpm 2>/dev/null || true
echo "Tamam. Yönetim > Ayarlar > Tema bölümünden 'Hostpanel' temasını, Extensions bölümünden 'Site düzenleyici'yi etkinleştirin."
