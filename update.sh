#!/usr/bin/env bash
# Hostpanel'i GitHub'daki son sürüme günceller (yedek + sağlık kontrolü + otomatik geri dönüş).
#   sudo bash /opt/hostpanel-src/update.sh
# Panelden "Ayarlar > Güncelleme" ile de çalıştırılabilir.
set -euo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }
OWNER=$(stat -c %U "$DIR")
g() {  # git'i deponun sahibiyle çalıştır; root'a ait nesne dosyaları oluşmasın
  if [ "$OWNER" = root ]; then git -c safe.directory="$DIR" -C "$DIR" "$@"
  else runuser -u "$OWNER" -- env HOME="$(getent passwd "$OWNER" | cut -d: -f6)" git -c safe.directory="$DIR" -C "$DIR" "$@"; fi
}
BRANCH=$(g rev-parse --abbrev-ref HEAD)
before=$(g rev-parse --short HEAD)
echo "==> GitHub'dan çekiliyor ($BRANCH)"
g fetch -q origin "$BRANCH"
g merge -q --ff-only "origin/$BRANCH" || { echo "Yerel değişiklikler var; güncelleme durduruldu."; exit 1; }
after=$(g rev-parse --short HEAD)
if [ "$before" = "$after" ]; then echo "Kod zaten güncel ($after); yine de yayınlanıyor."
else g log --oneline "$before..$after"; fi
bash "$DIR/deploy/deploy.sh"
