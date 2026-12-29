#!/usr/bin/env bash
# Canlı paneli uçtan uca doğrular (geçici yönetici ile), sonra tüm izleri temizler.
# Hiçbir servisi durdurmaz.   sudo bash /opt/hostpanel-src/tests/verify-live.sh
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }
PY="sudo -u hostpanel /opt/hostpanel/venv/bin/python"
# Kullanıcının kayıtlı ayarları: test bunlara dokunmamalı; dokunursa kopyası saklanır ve doğrulama hata verir
CONF=/var/lib/hostpanel-helper; KEEP=$(mktemp -d /root/.hp-verify.XXXXXX)
settings() { for f in notify.json remote.json logarc.json usage_limits.json ftp.json retention.json; do [ -f "$1/$f" ] && (cd "$1" && sha256sum "$f"); done
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print({k: d.get(k) for k in ("mode","level","allow","deny")})' "$1/firewall.json" 2>/dev/null; }
for f in notify.json remote.json logarc.json usage_limits.json ftp.json retention.json firewall.json; do [ -f $CONF/$f ] && cp -p $CONF/$f "$KEEP/"; done
$PY - <<'P'
import sys, time; sys.path.insert(0, "/opt/hostpanel/app")
from core import q, ph
q("DELETE FROM admins WHERE username=?", ("hp-verify",))
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("hp-verify", ph.hash("TestSifre12345"), "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", int(time.time())))
P
# Panel yalnızca nginx'in açabildiği bir soketi dinler; test boyunca geçici bir köprü kurulur
python3 -I - <<'P' &
import socket, threading
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 8009)); s.listen(64)
def pump(a, b):
    try:
        while (d := a.recv(65536)): b.sendall(d)
    except OSError: pass
    try: b.shutdown(socket.SHUT_WR)
    except OSError: pass
while True:
    c, _ = s.accept()
    u = socket.socket(socket.AF_UNIX); u.connect("/run/hostpanel-web/panel.sock")
    threading.Thread(target=pump, args=(c, u), daemon=True).start(); threading.Thread(target=pump, args=(u, c), daemon=True).start()
P
BRIDGE=$!; trap 'kill $BRIDGE 2>/dev/null' EXIT; sleep 0.5
SINCE=$(date '+%Y-%m-%d %H:%M:%S')
PD=$(. /etc/hostpanel/hostpanel.conf; echo "$PANEL_DOMAIN")
HP_EDGE="$PD" HP_BASE=http://127.0.0.1:8009 HP_USER=hp-verify HP_TEST_DB=/opt/hostpanel/data/panel.db /opt/hostpanel/venv/bin/python /opt/hostpanel-src/tests/t_panel.py > /tmp/hp-verify.log 2>&1
rc=$?
grep -vE '^ok ' /tmp/hp-verify.log | tail -5
# nginx katmanı: oturumsuz büyük gövde kabul edilmez, duran dosyalar sıkıştırılır ve önbelleğe alınır
ng() { curl -sk -m 20 --resolve "$PD:443:127.0.0.1" "$@"; }
nk() { [ "$2" = "$3" ] || { echo "FAIL $1: $2 (beklenen $3)"; rc=1; }; }
BIG=$(mktemp); head -c 20000000 /dev/zero > "$BIG"
nk "oturumsuz buyuk yukleme girise yonlenir" "$(ng -o /dev/null -w '%{http_code} %{redirect_url}' -F "files=@$BIG" "https://$PD/sites/hptest2.invalid/files/upload")" "302 https://$PD/login?next=/"
nk "baska adrese buyuk govde reddedilir" "$(ng -o /dev/null -w '%{http_code}' -F "x=@$BIG" "https://$PD/account/theme")" 413
nk "stil dosyasi sikistirilir" "$(ng -D - -o /dev/null -H 'Accept-Encoding: gzip' "https://$PD/static/style.css?v=1" | tr -d '\r' | grep -ciE '^(content-encoding: gzip|cache-control: public, max-age=31536000, immutable)$')" 2
rm -f "$BIG"
tb=$(journalctl -u hostpanel -u hostpanel-helper --since "$SINCE" --no-pager | grep -ci traceback)
echo "traceback: $tb"; [ "$tb" = 0 ] || rc=1
$PY - <<'P'
import sys; sys.path.insert(0, "/opt/hostpanel/app")
from core import q
a = q("SELECT id FROM admins WHERE username=?", ("hp-verify",), one=True)
if a:
    q("DELETE FROM sessions WHERE admin_id=?", (a["id"],)); q("DELETE FROM admins WHERE id=?", (a["id"],))
q("DELETE FROM audit WHERE admin IN (?, ?)", ("hp-verify", "gecici")); q("DELETE FROM login_fail")
P
python3 /opt/hostpanel/helper/hpctl.py job_clear >/dev/null
rm -rf /var/backups/hostpanel/hptest2.invalid /var/backups/hostpanel/_deleted/hp*; rm -f /var/log/nginx/hptest2* /tmp/hp-verify.log
if [ "$(settings "$KEEP")" = "$(settings $CONF)" ]; then rm -f "$KEEP"/*.json; rmdir "$KEEP"; echo "kayitli ayarlar: degismedi"
else echo "HATA: kayitli ayarlar test sirasinda degisti; onceki hali: $KEEP"; rc=1; fi
echo "servisler: $(systemctl is-active hostpanel hostpanel-helper | tr '\n' ' ')"
[ $rc = 0 ] && echo "=== CANLI DOGRULAMA GECTI ===" || echo "=== CANLI DOGRULAMADA HATA ==="
exit $rc
