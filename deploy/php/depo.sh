#!/usr/bin/env bash
# PHP paket deposu (Ubuntu): packages.sury.org. Eski ondrej/php PPA'sı 2026-11'de donduruldu, güncelleme almıyor.
#   depo.sh ekle    # yeni kurulum: depoyu ekler
#   depo.sh gecis   # kurulu sistem: eski PPA'dan yeni depoya geçirir; uygun değilse hiçbir şeyi değiştirmez
# İmza anahtarı bu dizinde (sury-php.asc, parmak izi 15058500A0235D97F5D10063B188E2B695BD4743).
# Paket kurmaz, kaldırmaz, yükseltmez; yalnızca depo kaydını değiştirir.
set -euo pipefail

MODE=${1:-gecis}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PARTS=/etc/apt/sources.list.d
NEW=$PARTS/hostpanel-php.sources
KEY=/usr/share/keyrings/hostpanel-php.gpg
URL=https://packages.sury.org/php/
NET="-o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20 -o Acquire::Retries=2"

not() { echo "   PHP deposu: $*"; }
. /etc/os-release
[ "$ID" = ubuntu ] || exit 0

key() {
  local t; t=$(mktemp)
  gpg --batch --dearmor < "$HERE/sury-php.asc" > "$t"
  cmp -s "$t" "$KEY" || install -m 644 "$t" "$KEY"
  rm -f "$t"
}

# Yeni depo kaydı bizimse yalnızca anahtar tazelenir; başka biri eklediyse karışılmaz (iki farklı Signed-By apt'yi durdurur)
if [ -e "$NEW" ]; then key; exit 0; fi
if grep -rqsE '^[^#]*packages\.sury\.org/php' "$PARTS" /etc/apt/sources.list; then exit 0; fi

# Eski PPA kayıtları: panelin ve add-apt-repository'nin dosyaları
OLD=()
for f in "$PARTS"/hostpanel-ondrej-php.sources "$PARTS"/ondrej-ubuntu-php*.list "$PARTS"/ondrej-ubuntu-php*.sources; do
  [ -e "$f" ] && OLD+=("$f")
done
if [ "$MODE" = gecis ] && [ ${#OLD[@]} = 0 ]; then exit 0; fi

T=$(mktemp -d); chmod 755 "$T"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/lists/partial" "$T/cache/archives/partial" "$T/parts"
gpg --batch --dearmor < "$HERE/sury-php.asc" > "$T/key.gpg"; chmod 644 "$T/key.gpg"
kayit() { printf 'Types: deb\nURIs: %s\nSuites: %s\nComponents: main\nSigned-By: %s\n' "$URL" "$VERSION_CODENAME" "$1"; }
kayit "$T/key.gpg" > "$T/parts/php.sources"

# 1) Sisteme dokunmadan, ayrı dizinde dene
ISO="-o Dir::State::lists=$T/lists -o Dir::Cache=$T/cache -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=$T/parts"
if ! apt-get $NET $ISO -o APT::Update::Error-Mode=any -o APT::Sandbox::User=root update -q >"$T/log" 2>&1; then
  not "yeni depoya ($URL) ulaşılamadı, ayar değişmedi"; tail -3 "$T/log" | sed 's/^/     /'; exit 1
fi
# 2) Kurulu her PHP sürümü yeni depoda, en az aynı sürümde olmalı
for v in $(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'php*-fpm' 2>/dev/null | sed -nE 's/^ii +php([0-9]+\.[0-9]+)-fpm$/\1/p'); do
  cur=$(dpkg-query -W -f='${Version}' "php$v-fpm")
  yeni=$(apt-cache $ISO madison "php$v-fpm" | awk -F'|' 'NR==1{gsub(/ /,"",$2); print $2}')
  if [ -z "$yeni" ] || dpkg --compare-versions "$yeni" lt "$cur"; then
    not "PHP $v yeni depoda yok ya da eski (${yeni:-yok}); ayar değişmedi"; exit 1
  fi
done

# 3) Değiştir: eski kayıtlar silinmez, yedeğe taşınır; yeni kayıt okunamazsa geri gelir
key
B=/var/backups/hostpanel/apt/$(date +%Y%m%d-%H%M%S)
if [ ${#OLD[@]} -gt 0 ]; then mkdir -p "$B"; mv "${OLD[@]}" "$B/"; fi
kayit "$KEY" > "$NEW"; chmod 644 "$NEW"
if ! apt-get $NET -o DPkg::Lock::Timeout=300 -o Dir::Etc::sourcelist="$NEW" -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0 \
     -o APT::Update::Error-Mode=any update -q >"$T/log" 2>&1; then
  rm -f "$NEW"
  for f in ${OLD[@]+"${OLD[@]}"}; do mv "$B/$(basename "$f")" "$f"; done
  not "yeni depo okunamadı, eski ayar geri yüklendi"; tail -3 "$T/log" | sed 's/^/     /'; exit 1
fi
if [ ${#OLD[@]} -gt 0 ]; then not "packages.sury.org'a geçildi (eski kayıt: $B); güncellemeler panelde PHP sayfasında"
else not "packages.sury.org eklendi"; fi
