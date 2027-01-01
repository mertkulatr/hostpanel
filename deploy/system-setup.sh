#!/usr/bin/env bash
# Idempotent sistem kurulumu: phpMyAdmin, panel nginx vhost (+SSL), fail2ban.
# Ayarlar /etc/hostpanel/hostpanel.conf dosyasından okunur (install.sh oluşturur).
# Değiştirilen her dosyanın önce yedeği alınır: /var/backups/hostpanel/_system/<zaman>/
#   sudo bash deploy/system-setup.sh               # hepsini uygula
#   sudo bash deploy/system-setup.sh --vhost       # yalnızca panelin nginx dosyasını yenile (deploy.sh de çağırır)
#   sudo bash deploy/system-setup.sh --rename      # PANEL_DOMAIN değişti: yeni adresi aç, eskisini yönlendir
#   sudo bash deploy/system-setup.sh --panel-ssl   # panel için Let's Encrypt sertifikasını (yeniden) dene
set -euo pipefail
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CONF=/etc/hostpanel/hostpanel.conf
TS=$(date +%Y%m%d-%H%M%S)
B=/var/backups/hostpanel/_system/$TS
PMA_VER=5.2.3
PMA_SHA256=57881348297c4412f86c410547cf76b4d8a236574dd2c6b7d6a2beebe7fc44e3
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

retire_old_vhosts() {
  # Panelin adresi değiştiyse eski adresin dosyası yenisiyle çakışır (aynı hız sınırı bölgeleri).
  # Eski adres yalnızca yeni adrese yönlendirir; adı korunur ki müşteri site olarak ekleyemesin.
  local f old c prot
  RETIRED=()
  for f in /etc/nginx/sites-available/*; do
    old=$(basename "$f")
    [ -f "$f" ] && [ "$old" != "$PANEL_DOMAIN" ] || continue
    head -1 "$f" | grep -q '^# hostpanel paneli - deploy/system-setup.sh' || continue
    bk "$f"; cp -a "$f" "$B/eski-$old"; RETIRED+=("$old")
    c=/etc/letsencrypt/live/$old
    {
      echo "# hostpanel eski panel adresi - yeni adrese yonlendirir (deploy/system-setup.sh)"
      echo "server {"
      echo "    listen 80;"; echo "    listen [::]:80;"
      if [ -s "$c/fullchain.pem" ]; then
        echo "    listen 443 ssl;"; echo "    listen [::]:443 ssl;"
        echo "    ssl_certificate $c/fullchain.pem;"; echo "    ssl_certificate_key $c/privkey.pem;"
        echo "    include /etc/letsencrypt/options-ssl-nginx.conf;"
        echo "    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;"
      fi
      echo "    server_name $old;"; echo "    server_tokens off;"
      echo "    location ^~ /.well-known/acme-challenge/ { root /var/lib/hostpanel-acme; }"
      if [ -s "$c/fullchain.pem" ]; then
        # öteki paneller ve müşteri paneli eski adresle bağlanmayı sürdürebilsin (anahtar yalnızca HTTPS'te kabul edilir)
        echo "    location ^~ /api/ {"
        echo '        if ($scheme = http) { return 403; }'
        echo "        limit_req zone=hp_api burst=60 nodelay;"; echo "        limit_req_status 429;"
        echo "        client_max_body_size 1m;"; echo "        proxy_read_timeout 900;"
        echo "        proxy_pass http://unix:/run/hostpanel-web/panel.sock;"
        echo '        proxy_set_header Host $host;'; echo '        proxy_set_header X-Forwarded-For $remote_addr;'
        echo "        proxy_set_header X-Forwarded-Proto https;"
        echo "    }"
      fi
      echo "    location / { return 302 https://$PANEL_DOMAIN\$request_uri; }"
      echo "}"
    } > "$f.new"
    chmod 644 "$f.new"; mv "$f.new" "$f"
    prot=" ${PROTECTED:-} "
    case "$prot" in *" $old "*) ;; *) PROTECTED="${PROTECTED:+$PROTECTED }$old"; set_conf PROTECTED "\"$PROTECTED\"";; esac
    echo "   eski adres $old artık $PANEL_DOMAIN adresine yönlendiriyor"
  done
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
  retire_old_vhosts
  if nginx -t 2>/dev/null; then systemctl reload nginx; echo "   nginx yeniden yüklendi ($cert)"
  else
    warn "nginx -t hatası, eski dosya geri yüklendi"; nginx -t || true
    if [ -s "$B/vhost.prev" ]; then cp "$B/vhost.prev" "$V"; else rm -f "$V" "/etc/nginx/sites-enabled/$PANEL_DOMAIN"; fi
    for old in "${RETIRED[@]}"; do cp -a "$B/eski-$old" "/etc/nginx/sites-available/$old"; done
    exit 1
  fi
}

panel_ssl() {
  say "Panel için Let's Encrypt sertifikası: $PANEL_DOMAIN"
  local email=() log; log=$(mktemp)
  if [ -n "${ADMIN_EMAIL:-}" ]; then email=(--email "$ADMIN_EMAIL"); else email=(--register-unsafely-without-email); fi
  if certbot certonly --webroot -w /var/lib/hostpanel-acme -d "$PANEL_DOMAIN" --cert-name "$PANEL_DOMAIN" \
       --non-interactive --agree-tos --keep-until-expiring "${email[@]}" \
       --deploy-hook "systemctl reload nginx" >"$log" 2>&1; then
    set_conf PANEL_CERT letsencrypt; PANEL_CERT=letsencrypt
    render_vhost
    echo "   Sertifika alındı."
  else
    set_conf PANEL_CERT selfsigned; PANEL_CERT=selfsigned
    render_vhost
    warn "Let's Encrypt alınamadı (DNS $PANEL_DOMAIN -> bu sunucu mu, 80 portu açık mı?)."
    tail -5 "$log" | sed 's/^/   /'
    warn "Geçici olarak kendinden imzalı sertifika kullanılıyor. DNS hazır olunca:"
    echo "   sudo bash $SRC/system-setup.sh --panel-ssl"
  fi
  rm -f "$log"
}

if [ "${1:-}" = "--vhost" ]; then
  # yalnızca bu betiğin ürettiği dosya yenilenir; elle kurulmuş bir panel dosyasına dokunulmaz
  head -1 "/etc/nginx/sites-available/$PANEL_DOMAIN" 2>/dev/null | grep -q '^# hostpanel paneli - deploy/system-setup.sh' || exit 0
  render_vhost; exit 0
fi

if [ "${1:-}" = "--rename" ]; then   # panelden adres değişikliği (helper/hp_addr.py): sertifika alınmış, PANEL_DOMAIN yazılmıştır
  render_vhost; exit 0
fi

if [ "${1:-}" = "--panel-ssl" ]; then
  ssl_support_files; render_vhost; panel_ssl; exit 0
fi

say "1/3 phpMyAdmin $PMA_VER (PHP $PANEL_PHP)"
id hppma >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hppma
install -d -o hppma -g hppma -m 700 /var/lib/hostpanel-pma /var/lib/hostpanel-pma/sessions /var/lib/hostpanel-pma/tmp
install -d -o root -g hppma -m 750 /etc/hostpanel/pma
if [ ! -s /usr/share/hostpanel-pma/index.php ] || ! grep -qx "$PMA_VER" /usr/share/hostpanel-pma/.hp-version 2>/dev/null; then
  tmp=$(mktemp -d)
  curl -fsSL -m 180 -o "$tmp/pma.tar.xz" "https://files.phpmyadmin.net/phpMyAdmin/${PMA_VER}/phpMyAdmin-${PMA_VER}-all-languages.tar.xz"
  echo "$PMA_SHA256  $tmp/pma.tar.xz" | sha256sum -c --quiet - || { warn "phpMyAdmin indirmesi doğrulanamadı"; rm -rf "$tmp"; exit 1; }
  tar xJf "$tmp/pma.tar.xz" -C "$tmp"
  rm -rf "$tmp/phpMyAdmin-${PMA_VER}-all-languages/setup"   # web kurulum sihirbazı gerekmez
  [ -d /usr/share/hostpanel-pma ] && { bk /usr/share/hostpanel-pma/.hp-version; rm -rf /usr/share/hostpanel-pma.old; mv /usr/share/hostpanel-pma /usr/share/hostpanel-pma.old; }
  mv "$tmp/phpMyAdmin-${PMA_VER}-all-languages" /usr/share/hostpanel-pma
  chown -R root:root /usr/share/hostpanel-pma; chmod -R u=rwX,go=rX /usr/share/hostpanel-pma
  echo "$PMA_VER" > /usr/share/hostpanel-pma/.hp-version
  rm -rf "$tmp" /usr/share/hostpanel-pma.old
fi
# yapılandırma: çerez şifreleme anahtarı bir kez üretilir, güncellemede korunur
[ -s /etc/hostpanel/pma/secret ] || { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > /etc/hostpanel/pma/secret; }
chown root:hppma /etc/hostpanel/pma/secret; chmod 640 /etc/hostpanel/pma/secret
cat > /usr/share/hostpanel-pma/config.inc.php <<'PHP'
<?php
// Hostpanel tarafından üretilir (deploy/system-setup.sh); elle değiştirme.
declare(strict_types=1);
$cfg['blowfish_secret'] = sodium_hex2bin(trim(file_get_contents('/etc/hostpanel/pma/secret')));
$cfg['Servers'][1]['auth_type'] = 'cookie';
$cfg['Servers'][1]['host'] = 'localhost';
$cfg['Servers'][1]['compress'] = false;
$cfg['Servers'][1]['AllowNoPassword'] = false;
$cfg['Servers'][1]['AllowRoot'] = false;
$cfg['AllowArbitraryServer'] = false;
$cfg['DefaultLang'] = 'tr';
$cfg['TempDir'] = '/var/lib/hostpanel-pma/tmp';
$cfg['UploadDir'] = '';
$cfg['SaveDir'] = '';
$cfg['VersionCheck'] = false;
$cfg['SendErrorReports'] = 'never';
$cfg['ShowServerInfo'] = false;
$cfg['ShowPhpInfo'] = false;
$cfg['LoginCookieValidity'] = 3600;
$cfg['PmaAbsoluteUri'] = '';
$cfg['ThemeDefault'] = 'pmahomme';
PHP
chmod 644 /usr/share/hostpanel-pma/config.inc.php
# eski Adminer kurulumunu kaldır
for other in /etc/php/*/fpm/pool.d/hpadminer.conf; do
  [ -e "$other" ] && { bk "$other"; rm -f "$other"; systemctl reload "php$(echo "$other" | cut -d/ -f4)-fpm" || true; }
done
rm -rf /usr/share/hostpanel-adminer /var/lib/hostpanel-adminer
id hpadminer >/dev/null 2>&1 && userdel hpadminer 2>/dev/null || true
P=/etc/php/$PANEL_PHP/fpm/pool.d/hppma.conf
for other in /etc/php/*/fpm/pool.d/hppma.conf; do   # sürüm değiştiyse eski havuzu kaldır
  [ -e "$other" ] && [ "$other" != "$P" ] && { bk "$other"; rm -f "$other"; systemctl reload "php$(echo "$other" | cut -d/ -f4)-fpm" || true; }
done
bk "$P"
sed "s|__PHP__|$PANEL_PHP|g" "$SRC/php/hppma.conf.tmpl" > "$P"; chmod 644 "$P"
"php-fpm$PANEL_PHP" -t 2>/dev/null
systemctl reload "php$PANEL_PHP-fpm"
echo "   phpMyAdmin hazır (/veritabani/, yalnızca panel oturumuyla)"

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
SELF_IPS=$(ip -o addr show scope global | awk '{sub("/.*","",$4); print $4}' | sort -u | tr '\n' ' ')
sed "s|__TRUSTED_IPS__|$TRUSTED_IPS|; s|__SELF__|$SELF_IPS|; s| *$||" "$SRC/fail2ban/hostpanel-jail.local.tmpl" > /etc/fail2ban/jail.d/hostpanel.local
chmod 644 /etc/fail2ban/jail.d/hostpanel.local
# Henüz hiç site yoksa log deseni boş kalır ve jail başlamaz; boş bir log dosyası bunu önler.
[ -n "$(ls /var/log/nginx/*.access.log 2>/dev/null)" ] || install -m 640 -o www-data -g adm /dev/null /var/log/nginx/_hostpanel.access.log
# Web kayıtlarında ziyaretçi IP'leri var: klasöre yalnızca root ve nginx girer, bir sitenin kullanıcısı başka sitenin kaydını okuyamaz.
dpkg-statoverride --list /var/log/nginx >/dev/null || dpkg-statoverride --update --add root www-data 750 /var/log/nginx
fail2ban-client -t >/dev/null
systemctl enable --now fail2ban >/dev/null 2>&1
systemctl restart fail2ban; sleep 2
fail2ban-client status | sed 's/^/   /'
say "Sistem kurulumu tamam. Yedek: $B"
