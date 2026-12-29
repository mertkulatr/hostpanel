#!/usr/bin/env bash
# Hostpanel'i temiz bir sunucuya kurar (Ubuntu 24.04 / 22.04, Debian 12 / 13).
# Genelde depo kökündeki install.sh tarafından çağrılır:
#   curl -fsSL https://raw.githubusercontent.com/<kullanici>/hostpanel/main/install.sh | sudo bash -s -- --domain panel.ornek.com
#
# Seçenekler:
#   --domain ALAN        Panelin adresi (zorunlu; DNS A kaydı bu sunucuyu göstermeli)
#   --email ADRES        Let's Encrypt bildirimleri için e-posta (isteğe bağlı)
#   --admin AD           İlk yönetici kullanıcı adı (varsayılan: admin)
#   --php "8.3 8.4"      Kurulacak PHP sürümleri (varsayılan: 8.1 8.2 8.3 8.4)
#   --trusted-ips "..."  fail2ban'ın asla engellemeyeceği IP/ağlar (ör. "203.0.113.5 10.0.0.0/8")
#   --no-ssl             Let's Encrypt deneme, kendinden imzalı sertifika kullan
#
# Kurulu bir sunucuda tekrar çalıştırılırsa yalnızca güncelleme (deploy.sh) yapar.
set -euo pipefail
SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DST=/opt/hostpanel
CONF=/etc/hostpanel/hostpanel.conf
DOMAIN="" EMAIL="" ADMIN=admin PHPS="8.1 8.2 8.3 8.4" TRUSTED="" SSL=1
say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31mHATA: %s\033[0m\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=${2:-}; shift 2 ;;
    --email) EMAIL=${2:-}; shift 2 ;;
    --admin) ADMIN=${2:-}; shift 2 ;;
    --php) PHPS=${2:-}; shift 2 ;;
    --trusted-ips) TRUSTED=${2:-}; shift 2 ;;
    --no-ssl) SSL=0; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) die "bilinmeyen seçenek: $1 (--help)" ;;
  esac
done

[ "$(id -u)" = 0 ] || die "root olarak çalıştır (sudo)"

if [ -s "$DST/data/panel.db" ] && [ -r "$CONF" ]; then
  say "Hostpanel zaten kurulu; güncelleniyor"
  exec bash "$SRC/deploy/deploy.sh"
fi

DOMAIN=$(echo "$DOMAIN" | tr 'A-Z' 'a-z')
[[ "$DOMAIN" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] || die "--domain panel.ornek.com biçiminde bir alan adı ver"
[[ "$ADMIN" =~ ^[a-z][a-z0-9_.-]{2,31}$ ]] || die "--admin geçersiz"
[ -z "$EMAIL" ] || [[ "$EMAIL" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || die "--email geçersiz"
for v in $PHPS; do [[ "$v" =~ ^8\.[1-4]$ ]] || die "desteklenen PHP sürümleri: 8.1 8.2 8.3 8.4"; done
for ip in $TRUSTED; do [[ "$ip" =~ ^[0-9a-fA-F.:/]+$ ]] || die "geçersiz --trusted-ips: $ip"; done

. /etc/os-release
case "$ID:$VERSION_ID" in
  ubuntu:24.04) NATIVE=8.3 ;; ubuntu:22.04) NATIVE=8.1 ;;
  debian:12) NATIVE=8.2 ;; debian:13) NATIVE=8.4 ;;
  *) die "desteklenmeyen sistem: $PRETTY_NAME (Ubuntu 22.04/24.04, Debian 12/13)" ;;
esac
if systemctl is-active --quiet apache2 2>/dev/null; then
  die "apache2 çalışıyor; Hostpanel nginx kullanır. Önce apache2'yi durdur/kaldır."
fi
TOTAL_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
[ "$TOTAL_MB" -ge 900 ] || warn "RAM ${TOTAL_MB} MB; en az 1 GB önerilir."

export DEBIAN_FRONTEND=noninteractive
# Yeni açılan sunucularda unattended-upgrades dpkg kilidini tutabilir: kilidi 15 dakikaya kadar bekle
LOCK="-o DPkg::Lock::Timeout=900"
APT_NET="-o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Acquire::Retries=2"
APT="apt-get -y -q $LOCK -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
if pgrep -x unattended-upgr >/dev/null || pgrep -f "^/usr/bin/python3 /usr/bin/unattended-upgrade" >/dev/null; then
  echo "   Otomatik güncellemeler çalışıyor; bitmesi bekleniyor (birkaç dakika sürebilir)..."
fi

say "1/8 Sistem paketleri"
apt-get $LOCK $APT_NET -o Acquire::AllowReleaseInfoChange::Label=true update -q >/dev/null || true
$APT install --no-install-recommends \
  nginx mariadb-server mariadb-client certbot python3-certbot-nginx \
  python3 python3-venv python3-pip python3-systemd python3-cryptography sqlite3 rsync curl git zip unzip tar openssl \
  cron fail2ban nftables dnsutils acl ca-certificates logrotate gnupg lsb-release rclone openssh-client >/dev/null
systemctl enable --now nginx mariadb cron >/dev/null 2>&1

say "2/8 PHP: $PHPS"
add_php_repo() {
  # Ubuntu: ondrej/php PPA. İmza anahtarı depoda (deploy/php/ondrej-php.asc, parmak izi
  # B8DC7E53946656EFBCE4C1DD71DAEAAB4AD4CAB6), bu yüzden Launchpad API'sine bağlanılmaz.
  # Debian: packages.sury.org
  if [ "$ID" = ubuntu ]; then
    grep -rqs "ppa.launchpadcontent.net/ondrej/php" /etc/apt/sources.list.d/ && return 0
    gpg --dearmor < "$SRC/deploy/php/ondrej-php.asc" > /usr/share/keyrings/hostpanel-ondrej-php.gpg
    printf 'Types: deb\nURIs: https://ppa.launchpadcontent.net/ondrej/php/ubuntu/\nSuites: %s\nComponents: main\nSigned-By: /usr/share/keyrings/hostpanel-ondrej-php.gpg\n' \
      "$VERSION_CODENAME" > /etc/apt/sources.list.d/hostpanel-ondrej-php.sources
  else
    [ -e /etc/apt/sources.list.d/php-sury.list ] && return 0
    curl -fsSL -m 30 --retry 2 -o /usr/share/keyrings/php-sury.gpg https://packages.sury.org/php/apt.gpg || return 1
    echo "deb [signed-by=/usr/share/keyrings/php-sury.gpg] https://packages.sury.org/php/ $VERSION_CODENAME main" \
      > /etc/apt/sources.list.d/php-sury.list
  fi
}
has_pkg() { local o; o=$(apt-cache policy "$1" 2>/dev/null) || return 1; [[ "$o" == *"Candidate: "[0-9]* ]]; }
need_repo=0
for v in $PHPS; do [ "$v" = "$NATIVE" ] || need_repo=1; done
if [ $need_repo = 1 ]; then
  echo "   Ek PHP sürümleri için depo ekleniyor..."
  add_php_repo || warn "PHP deposu eklenemedi"
  apt-get $LOCK $APT_NET -o Acquire::AllowReleaseInfoChange::Label=true update -q >/dev/null 2>&1 || true
fi
WANT=""
for v in $PHPS; do
  if has_pkg "php$v-fpm"; then WANT="$WANT $v"
  else warn "PHP $v paketi bulunamadı (depoya erişilemedi mi?); atlanıyor"; fi
done
if [ -z "$WANT" ]; then
  warn "İstenen PHP sürümleri kurulamıyor; sistemin kendi sürümü ($NATIVE) kuruluyor"
  WANT=$NATIVE
fi
# Eklediğimiz depo erişilemiyorsa kaldır (yoksa her apt update'te zaman aşımı + uyarı verir)
if [ $need_repo = 1 ] && [ -e /etc/apt/sources.list.d/hostpanel-ondrej-php.sources ]; then
  reach=0; for v in $WANT; do [ "$v" = "$NATIVE" ] || reach=1; done
  if [ $reach = 0 ]; then
    warn "PHP deposuna (ppa.launchpadcontent.net) erişilemiyor; depo kaydı kaldırıldı"
    rm -f /etc/apt/sources.list.d/hostpanel-ondrej-php.sources /usr/share/keyrings/hostpanel-ondrej-php.gpg
  fi
fi
PHPS=$(echo $WANT)
for v in $PHPS; do
  $APT $APT_NET install --no-install-recommends php$v-fpm php$v-cli php$v-mysql php$v-curl php$v-gd \
    php$v-mbstring php$v-xml php$v-zip php$v-intl php$v-bcmath php$v-opcache >/dev/null
  $APT $APT_NET install --no-install-recommends php$v-imagick >/dev/null 2>&1 || true
  systemctl enable --now "php$v-fpm" >/dev/null 2>&1
  echo "   PHP $v kuruldu"
done
# Panel (phpMyAdmin) için: dağıtımın kendi sürümü kuruluysa o, değilse en yenisi
PANEL_PHP=$(for v in $PHPS; do echo "$v"; done | sort -V | tail -1)
for v in $PHPS; do [ "$v" = "$NATIVE" ] && PANEL_PHP=$NATIVE; done

say "3/8 Kullanıcı, dizinler ve yapılandırma"
id hostpanel >/dev/null 2>&1 || useradd --system --home-dir "$DST" --no-create-home --shell /usr/sbin/nologin hostpanel
install -d -o root -g root -m 755 "$DST" /etc/hostpanel
install -d -o hostpanel -g hostpanel -m 700 "$DST/data"
install -d -o root -g root -m 700 /var/backups/hostpanel
if [ ! -s "$CONF" ]; then
  cat > "$CONF" <<EOF
# Hostpanel sunucu ayarları. Değiştirdikten sonra:
#   sudo bash $SRC/deploy/system-setup.sh && sudo systemctl restart hostpanel-helper hostpanel
PANEL_DOMAIN=$DOMAIN
PANEL_PHP=$PANEL_PHP
PANEL_CERT=selfsigned
ADMIN_EMAIL=$EMAIL
TRUSTED_IPS="$TRUSTED"
# Site olarak kullanılmasını istemediğin ek alan adları (boşlukla ayır)
PROTECTED=""
EOF
  chmod 644 "$CONF"
fi

say "4/8 Panel kodu ve Python ortamı"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/app/" "$DST/app/"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/helper/" "$DST/helper/"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/mail/" "$DST/mail/"
chown -R root:root "$DST/app" "$DST/helper" "$DST/mail"
find "$DST/app" "$DST/helper" "$DST/mail" -type d -exec chmod 755 {} +
find "$DST/app" "$DST/helper" "$DST/mail" -type f -exec chmod 644 {} +
[ -x "$DST/venv/bin/python" ] || python3 -m venv "$DST/venv"
"$DST/venv/bin/pip" install -q --upgrade pip >/dev/null 2>&1 || true
# Python 3.11+: test edilmiş sabit sürümler; 3.10 (Ubuntu 22.04): uyumlu esnek sürümler
REQ=requirements.lock.txt
"$DST/venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || REQ=requirements.txt
echo "   Python $("$DST/venv/bin/python" -V | cut -d' ' -f2), $REQ"
PIPLOG=$(mktemp)
if ! "$DST/venv/bin/pip" install -q -r "$SRC/$REQ" 2>"$PIPLOG"; then
  [ "$REQ" = requirements.txt ] || { warn "Sabit sürümler kurulamadı; requirements.txt deneniyor"
    "$DST/venv/bin/pip" install -q -r "$SRC/requirements.txt" 2>"$PIPLOG"; } \
    || { tail -20 "$PIPLOG"; die "Python bağımlılıkları kurulamadı"; }
fi
chown -R root:root "$DST/venv"

say "5/8 systemd servisleri"
for u in hostpanel-helper.service hostpanel.service hostpanel-backup.service hostpanel-backup.timer hostpanel-mailpolicy.service hostpanel-webmail.service hostpanel-mailimport.service; do
  install -m 644 "$SRC/deploy/systemd/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable hostpanel-helper hostpanel hostpanel-backup.timer >/dev/null 2>&1
systemctl restart hostpanel-helper; sleep 1; systemctl restart hostpanel
systemctl start hostpanel-backup.timer
chmod 600 "$DST"/data/panel.db* 2>/dev/null || true

say "6/8 nginx, phpMyAdmin, fail2ban"
bash "$SRC/deploy/system-setup.sh"
if [ $SSL = 1 ]; then bash "$SRC/deploy/system-setup.sh" --panel-ssl
else warn "--no-ssl: kendinden imzalı sertifika kullanılıyor"; fi

say "7/8 Güvenlik duvarı"
if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; echo "   ufw: 80 ve 443 açıldı"
else
  echo "   ufw etkin değil; sağlayıcının güvenlik duvarında 80 ve 443'ün açık olduğundan emin ol."
fi

say "8/8 İlk yönetici ve sağlık kontrolü"
ok=0
for _ in $(seq 1 20); do
  sleep 1
  if [ "$(curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/hostpanel-web/panel.sock http://localhost/login)" = 200 ] \
     && python3 "$DST/helper/hpctl.py" ping >/dev/null 2>&1; then ok=1; break; fi
done
[ $ok = 1 ] || { journalctl -u hostpanel -u hostpanel-helper -n 40 --no-pager; die "panel başlamadı"; }
CRED=/root/hostpanel-ilk-giris.txt
n=$(sqlite3 "$DST/data/panel.db" "SELECT COUNT(*) FROM admins" 2>/dev/null || echo 0)
if [ "$n" = 0 ]; then
  ( cd "$DST/app" && sudo -u hostpanel "$DST/venv/bin/python" create_admin.py "$ADMIN" --random ) > "$CRED"
  chmod 600 "$CRED"
fi

. "$CONF"
printf '\n\033[1;32m%s\033[0m\n' "Hostpanel kuruldu!"
echo "  Adres     : https://$PANEL_DOMAIN"
[ "$PANEL_CERT" = letsencrypt ] || echo "  Sertifika : kendinden imzalı (DNS hazır olunca: sudo bash $SRC/deploy/system-setup.sh --panel-ssl)"
echo "  Güncelleme: sudo bash $SRC/update.sh"
if [ -s "$CRED" ] && [ "$n" = 0 ]; then
  echo
  cat "$CRED"
  echo
  warn "Bu bilgiler $CRED dosyasına da kaydedildi. Girişten sonra o dosyayı sil."
fi
