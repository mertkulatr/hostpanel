#!/usr/bin/env bash
# Panel adresi değişince üretilen nginx ayarı. Kendi bağlama ve ağ alanında çalışır: /etc'nin geçici kopyası değişir, canlı nginx'e dokunulmaz.
set -uo pipefail
if [ "${1:-}" != ic ]; then exec unshare -m -n bash "$0" ic; fi
SRC=$(cd "$(dirname "$0")/.." && pwd); rc=0
mount --make-rprivate /
W=$(mktemp -d); mount -t tmpfs tmpfs "$W"; mkdir "$W"/{etc,ework,bak,bin,log,acme}
trap 'nginx -s stop 2>/dev/null; sleep 0.3; cd /; umount -l /etc /var/backups /var/log/nginx /var/lib/hostpanel-acme 2>/dev/null; umount -l "$W"; rmdir "$W"' EXIT
mount -t overlay overlay -o lowerdir=/etc,upperdir="$W/etc",workdir="$W/ework" /etc
mkdir -p "$W/bak/hostpanel/_system"; mount --bind "$W/bak" /var/backups
mount --bind "$W/log" /var/log/nginx; mount --bind "$W/acme" /var/lib/hostpanel-acme
printf '#!/bin/sh\nexit 0\n' > "$W/bin/systemctl"; chmod +x "$W/bin/systemctl"; export PATH="$W/bin:$PATH"
sed -i "s#^pid .*#pid $W/nginx.pid;#" /etc/nginx/nginx.conf; grep -q "^pid $W/" /etc/nginx/nginx.conf || exit 1   # canlı nginx'in süreç dosyası kullanılmasın
ip link set lo up
. /etc/hostpanel/hostpanel.conf; OLD=$PANEL_DOMAIN; NEW=yeni-panel.example.com; C=/etc/letsencrypt/live
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1 -> [$2] beklenen [$3]"; rc=1; fi; }
get() { curl -sk -m 8 -o /dev/null -w "$2" --resolve "$3:443:127.0.0.1" --resolve "$3:80:127.0.0.1" "$1"; }
[ -s "$C/$OLD/fullchain.pem" ] || { echo "atlandi: panelin Let's Encrypt sertifikasi yok"; exit 0; }
mkdir -p "$C/$NEW"; cp -L "$C/$OLD/fullchain.pem" "$C/$OLD/privkey.pem" "$C/$NEW/"
sed -i "s/^PANEL_DOMAIN=.*/PANEL_DOMAIN=$NEW/" /etc/hostpanel/hostpanel.conf
bash "$SRC/deploy/system-setup.sh" --rename > "$W/out" 2>&1; check "gecis betigi" $? 0; [ $rc = 0 ] || cat "$W/out"
nginx 2> "$W/err" || { cat "$W/err"; exit 1; }
check "yeni ad paneli acar" "$(get https://$NEW/login '%{http_code}' $NEW)" 200
check "eski ad ayni sayfanin yeni adresine yonlendirir" "$(get "https://$OLD/jobs?x=1" '%{http_code} %{redirect_url}' $OLD)" "302 https://$NEW/jobs?x=1"
check "eski adda API calisir (anahtar ister)" "$(get https://$OLD/api/v1/ping '%{http_code}' $OLD)" 401
check "eski adda sifresiz HTTP uzerinden API kapali" "$(get http://$OLD/api/v1/ping '%{http_code}' $OLD)" 403
check "eski ad korumali listede" "$(grep -c "^PROTECTED=.*$OLD" /etc/hostpanel/hostpanel.conf)" 1
sed -i "s/^PANEL_DOMAIN=.*/PANEL_DOMAIN=$OLD/" /etc/hostpanel/hostpanel.conf
bash "$SRC/deploy/system-setup.sh" --rename > "$W/out" 2>&1; check "geri donus betigi" $? 0
nginx -s reload; sleep 1
check "geri donunce eski ad yeniden panel" "$(get https://$OLD/login '%{http_code}' $OLD)" 200
check "geri donunce oteki ad yonlendirir" "$(get https://$NEW/ '%{redirect_url}' $NEW)" "https://$OLD/"
exit $rc
