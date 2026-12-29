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

panel_code() {
  if [ -S /run/hostpanel-web/panel.sock ]; then
    curl -s -o /dev/null -w '%{http_code}' --unix-socket /run/hostpanel-web/panel.sock http://localhost/login
  else curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/login; fi
}

# 2.14: panel artık port değil soket dinler; nginx'teki eski adresi yeni sokete (geri dönüşte tersine) çevirir
nginx_upstream() {
  local from="$1" to="$2" files f
  files=$(grep -lsF "http://$from" /etc/nginx/sites-available/* /etc/nginx/conf.d/* 2>/dev/null || true)
  [ -n "$files" ] || return 0
  for f in $files; do
    cp -a "$f" "$B/nginx-$(basename "$f")"
    sed -i -e "s|http://$from/auth/check;|http://$to$3/auth/check;|g" -e "s|http://$from$4/auth/check;|http://$to$3/auth/check;|g" \
           -e "s|http://$from;|http://$to;|g" "$f"
  done
  if nginx -t 2>/dev/null; then systemctl reload nginx; echo "   nginx: panel adresi güncellendi"
  else
    warn "nginx yapılandırması güncellenemedi, eskisi geri yüklendi"
    for f in $files; do cp -a "$B/nginx-$(basename "$f")" "$f"; done
    return 1
  fi
}
# Panele ziyaretçinin gittiği yoldan (nginx üzerinden) bakar; soketin tek başına çalışması yetmez
via_nginx() {
  local d code
  d=$(. /etc/hostpanel/hostpanel.conf 2>/dev/null; echo "${PANEL_DOMAIN:-}")
  [ -n "$d" ] && [ -e "/etc/nginx/sites-enabled/$d" ] || return 0
  for _ in 1 2 3 4 5; do
    code=$(curl -sk -m 10 -o /dev/null -w '%{http_code}' --resolve "$d:443:127.0.0.1" "https://$d/login" || true)
    [ "$code" = 200 ] && return 0; sleep 1
  done
  warn "panel nginx üzerinden yanıt vermiyor (HTTP $code)"; return 1
}
SOCK=unix:/run/hostpanel-web/panel.sock
TCP=127.0.0.1:8000

health() {
  local ok=1
  for i in $(seq 1 15); do
    sleep 1
    if systemctl is-active --quiet hostpanel-helper && systemctl is-active --quiet hostpanel \
       && [ "$(panel_code)" = 200 ] \
       && python3 "$DST/helper/hpctl.py" ping >/dev/null 2>&1; then
      ok=0; break
    fi
  done
  return $ok
}

restore() {
  local B="$1"
  warn "Geri dönülüyor: $B"
  rm -rf "$DST/app" "$DST/helper" "$DST/mail"
  tar -xzpf "$B/code.tgz" -C "$DST"
  if [ -d "$B/systemd" ]; then
    cp -a "$B"/systemd/. /etc/systemd/system/; systemctl daemon-reload
  fi
  systemctl restart hostpanel-helper; sleep 1; systemctl restart hostpanel
  if grep -q -- '--uds' /etc/systemd/system/hostpanel.service; then nginx_upstream "$TCP" "$SOCK" ":" "" || true
  else nginx_upstream "$SOCK" "$TCP" "" ":" || true; fi
  if health; then echo "   Önceki sürüm çalışıyor."; else warn "Önceki sürüm de sağlıklı değil! journalctl -u hostpanel -u hostpanel-helper"; fi
}

if [ "${1:-}" = "--rollback" ]; then
  restore "${2:?yedek dizini ver}"; exit 0
fi

say "1/6 Ön kontroller"
python3 -m py_compile "$SRC"/helper/*.py "$SRC"/mail/policy.py "$SRC"/mail/webmail/*.py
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
tar -czpf "$B/code.tgz" -C "$DST" app helper $([ -d "$DST/mail" ] && echo mail)
mkdir -p "$B/systemd"; cp -a /etc/systemd/system/hostpanel*.service /etc/systemd/system/hostpanel*.timer "$B/systemd/"
sqlite3 "$DST/data/panel.db" ".backup '$B/panel.db'"
( cd "$SRC" && git -c safe.directory="$SRC" rev-parse --short HEAD 2>/dev/null > "$B/git-rev" ) || true
ls "$BK_ROOT" | sort | head -n -15 | while read -r old; do rm -rf "${BK_ROOT:?}/$old"; done

say "3/6 Dosyalar kopyalanıyor"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/app/" "$DST/app/"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/helper/" "$DST/helper/"
rsync -a --delete --exclude '__pycache__' --exclude '*.pyc' "$SRC/mail/" "$DST/mail/"
chown -R root:root "$DST/app" "$DST/helper" "$DST/mail"
find "$DST/app" "$DST/helper" "$DST/mail" -type d -exec chmod 755 {} +
find "$DST/app" "$DST/helper" "$DST/mail" -type f -exec chmod 644 {} +

say "4/6 Bağımlılıklar"
# 2.5+: uzak yedek için rclone (yoksa kurmayı dene; başarısızlık yayını durdurmaz)
command -v rclone >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -q -o DPkg::Lock::Timeout=120 \
  --no-install-recommends rclone >/dev/null 2>&1 || echo "   (rclone kurulamadı; uzak yedek için: apt install rclone)"
# 2.21+: Kamu SM zaman damgası helper'ın python'unda cryptography ister
python3 -c 'import cryptography' 2>/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -q -o DPkg::Lock::Timeout=120 \
  --no-install-recommends python3-cryptography >/dev/null 2>&1 || echo "   (python3-cryptography kurulamadı; zaman damgası için: apt install python3-cryptography)"
# 2.25.2+: dondurulan ondrej/php PPA'sından packages.sury.org'a geçiş (paketlere dokunmaz; olmazsa eski ayar kalır)
bash "$SRC/deploy/php/depo.sh" gecis || true
REQ=requirements.lock.txt
"$DST/venv/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || REQ=requirements.txt
"$DST/venv/bin/pip" install -q -U "setuptools>=78.1.1" 2>&1 | grep -v 'already satisfied' || true  # eskisinde bilinen açıklar var
PIPLOG=$(mktemp)
if ! "$DST/venv/bin/pip" install -q -r "$SRC/$REQ" >"$PIPLOG" 2>&1; then
  echo "   UYARI: Python bağımlılıkları güncellenemedi, kurulu sürümlerle devam ediliyor:"; tail -5 "$PIPLOG" | sed 's/^/     /'
fi
rm -f "$PIPLOG"

say "5/6 systemd birimleri"
for u in hostpanel-helper.service hostpanel.service hostpanel-backup.service hostpanel-backup.timer hostpanel-mailpolicy.service hostpanel-webmail.service hostpanel-mailimport.service; do
  cmp -s "$SRC/deploy/systemd/$u" "/etc/systemd/system/$u" || install -m 644 "$SRC/deploy/systemd/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable --now hostpanel-backup.timer >/dev/null

# fail2ban kurallari da surumle birlikte yenilenir (2.14: eski panel kurali gunluk satirini hic yakalamiyordu)
F2B=0
for f in hostpanel hostpanel-scan; do
  if [ -f "/etc/fail2ban/filter.d/$f.conf" ] && ! cmp -s "$SRC/deploy/fail2ban/$f-filter.conf" "/etc/fail2ban/filter.d/$f.conf"; then
    install -m 644 "$SRC/deploy/fail2ban/$f-filter.conf" "/etc/fail2ban/filter.d/$f.conf"; F2B=1
  fi
done
[ $F2B = 0 ] || { fail2ban-client reload >/dev/null 2>&1 && echo "   fail2ban kuralları yenilendi" || warn "fail2ban yenilenemedi"; }

say "6/6 Servisler yeniden başlatılıyor"
systemctl restart hostpanel-helper; sleep 1; systemctl restart hostpanel
# e-posta sistemi kuruluysa onun servisleri de yeni kodla açılır (kurulu değilse dokunulmaz)
systemctl try-restart hostpanel-mailpolicy hostpanel-webmail hostpanel-mailimport 2>/dev/null || true
chmod 600 "$DST"/data/panel.db* 2>/dev/null || true
if health && nginx_upstream "$TCP" "$SOCK" ":" "" && via_nginx; then
  echo "   OK  helper: $(python3 "$DST/helper/hpctl.py" ping | grep -o '"actions": [0-9]*')"
  echo "   OK  panel /login -> 200"
  # panelin nginx dosyası da sürümle birlikte yenilenir (nginx -t geçmezse eskisi geri konur)
  T="$SRC/deploy/nginx/panel.conf.tmpl"; TREV=/etc/hostpanel/panel-vhost.rev
  if [ "$(sha256sum < "$T")" != "$(cat "$TREV" 2>/dev/null)" ]; then
    if bash "$SRC/deploy/system-setup.sh" --vhost && via_nginx; then sha256sum < "$T" > "$TREV"
    else warn "Panelin nginx dosyası yenilenemedi, eskisiyle devam ediliyor"; fi
  fi
  say "Yayın tamam. Yedek: $B"
else
  warn "Sağlık kontrolü başarısız"
  journalctl -u hostpanel -u hostpanel-helper -n 30 --no-pager || true
  restore "$B"
  exit 1
fi
