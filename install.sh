#!/usr/bin/env bash
# Hostpanel tek komutla kurulum:
#   curl -fsSL https://raw.githubusercontent.com/mertkulatr/hostpanel/main/install.sh | sudo bash -s -- --domain panel.ornek.com --email sen@ornek.com
# Depoyu /opt/hostpanel-src'ye indirir (varsa günceller) ve deploy/install.sh'i çalıştırır.
# Tüm seçenekler için: sudo bash /opt/hostpanel-src/deploy/install.sh --help
set -euo pipefail
REPO=${HP_REPO:-https://github.com/mertkulatr/hostpanel.git}
BRANCH=${HP_BRANCH:-main}
DIR=/opt/hostpanel-src
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır: ... | sudo bash -s -- --domain panel.ornek.com"; exit 1; }

here=$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)
if [ -n "$here" ] && [ -f "$here/deploy/install.sh" ]; then
  exec bash "$here/deploy/install.sh" "$@"
fi

command -v git >/dev/null || { apt-get -o DPkg::Lock::Timeout=900 -o Acquire::AllowReleaseInfoChange::Label=true update -q >/dev/null || true; DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -q git ca-certificates >/dev/null; }
if [ -d "$DIR/.git" ]; then
  git -c safe.directory="$DIR" -C "$DIR" fetch -q origin "$BRANCH" && git -c safe.directory="$DIR" -C "$DIR" checkout -q "$BRANCH" && git -c safe.directory="$DIR" -C "$DIR" merge -q --ff-only "origin/$BRANCH"
else
  git clone -q --branch "$BRANCH" "$REPO" "$DIR"
fi
exec bash "$DIR/deploy/install.sh" "$@"
