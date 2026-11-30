#!/usr/bin/env bash
# Hostpanel'i GitHub'daki son sürüme günceller (yedek + sağlık kontrolü + otomatik geri dönüş).
#   sudo bash /opt/hostpanel-src/update.sh
set -euo pipefail
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }
BRANCH=$(git -c safe.directory="$DIR" -C "$DIR" rev-parse --abbrev-ref HEAD)
before=$(git -c safe.directory="$DIR" -C "$DIR" rev-parse --short HEAD)
git -c safe.directory="$DIR" -C "$DIR" fetch -q origin "$BRANCH"
git -c safe.directory="$DIR" -C "$DIR" merge -q --ff-only "origin/$BRANCH" || { echo "Yerel değişiklikler var; güncelleme durduruldu."; exit 1; }
after=$(git -c safe.directory="$DIR" -C "$DIR" rev-parse --short HEAD)
[ "$before" = "$after" ] && echo "Kod zaten güncel ($after); yine de yayınlanıyor." || git -c safe.directory="$DIR" -C "$DIR" log --oneline "$before..$after"
bash "$DIR/deploy/deploy.sh"
