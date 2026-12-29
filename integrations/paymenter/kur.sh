#!/bin/bash
# Paymenter + Hostpanel eklentileri: boş bir Ubuntu 22.04 / 24.04 sunucuya tek komutla tam kurulum.
#
#   curl -fsSL https://raw.githubusercontent.com/mertkulatr/hostpanel/main/integrations/paymenter/kur.sh \
#     | sudo bash -s -- --alan-adi musteri.ornek.com --eposta yonetici@ornek.com
#
# Seçenekler:
#   --alan-adi ALAN        Paymenter'ın açılacağı alan adı (DNS bu sunucuyu göstermeli; yoksa IP ile kurulur, SSL atlanır)
#   --eposta E-POSTA       Yönetici hesabı ve Let's Encrypt için e-posta (zorunlu)
#   --firma "AD"           Firma adı (varsayılan: Hostpanel)
#   --sifre ŞİFRE          Yönetici şifresi (verilmezse üretilir)
#   --hostpanel-url URL    Hostpanel adresi (ör. https://panel.ornek.com) — verilirse sunucu bağlantısı da kurulur
#   --hostpanel-anahtar A  Hostpanel > Müşteriler > API anahtarı (hp_...); anahtarın IP kısıtına bu sunucunun IP'si yazılmalı
#   --ssl-yok              Let's Encrypt sertifikası alma
#   --kaynak DİZİN         Depo yerine yerel bir kopyadan kur (geliştirme için)
#
# Var olan bir kurulumda tekrar çalıştırılırsa yalnızca eklentileri, temayı ve Türkçe çevirileri günceller (veri silinmez).
set -Eeuo pipefail
export DEBIAN_FRONTEND=noninteractive

PM_VER=1.6.2                       # eklentiler bu sürümle denendi
P=/var/www/paymenter
REPO=https://github.com/mertkulatr/hostpanel.git
SRC=/usr/local/src/hostpanel
INFO=/root/paymenter-kurulum.txt
LOG=/var/log/paymenter-kurulum.log

DOMAIN="" EMAIL="" FIRMA="Hostpanel" ADMIN_PW="" HP_URL="" HP_KEY="" SSL=1 LOCAL=""
while [ $# -gt 0 ]; do
  case "$1" in
    --alan-adi) DOMAIN=${2,,}; shift 2 ;;
    --eposta) EMAIL=$2; shift 2 ;;
    --firma) FIRMA=$2; shift 2 ;;
    --sifre) ADMIN_PW=$2; shift 2 ;;
    --hostpanel-url) HP_URL=${2%/}; shift 2 ;;
    --hostpanel-anahtar) HP_KEY=$2; shift 2 ;;
    --ssl-yok) SSL=0; shift ;;
    --kaynak) LOCAL=$2; shift 2 ;;
    -h|--yardim|--help) sed -n '2,20p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Bilinmeyen seçenek: $1" >&2; exit 2 ;;
  esac
done

c_b='\033[1;34m'; c_g='\033[1;32m'; c_y='\033[1;33m'; c_r='\033[1;31m'; c_0='\033[0m'
adim() { echo -e "${c_b}==> $*${c_0}"; }
uyar() { echo -e "${c_y}UYARI: $*${c_0}"; }
hata() { echo -e "${c_r}HATA: $*${c_0}" >&2; exit 1; }
trap 'echo -e "${c_r}Kurulum ${LINENO}. satırda durdu. Ayrıntı yukarıda.${c_0}" >&2' ERR

[ "$(id -u)" = 0 ] || hata "root olarak çalıştırın (sudo)."
. /etc/os-release
case "${ID}-${VERSION_ID}" in ubuntu-22.04|ubuntu-24.04) ;; *) hata "Yalnızca Ubuntu 22.04 / 24.04 destekleniyor (bu: ${PRETTY_NAME})." ;; esac
if [ -n "$DOMAIN" ] && ! [[ $DOMAIN =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]; then hata "Geçersiz alan adı: $DOMAIN"; fi
[ -n "$HP_URL" ] && [ -z "$HP_KEY" ] && hata "--hostpanel-url ile birlikte --hostpanel-anahtar da verilmeli."

# www-data /var/www altına yazamaz: tinker ayar klasörünü orada açamayınca hiç çalışmadan hata veriyor, geçici klasör verilir
tinker() {
  local d s=0; d=$(mktemp -d); chown www-data "$d"
  sudo -u www-data env HOME="$d" XDG_CONFIG_HOME="$d" XDG_DATA_HOME="$d" php "$P/artisan" tinker --execute="$1" 2>/dev/null || s=$?
  rm -rf "$d"; return $s
}

# 0 = yeni kurulum, 1 = tamamlanmış kurulumu güncelle, 2 = yarıda kalmış kurulumu sürdür
GUNCELLE=0
if [ -f "$P/.env" ] && [ -f "$P/artisan" ]; then
  # .kurulum-tamam yoksa (bu betikten önceki elle kurulumlar) yönetici hesabı olup olmadığına bakılır
  if [ -f "$P/.kurulum-tamam" ] || tinker "echo App\Models\User::whereNotNull('role_id')->exists() ? 'VAR' : 'YOK';" | grep -q VAR; then
    GUNCELLE=1
  else
    GUNCELLE=2
  fi
fi
if [ $GUNCELLE != 1 ] && [ -z "$EMAIL" ]; then hata "--eposta zorunlu (yönetici hesabı için)."; fi

# ---------------------------------------------------------------- paketler
# packages.sury.org (eski ondrej/php PPA'sı donduruldu); eklemeyi panelle aynı betik yapar
php_deposu() {
  local d f; d="$(dirname "$(readlink -f "$0" 2>/dev/null || echo /)")/../../deploy/php"
  if [ ! -f "$d/depo.sh" ]; then
    d=$(mktemp -d)
    for f in depo.sh sury-php.asc; do
      curl -fsSL --retry 2 -m 30 -o "$d/$f" "https://raw.githubusercontent.com/mertkulatr/hostpanel/main/deploy/php/$f" || return 1
    done
  fi
  bash "$d/depo.sh" ekle
}
paketler() {
  adim "Sistem paketleri"
  echo "   (ayrıntılı çıktı: $LOG)"
  apt-get -o Acquire::AllowReleaseInfoChange::Label=true update -q >>"$LOG" 2>&1
  apt-get -y -q install software-properties-common curl ca-certificates gnupg ufw git unzip tar openssl cron >>"$LOG" 2>&1
  php_deposu >>"$LOG" 2>&1 || { tail -5 "$LOG"; hata "PHP deposu eklenemedi"; }
  if [ "$VERSION_ID" = 22.04 ] && [ ! -f /etc/apt/sources.list.d/mariadb.sources ] && [ ! -f /etc/apt/sources.list.d/mariadb.list ]; then
    # 22.04'teki MariaDB 10.6, Paymenter'ın tablolarında harmanlama hatası veriyor: 10.11 deposu eklenir
    curl -fsSL https://downloads.mariadb.com/MariaDB/mariadb_repo_setup | bash -s -- --mariadb-server-version="mariadb-10.11" >>"$LOG" 2>&1
  fi
  if ! command -v node >/dev/null || [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 20 ]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | bash - >>"$LOG" 2>&1
  fi
  apt-get -o Acquire::AllowReleaseInfoChange::Label=true update -q >>"$LOG" 2>&1
  apt-get -y -q -o Dpkg::Options::=--force-confold install \
    php8.3 php8.3-{common,cli,gd,mysql,mbstring,bcmath,xml,fpm,curl,zip,intl,redis} \
    mariadb-server mariadb-client nginx redis-server nodejs certbot python3-certbot-nginx >>"$LOG" 2>&1 \
    || { tail -20 "$LOG"; hata "Paket kurulumu başarısız"; }
  systemctl disable --now apache2 2>/dev/null || true
  systemctl enable --now mariadb redis-server php8.3-fpm nginx cron >>"$LOG" 2>&1
}

# ---------------------------------------------------------------- eklenti kaynağı (bu depo)
kaynak() {
  if [ -n "$LOCAL" ]; then
    H=$(cd "$LOCAL" && pwd)
  elif [ -f "$(dirname "$(readlink -f "$0" 2>/dev/null || echo /)")/install.sh" ] && [ -d "$(dirname "$(readlink -f "$0")")/Hostpanel" ]; then
    H=$(dirname "$(readlink -f "$0")")
  else
    adim "Hostpanel eklentileri indiriliyor ($REPO)"
    if [ -d "$SRC/.git" ]; then git -C "$SRC" fetch -q --depth 1 origin main && git -C "$SRC" reset -q --hard origin/main
    else rm -rf "$SRC"; git clone -q --depth 1 "$REPO" "$SRC"; fi
    H=$SRC/integrations/paymenter
  fi
  [ -f "$H/install.sh" ] || hata "Eklenti dosyaları bulunamadı: $H"
}

# ---------------------------------------------------------------- güncellemeden önce yedek
yedekle() {
  local db f; db=$(grep '^DB_DATABASE=' "$P/.env" | cut -d= -f2- | tr -d "\"' \r"); f=/root/paymenter-db-$(date +%Y%m%d-%H%M%S).sql.gz
  adim "Veritabanı yedeği: $f"
  (umask 077; mysqldump --single-transaction --quick --routines "${db:-paymenter}" | gzip > "$f") || { rm -f "$f"; hata "Yedek alınamadı, güncelleme başlamadı."; }
  # bu betiğin aldığı son 5 yedek kalır (müşteri verisi içerir); adı farklı biçimdeki elle alınmış yedeklere dokunulmaz
  ls -1t /root/paymenter-db-????????-??????.sql.gz | tail -n +6 | xargs -r rm -f
}

# ---------------------------------------------------------------- Paymenter
paymenter_kur() {
  adim "Paymenter $PM_VER indiriliyor"
  mkdir -p "$P"
  [ -z "$(ls -A "$P" 2>/dev/null)" ] || hata "$P boş değil ama Paymenter kurulumu da değil; elle kontrol edin."
  local arsiv; arsiv=$(mktemp)
  curl -fsSL -o "$arsiv" "https://github.com/paymenter/paymenter/releases/download/v${PM_VER}/paymenter.tar.gz"
  tar -xzf "$arsiv" -C "$P"; rm -f "$arsiv"
  chmod -R 755 "$P"/storage/* "$P"/bootstrap/cache/

  adim "Veritabanı"
  DBPW=$(openssl rand -hex 20)
  mysql -e "CREATE DATABASE IF NOT EXISTS paymenter CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
            CREATE USER IF NOT EXISTS 'paymenter'@'127.0.0.1' IDENTIFIED BY '$DBPW';
            ALTER USER 'paymenter'@'127.0.0.1' IDENTIFIED BY '$DBPW';
            GRANT ALL PRIVILEGES ON paymenter.* TO 'paymenter'@'127.0.0.1'; FLUSH PRIVILEGES;"
  cd "$P"
  cp .env.example .env
  sed -i -e "s|^DB_HOST=.*|DB_HOST=127.0.0.1|" -e "s|^DB_DATABASE=.*|DB_DATABASE=paymenter|" \
         -e "s|^DB_USERNAME=.*|DB_USERNAME=paymenter|" -e "s|^DB_PASSWORD=.*|DB_PASSWORD=$DBPW|" \
         -e "s|^APP_URL=.*|APP_URL=$URL|" -e "s|^APP_TIMEZONE=.*|APP_TIMEZONE=Europe/Istanbul|" .env
  grep -q '^APP_URL=' .env || echo "APP_URL=$URL" >> .env
  php artisan key:generate --force -q
  php artisan storage:link -q
  adim "Tablolar oluşturuluyor"
  php artisan migrate --force --seed --no-interaction -q
  php artisan db:seed --force --class=CustomPropertySeeder --no-interaction -q
  php artisan app:init "$FIRMA" "$URL" -q
  chown -R www-data:www-data "$P"
  chmod 640 "$P/.env"   # veritabanı şifresi ve uygulama anahtarı: sunucudaki öbür kullanıcılar okuyamaz
}

servisler() {
  adim "Kuyruk servisi, zamanlanmış görev, nginx, güvenlik duvarı"
  cat > /etc/systemd/system/paymenter.service <<'U'
[Unit]
Description=Paymenter Queue Worker
After=network.target mariadb.service redis-server.service

[Service]
User=www-data
Group=www-data
Restart=always
ExecStart=/usr/bin/php /var/www/paymenter/artisan queue:work
StartLimitInterval=180
StartLimitBurst=30
RestartSec=5s

[Install]
WantedBy=multi-user.target
U
  systemctl daemon-reload
  systemctl enable --now paymenter.service >>"$LOG" 2>&1
  ( crontab -u www-data -l 2>/dev/null | grep -v 'paymenter/artisan' || true
    echo '* * * * * php /var/www/paymenter/artisan schedule:run >> /dev/null 2>&1' ) | crontab -u www-data -

  local sn="_" ds="default_server"
  if [ -n "$DOMAIN" ]; then
    sn=$DOMAIN; ds=""
    # alan adı dışındaki istekler (IP ile gelenler) alan adına yönlenir
    cat > /etc/nginx/sites-available/00-default.conf <<N
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    location /.well-known/acme-challenge/ { root /var/www/html; }
    location / { return 301 http://$DOMAIN\$request_uri; }
}
N
    ln -sf /etc/nginx/sites-available/00-default.conf /etc/nginx/sites-enabled/00-default.conf
  fi
  if ! grep -q "managed by Certbot" /etc/nginx/sites-available/paymenter.conf 2>/dev/null; then
    cat > /etc/nginx/sites-available/paymenter.conf <<N
server {
    listen 80 $ds;
    listen [::]:80 $ds;
    server_name $sn;
    root /var/www/paymenter/public;
    client_max_body_size 32m;

    add_header X-Frame-Options "SAMEORIGIN";
    add_header X-Content-Type-Options "nosniff";

    index index.php;
    charset utf-8;

    location / {
        try_files \$uri \$uri/ /index.php?\$query_string;
    }

    location ~ ^/index\.php(/|\$) {
        fastcgi_pass unix:/var/run/php/php8.3-fpm.sock;
        fastcgi_param SCRIPT_FILENAME \$realpath_root\$fastcgi_script_name;
        include fastcgi_params;
        fastcgi_hide_header X-Powered-By;
    }

    location ~ /\.(?!well-known) { deny all; }
}
N
  fi
  ln -sf /etc/nginx/sites-available/paymenter.conf /etc/nginx/sites-enabled/paymenter.conf
  rm -f /etc/nginx/sites-enabled/default
  nginx -t -q && systemctl reload nginx
  if command -v ufw >/dev/null; then
    # SSH başka bir porttaysa o port açılır: güvenlik duvarı yöneticiyi dışarıda bırakmasın
    local sp; for sp in $(sshd -T 2>/dev/null | awk '$1=="port"{print $2}'); do ufw allow "$sp/tcp" >/dev/null; done
    ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable >/dev/null
  fi
}

ssl() {
  [ -n "$DOMAIN" ] && [ "$SSL" = 1 ] || return 0
  adim "Let's Encrypt sertifikası ($DOMAIN)"
  local clog; clog=$(mktemp)
  if certbot --nginx -n --agree-tos -m "$EMAIL" -d "$DOMAIN" --redirect >"$clog" 2>&1; then
    sed -i "s|return 301 http://$DOMAIN|return 301 https://$DOMAIN|" /etc/nginx/sites-available/00-default.conf 2>/dev/null || true
    systemctl reload nginx
    URL="https://$DOMAIN"
    sed -i "s|^APP_URL=.*|APP_URL=$URL|" "$P/.env"
    grep -q '^SESSION_SECURE_COOKIE=' "$P/.env" || echo "SESSION_SECURE_COOKIE=true" >> "$P/.env"
    ok_ssl=1
  else
    uyar "Sertifika alınamadı (alan adı bu sunucuyu göstermiyor olabilir). Site http ile açık; DNS hazır olunca:"
    echo "      certbot --nginx -d $DOMAIN --redirect && sed -i 's|^APP_URL=.*|APP_URL=https://$DOMAIN|' $P/.env"
    tail -3 "$clog" || true
  fi
  rm -f "$clog"
}

eklentiler() {
  adim "Hostpanel eklentileri, tema ve Türkçe (install.sh)"
  if [ ! -d "$P/node_modules" ]; then (cd "$P" && npm ci --no-audit --no-fund --no-update-notifier --loglevel=error >>"$LOG" 2>&1); fi
  NPM_CONFIG_UPDATE_NOTIFIER=false bash "$H/install.sh" "$P" 2>>"$LOG" | grep -v '^güncellendi:' | grep -v '^Tamam' || true
  adim "Türkçe ayarlar, eklentiler, para birimi"
  local t; t=$(mktemp --suffix=.php); cp "$H/lang/kur-ayarlar.php" "$t"; chmod 644 "$t"
  sudo -u www-data env PM_URL="$URL" PM_FIRMA="$FIRMA" PM_YENI="$([ $GUNCELLE = 1 ] && echo 0 || echo 1)" HP_URL="$HP_URL" HP_KEY="$HP_KEY" php "$t" "$P"
  cp "$H/lang/setup-hosting.php" "$t"; chmod 644 "$t"
  sudo -u www-data php "$t" "$P" | sed 's/^/   /'
  rm -f "$t"
  sudo -u www-data php "$P/artisan" optimize:clear -q
  systemctl restart paymenter php8.3-fpm
}

yonetici() {
  [ $GUNCELLE != 1 ] || return 0
  if tinker "echo App\Models\User::where('email', '$EMAIL')->exists() ? 'VAR' : 'YOK';" | grep -q VAR; then
    ADMIN_PW="(önceki çalıştırmada belirlendi, bkz. $INFO)"; return 0
  fi
  adim "Yönetici hesabı"
  [ -n "$ADMIN_PW" ] || ADMIN_PW=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-16)
  sudo -u www-data php "$P/artisan" app:user:create "Site" "Yöneticisi" "$EMAIL" "$ADMIN_PW" 1 -q
  tinker "App\Models\User::where('email', '$EMAIL')->update(['email_verified_at' => now()]);" >/dev/null 2>&1 || true
}

# ---------------------------------------------------------------- akış
URL="http://${DOMAIN:-$(hostname -I | awk '{print $1}')}"
ok_ssl=0
paketler
kaynak
if [ $GUNCELLE = 1 ]; then
  adim "Var olan kurulum bulundu ($P): yalnızca eklentiler güncellenecek"
  URL=$(grep '^APP_URL=' "$P/.env" | cut -d= -f2-)
  yedekle
else
  if [ $GUNCELLE = 2 ]; then adim "Yarıda kalmış kurulum bulundu: kaldığı yerden sürüyor"; else paymenter_kur; fi
  servisler
  ssl
fi
eklentiler
yonetici
touch "$P/.kurulum-tamam"

if [ $GUNCELLE != 1 ] && [[ $ADMIN_PW != "("* ]]; then
  umask 077
  cat > "$INFO" <<T
Paymenter kurulumu ($(date '+%Y-%m-%d %H:%M'))
Adres:            $URL
Yönetici girişi:  $URL/yonetim
Yönetici:         $EMAIL
Şifre:            $ADMIN_PW
Veritabanı:       paymenter / şifre $P/.env içinde (DB_PASSWORD)
T
fi
echo
echo -e "${c_g}Kurulum tamam.${c_0}"
echo "  Adres:           $URL"
echo "  Yönetici girişi: $URL/yonetim"
if [ $GUNCELLE != 1 ]; then
  echo "  Yönetici:        $EMAIL"
  echo "  Şifre:           $ADMIN_PW   (ayrıca $INFO dosyasında; ilk girişten sonra değiştirin)"
fi
[ -n "$HP_URL" ] || echo "  Hostpanel bağlantısı: Yönetim > Sunucular > Yeni sunucu > Hostpanel (adres + API anahtarı)"
echo "  Ödeme yöntemleri (Havale/EFT, iyzico, PayTR): Yönetim > Ödeme yöntemleri"
echo "  SMTP: Yönetim > Ayarlar > E-posta (kapalıyken bildirim gitmez)"
