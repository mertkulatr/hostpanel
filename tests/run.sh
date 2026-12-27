#!/usr/bin/env bash
# Hostpanel uçtan uca testleri. Canlı servislere dokunmaz: helper'ın kopyası ayrı sokette
# (/run/hostpanel/test.sock), panelin kopyası 127.0.0.1:8001'de, panel veritabanının kopyasıyla çalışır.
# Test siteleri (*.invalid) gerçek nginx/php-fpm/MariaDB üzerinde oluşturulur ve sonunda silinir.
#   sudo bash /opt/hostpanel-src/tests/run.sh [helper|panel|all]
set -uo pipefail
SRC=/opt/hostpanel-src
T=/usr/local/lib/hp-test
WHAT=${1:-all}
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }

up() {
  down quiet
  mkdir -p $T && cp -r $SRC/helper/. $T/ && cp -r $SRC/app $T/app
  find $T -name __pycache__ -prune -exec rm -rf {} +
  chmod -R u=rwX,go=rX $T
  mkdir -p /tmp/hp-test-conf && chmod 700 /tmp/hp-test-conf
  # ayrı yapılandırma dizini: testler canlı bildirim/uzak yedek ayarlarına dokunmaz
  HP_JOBS=/tmp/hp-test-jobs.json HP_SOCK=/run/hostpanel/test.sock HP_CONF_DIR=/tmp/hp-test-conf \
    HP_MIGRATE=0 HP_NOTIFY_LOOP=0 HP_QUOTA_LOOP=0 HP_REMOTE_TEST_LOCAL=1 HP_UPDATE_UNIT=hostpanel-update-test HP_UPDATE_LOG=/tmp/hp-test-update.log \
    nohup python3 $T/helper.py > /tmp/hp-test.log 2>&1 < /dev/null &
  cp /opt/hostpanel/data/panel.db /opt/hostpanel/data/panel-test.db
  chown hostpanel:hostpanel /opt/hostpanel/data/panel-test.db; chmod 600 /opt/hostpanel/data/panel-test.db
  sleep 1.5
  (cd /tmp && sudo -u hostpanel env HP_DB=/opt/hostpanel/data/panel-test.db HP_SOCK=/run/hostpanel/test.sock \
    nohup /opt/hostpanel/venv/bin/uvicorn main:app --app-dir $T/app --host 127.0.0.1 --port 8001 \
    > /tmp/hp-panel-test.log 2>&1 < /dev/null &)
  sleep 2.5
  sudo -u hostpanel env HP_DB=/opt/hostpanel/data/panel-test.db /opt/hostpanel/venv/bin/python - <<EOF
import sys, time; sys.path.insert(0, "$T/app")
from core import q, ph, init_db
init_db()
q("DELETE FROM admins WHERE username IN ('tester','gecici','acctadmin')")
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("acctadmin", ph.hash("TestSifre12345"), "KRSXG5CTMVRXEZLUKRSXG5CT", int(time.time())))
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("tester", ph.hash("TestSifre12345"), "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", int(time.time())))
EOF
}

down() {
  pkill -f "^python3 $T/helper.py" ; pkill -f "^/opt/hostpanel/venv/bin/python3 /opt/hostpanel/venv/bin/uvicorn main:app --app-dir $T" ; sleep 1
  rm -rf $T /opt/hostpanel/data/panel-test.db /run/hostpanel/test.sock /tmp/hp-test-conf /tmp/hp-test-update.log
  rm -rf /var/backups/hostpanel/_deleted/*.invalid* /var/backups/hostpanel/_deleted/*.invalid-*
  for d in hptest hptest2 hpdemo hpclone hpcust1 hpcust2 hpcust1b; do rm -rf /var/backups/hostpanel/$d.invalid; rm -f /var/log/nginx/$d.invalid.*; done
  [ "${1:-}" = quiet ] || echo "test ortami kaldirildi"
}

if [ "$WHAT" = down ]; then down; exit 0; fi
up
if [ "$WHAT" = up ]; then echo "test ortami hazir: http://127.0.0.1:8001 (tester / TestSifre12345)"; exit 0; fi
rc=0
if [ "$WHAT" = helper ] || [ "$WHAT" = all ]; then
  python3 $SRC/tests/t_helper.py all || rc=1
  python3 $SRC/tests/t_helper.py create >/dev/null; python3 $SRC/tests/t_helper.py wp || rc=1
fi
if [ "$WHAT" = panel ] || [ "$WHAT" = all ]; then
  /opt/hostpanel/venv/bin/python $SRC/tests/t_panel.py || rc=1
fi
if [ "$WHAT" = accounts ] || [ "$WHAT" = all ]; then
  /opt/hostpanel/venv/bin/python $SRC/tests/t_accounts.py || rc=1
fi
grep -q Traceback /tmp/hp-panel-test.log && { echo "PANEL LOGUNDA TRACEBACK:"; grep -B2 -A20 Traceback /tmp/hp-panel-test.log | head -60; rc=1; }
grep -q Traceback /tmp/hp-test.log && { echo "HELPER LOGUNDA TRACEBACK:"; grep -A20 Traceback /tmp/hp-test.log | head -40; }
rm -f /tmp/hp-test-jobs.json
down
echo; [ $rc = 0 ] && echo "=== TUM TESTLER GECTI ===" || echo "=== TESTLERDE HATA VAR ==="
exit $rc
