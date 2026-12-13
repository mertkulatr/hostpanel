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
for o in SiteEditor Yonetim; do rm -rf "$P/extensions/Others/$o"; cp -r "$H/Others/$o" "$P/extensions/Others/"; done

# Tema: varsayılan temanın kopyası + Hostpanel dosyaları
rm -rf "$P/themes/hostpanel"; cp -r "$P/themes/default" "$P/themes/hostpanel"; cp -r "$H/theme/hostpanel/." "$P/themes/hostpanel/"
# tarihler Türkçe ay adlarıyla (13 Ara 2026)
grep -rlE "format\('(d M Y|M d, Y)" "$P/themes/hostpanel/views" | xargs -r sed -i -E "s/->format\('(d M Y( H:i)?|M d, Y)'\)/->translatedFormat('d M Y\2')/g"

php "$H/lang/apply-tr.php" "$P"
sudo -u www-data php "$H/lang/apply-mail-tr.php" "$P" >/dev/null
chown -R www-data:www-data "$P/extensions" "$P/themes" "$P/lang"
cd "$P"
npm run build hostpanel >/dev/null
chown -R www-data:www-data public/hostpanel
sudo -u www-data php artisan optimize:clear >/dev/null
systemctl restart paymenter php8.3-fpm 2>/dev/null || true
echo "Tamam. Yönetim > Ayarlar > Tema bölümünden 'Hostpanel' temasını, Extensions bölümünden 'Site düzenleyici' ve 'Türkçe yönetim' eklentilerini etkinleştirin. Yönetici girişi: /yonetim"
