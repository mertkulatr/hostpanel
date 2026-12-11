#!/usr/bin/env bash
# Hostpanel kodunu kaynak depodan /opt/hostpanel'e güvenle yayınlar.
#   sudo bash deploy/deploy.sh                 # yayınla
#   sudo bash deploy/deploy.sh --rollback DIR
# Her yayında önce yedek alınır; sağlık kontrolü başarısız olursa otomatik geri dönülür.
set -euo pipefail

SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DST=/opt/hostpanel
BK_ROOT=/var/backups/hostpanel/_deploy
TS=$(date +%Y%m%d-%H%M%S)

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }

health() {
  local ok=1
  for i in $(seq 1 15); do
    sleep 1
    if systemctl is-active --quiet hostpanel-helper && systemctl is-active --quiet hostpanel \
       && [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/login)" = 200 ] \
       && python3 "$DST/helper/hpctl.py" ping >/dev/null 2>&1; then
      ok=0; break
    fi
  done
  return $ok
}

restore() {
  local B="$1"
  warn "Geri dönülüyor: $B"
  rm -rf "$DST/app" "$DST/helper"
  tar -xzpf "$B/code.tgz" -C "$DST"
  systemctl restart hostpanel-helper; sleep 1; systemctl restart hostpanel
  if health; then echo "   Önceki sürüm çalışıyor."; else warn "Önceki sürüm de sağlıklı değil! journalctl -u hostpanel -u hostpanel-helper"; fi
}

if [ "${1:-}" = "--rollback" ]; then
  restore "${2:?yedek dizini ver}"; exit 0
fi

say "1/6 Ön kontroller"
python3 -m py_compile "$SRC"/helper/*.py
"$DST/venv/bin/python" -m py_compile "$SRC"/app/*.py "$SRC"/app/routes/*.py
( cd /tmp && HP_DB=/nonexistent HP_SPOOL=/nonexistent "$DST/venv/bin/python" - <<EOF
import pathlib, sys
sys.path.insert(0, "$SRC/app")
import core, routes.admin  # noqa: uygulamanın filtreleri ve global'leri
for t in sorted(pathlib.Path("$SRC/app/templates").glob("*.html")):
    core.templates.env.get_template(t.name)
print("   şablonlar derlendi")
EOF
)
find "$SRC" -name __pycache__ -prune -exec rm -rf {} +

say "2/6 Yedek: $BK_ROOT/$TS"
B="$BK_ROOT/$TS"
mkdir -p "$B"; chmod 700 /var/backups/hostpanel "$BK_ROOT"
tar -czpf "$B/code.tgz" -C "$DST" app helper
sqlite3 "$DST/data/panel.db" ".backup '$B/panel.db'"
( cd "$SRC" && git -c safe.directory="$SRC" rev-parse --short HEAD 2>/dev/null > "$B/git-rev" ) || true
ls "$BK_ROOT" | sort | head -n -15 | while read -r old; do rm -rf "${BK_ROOT:?}/$old"; done

say "3/6 Dosyalar kopyalanıyor"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/app/" "$DST/app/"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/helper/" "$DST/helper/"
chown -R root:root "$DST/app" "$DST/helper"
find "$DST/app" "$DST/helper" -type d -exec chmod 755 {} +
find "$DST/app" "$DST/helper" -type f -exec chmod 644 {} +

say "4/6 Bağımlılıklar"
# 2.5+: uzak yedek için rclone (yoksa kurmayı dene; başarısızlık yayını durdurmaz)
command -v rclone >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -q -o DPkg::Lock::Timeout=120 \
  --no-install-recommends rclone >/dev/null 2>&1 || echo "   (rclone kurulamadı; uzak yedek için: apt install rclone)"
REQ=requirements.lock.txt
"$DST/venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || REQ=requirements.txt
"$DST/venv/bin/pip" install -q -r "$SRC/$REQ" 2>&1 | grep -v 'already satisfied' || true

say "5/6 systemd birimleri"
for u in hostpanel-helper.service hostpanel.service hostpanel-backup.service hostpanel-backup.timer; do
  cmp -s "$SRC/deploy/systemd/$u" "/etc/systemd/system/$u" || install -m 644 "$SRC/deploy/systemd/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable --now hostpanel-backup.timer >/dev/null

say "6/6 Servisler yeniden başlatılıyor"
systemctl restart hostpanel-helper; sleep 1; systemctl restart hostpanel
if health; then
  echo "   OK  helper: $(python3 "$DST/helper/hpctl.py" ping | grep -o '"actions": [0-9]*')"
  echo "   OK  panel /login -> 200"
  say "Yayın tamam. Yedek: $B"
else
  warn "Sağlık kontrolü başarısız"
  journalctl -u hostpanel -u hostpanel-helper -n 30 --no-pager || true
  restore "$B"
  exit 1
fi
