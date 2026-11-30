#!/usr/bin/env bash
# Idempotent sistem kurulumu: Adminer, panel nginx vhost (+SSL), fail2ban.
# Ayarlar /etc/hostpanel/hostpanel.conf dosyasından okunur (install.sh oluşturur).
# Değiştirilen her dosyanın önce yedeği alınır: /var/backups/hostpanel/_system/<zaman>/
#   sudo bash deploy/system-setup.sh               # hepsini uygula
#   sudo bash deploy/system-setup.sh --panel-ssl   # panel için Let's Encrypt sertifikasını (yeniden) dene
set -euo pipefail
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONF=/etc/hostpanel/hostpanel.conf
TS=$(date +%Y%m%d-%H%M%S)
B=/var/backups/hostpanel/_system/$TS
ADMINER_VER=5.4.1
say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }
[ -r "$CONF" ] || { echo "$CONF yok (önce install.sh)"; exit 1; }
# shellcheck disable=SC1090
. "$CONF"
: "${PANEL_DOMAIN:?PANEL_DOMAIN tanımlı değil}"
PANEL_PHP=${PANEL_PHP:-8.3}
PANEL_CERT=${PANEL_CERT:-letsencrypt}
TRUSTED_IPS=${TRUSTED_IPS:-}
mkdir -p "$B"; chmod 700 /var/backups/hostpanel /var/backups/hostpanel/_system
bk() { for f in "$@"; do [ -e "$f" ] && cp -a --parents "$f" "$B/" || true; done; }

set_conf() {  # set_conf KEY VALUE
  if grep -q "^$1=" "$CONF"; then sed -i "s|^$1=.*|$1=$2|" "$CONF"; else echo "$1=$2" >> "$CONF"; fi
}

ssl_support_files() {
  # Site ve panel vhost'larının include ettiği ortak TLS ayarları (certbot paketinden).
  mkdir -p /etc/letsencrypt
  if [ ! -s /etc/letsencrypt/options-ssl-nginx.conf ]; then
    f=$(find /usr/lib/python3/dist-packages -path '*certbot_nginx*' -name options-ssl-nginx.conf 2>/dev/null | head -1)
    if [ -n "$f" ]; then cp "$f" /etc/letsencrypt/options-ssl-nginx.conf
    else cat > /etc/letsencrypt/options-ssl-nginx.conf <<'EOF'
ssl_session_cache shared:le_nginx_SSL:10m;
ssl_session_timeout 1440m;
ssl_session_tickets off;
ssl_protocols TLSv1.2 TLSv1.3;
ssl_prefer_server_ciphers off;
ssl_ciphers "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:DHE-RSA-AES128-GCM-SHA256:DHE-RSA-AES256-GCM-SHA384";
EOF
    fi
  fi
  if [ ! -s /etc/letsencrypt/ssl-dhparams.pem ]; then
    f=$(find /usr/lib/python3/dist-packages/certbot -name ssl-dhparams.pem 2>/dev/null | head -1)
    if [ -n "$f" ]; then cp "$f" /etc/letsencrypt/ssl-dhparams.pem
    else openssl dhparam -out /etc/letsencrypt/ssl-dhparams.pem 2048 2>/dev/null; fi
  fi
}

self_signed() {
  install -d -m 700 /etc/hostpanel/ssl
  if [ ! -s /etc/hostpanel/ssl/panel.crt ]; then
    openssl req -x509 -nodes -newkey rsa:2048 -days 3650 -subj "/CN=$PANEL_DOMAIN" \
      -addext "subjectAltName=DNS:$PANEL_DOMAIN" \
      -keyout /etc/hostpanel/ssl/panel.key -out /etc/hostpanel/ssl/panel.crt 2>/dev/null
    chmod 600 /etc/hostpanel/ssl/panel.key
  fi
}

render_vhost() {
  local cert key V
  if [ "$PANEL_CERT" = letsencrypt ] && [ -s "/etc/letsencrypt/live/$PANEL_DOMAIN/fullchain.pem" ]; then
    cert=/etc/letsencrypt/live/$PANEL_DOMAIN/fullchain.pem; key=/etc/letsencrypt/live/$PANEL_DOMAIN/privkey.pem
  else
    self_signed; cert=/etc/hostpanel/ssl/panel.crt; key=/etc/hostpanel/ssl/panel.key
  fi
  install -d -m 755 /var/lib/hostpanel-acme
  V=/etc/nginx/sites-available/$PANEL_DOMAIN
  bk "$V"
  [ -e "$V" ] && cp "$V" "$B/vhost.prev" || : > "$B/vhost.prev"
  sed -e "s|__DOMAIN__|$PANEL_DOMAIN|g" -e "s|__CERT__|$cert|" -e "s|__KEY__|$key|" \
      -e "s|__PHP__|$PANEL_PHP|g" "$SRC/nginx/panel.conf.tmpl" > "$V.new"
  chmod 644 "$V.new"; mv "$V.new" "$V"
  ln -sfn "$V" "/etc/nginx/sites-enabled/$PANEL_DOMAIN"
  if nginx -t 2>/dev/null; then systemctl reload nginx; echo "   nginx yeniden yüklendi ($cert)"
  else
    warn "nginx -t hatası, eski dosya geri yüklendi"; nginx -t || true
    if [ -s "$B/vhost.prev" ]; then cp "$B/vhost.prev" "$V"; else rm -f "$V" "/etc/nginx/sites-enabled/$PANEL_DOMAIN"; fi
    exit 1
  fi
}

panel_ssl() {
  say "Panel için Let's Encrypt sertifikası: $PANEL_DOMAIN"
  local email=()
  if [ -n "${ADMIN_EMAIL:-}" ]; then email=(--email "$ADMIN_EMAIL"); else email=(--register-unsafely-without-email); fi
  if certbot certonly --webroot -w /var/lib/hostpanel-acme -d "$PANEL_DOMAIN" --cert-name "$PANEL_DOMAIN" \
       --non-interactive --agree-tos --keep-until-expiring "${email[@]}" \
       --deploy-hook "systemctl reload nginx" >/tmp/hp-certbot.log 2>&1; then
    set_conf PANEL_CERT letsencrypt; PANEL_CERT=letsencrypt
    render_vhost
    echo "   Sertifika alındı."
  else
    set_conf PANEL_CERT selfsigned; PANEL_CERT=selfsigned
    render_vhost
    warn "Let's Encrypt alınamadı (DNS $PANEL_DOMAIN -> bu sunucu mu, 80 portu açık mı?)."
    tail -5 /tmp/hp-certbot.log | sed 's/^/   /'
    warn "Geçici olarak kendinden imzalı sertifika kullanılıyor. DNS hazır olunca:"
    echo "   sudo bash $SRC/system-setup.sh --panel-ssl"
  fi
}

if [ "${1:-}" = "--panel-ssl" ]; then
  ssl_support_files; render_vhost; panel_ssl; exit 0
fi

say "1/3 Adminer $ADMINER_VER (PHP $PANEL_PHP)"
id hpadminer >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hpadminer
install -d -o root -g root -m 755 /usr/share/hostpanel-adminer
install -d -o hpadminer -g hpadminer -m 700 /var/lib/hostpanel-adminer /var/lib/hostpanel-adminer/sessions /var/lib/hostpanel-adminer/tmp
if [ ! -s /usr/share/hostpanel-adminer/index.php ] || ! grep -q "$ADMINER_VER" /usr/share/hostpanel-adminer/.version 2>/dev/null; then
  tmp=$(mktemp)
  curl -fsSL -m 60 -o "$tmp" "https://github.com/vrana/adminer/releases/download/v${ADMINER_VER}/adminer-${ADMINER_VER}-mysql.php"
  head -c 5 "$tmp" | grep -q '<?php' || { warn "Adminer indirmesi geçersiz"; exit 1; }
  install -o root -g root -m 644 "$tmp" /usr/share/hostpanel-adminer/index.php; rm -f "$tmp"
  echo "$ADMINER_VER" > /usr/share/hostpanel-adminer/.version
fi
P=/etc/php/$PANEL_PHP/fpm/pool.d/hpadminer.conf
for other in /etc/php/*/fpm/pool.d/hpadminer.conf; do   # sürüm değiştiyse eski havuzu kaldır
  [ -e "$other" ] && [ "$other" != "$P" ] && { bk "$other"; rm -f "$other"; systemctl reload "php$(echo "$other" | cut -d/ -f4)-fpm" || true; }
done
bk "$P"
sed "s|__PHP__|$PANEL_PHP|g" "$SRC/php/hpadminer.conf.tmpl" > "$P"; chmod 644 "$P"
"php-fpm$PANEL_PHP" -t 2>/dev/null
systemctl reload "php$PANEL_PHP-fpm"
echo "   Adminer hazır (/adminer/, yalnızca panel oturumuyla)"

say "2/3 Panel nginx yapılandırması ($PANEL_DOMAIN)"
ssl_support_files
render_vhost

say "3/3 fail2ban"
if ! dpkg -s fail2ban >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -q --no-install-recommends fail2ban python3-systemd >/dev/null
fi
bk /etc/fail2ban/jail.d/hostpanel.local /etc/fail2ban/filter.d/hostpanel.conf /etc/fail2ban/filter.d/hostpanel-scan.conf
install -m 644 "$SRC/fail2ban/hostpanel-filter.conf" /etc/fail2ban/filter.d/hostpanel.conf
install -m 644 "$SRC/fail2ban/hostpanel-scan-filter.conf" /etc/fail2ban/filter.d/hostpanel-scan.conf
sed "s|__TRUSTED_IPS__|$TRUSTED_IPS|; s| *$||" "$SRC/fail2ban/hostpanel-jail.local.tmpl" > /etc/fail2ban/jail.d/hostpanel.local
chmod 644 /etc/fail2ban/jail.d/hostpanel.local
# Henüz hiç site yoksa log deseni boş kalır ve jail başlamaz; boş bir log dosyası bunu önler.
[ -n "$(ls /var/log/nginx/*.access.log 2>/dev/null)" ] || install -m 640 -o www-data -g adm /dev/null /var/log/nginx/_hostpanel.access.log
fail2ban-client -t >/dev/null
systemctl enable --now fail2ban >/dev/null 2>&1
systemctl restart fail2ban; sleep 2
fail2ban-client status | sed 's/^/   /'
say "Sistem kurulumu tamam. Yedek: $B"
