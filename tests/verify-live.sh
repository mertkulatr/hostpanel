#!/usr/bin/env bash
# Canlı paneli uçtan uca doğrular (geçici yönetici ile), sonra tüm izleri temizler.
# Hiçbir servisi durdurmaz.   sudo bash /opt/hostpanel-src/tests/verify-live.sh
set -uo pipefail
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }
PY="sudo -u hostpanel /opt/hostpanel/venv/bin/python"
$PY - <<'P'
import sys, time; sys.path.insert(0, "/opt/hostpanel/app")
from core import q, ph
q("DELETE FROM admins WHERE username=?", ("hp-verify",))
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("hp-verify", ph.hash("TestSifre12345"), "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", int(time.time())))
P
SINCE=$(date '+%Y-%m-%d %H:%M:%S')
HP_BASE=http://127.0.0.1:8000 HP_USER=hp-verify /opt/hostpanel/venv/bin/python /opt/hostpanel-src/tests/t_panel.py > /tmp/hp-verify.log 2>&1
rc=$?
grep -vE '^ok ' /tmp/hp-verify.log | tail -5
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
echo "servisler: $(systemctl is-active hostpanel hostpanel-helper | tr '\n' ' ')"
[ $rc = 0 ] && echo "=== CANLI DOGRULAMA GECTI ===" || echo "=== CANLI DOGRULAMADA HATA ==="
exit $rc
