#!/usr/bin/env bash
# Hostpanel uçtan uca testleri. Canlı servislere dokunmaz: helper'ın kopyası ayrı sokette, panelin kopyası ayrı
# portta, panel veritabanının kopyasıyla çalışır. Test siteleri (*.invalid) gerçek nginx/php-fpm/MariaDB
# üzerinde oluşturulur ve sonunda silinir. "all" takımları aynı anda, birbirinden ayrı ortamlarda çalıştırır.
#   sudo bash /opt/hostpanel-src/tests/run.sh [helper|panel|accounts|mail|transfer|logarc|usage|ftp|ssl|firewall|cow|unit|adres|all]
#   sudo bash /opt/hostpanel-src/tests/run.sh up|down      # elle denemek için ortam (port 8001)
set -uo pipefail
SRC=/opt/hostpanel-src
WHAT=${1:-all}
[ "$(id -u)" = 0 ] || { echo "root olarak çalıştır"; exit 1; }

if [ "$WHAT" = firewall ]; then   # kendi ağ alanını ve nginx sürecini açar, ortam gerekmez
  python3 $SRC/tests/t_firewall.py && echo "=== firewall: GECTI ===" || { echo "=== firewall: HATA VAR ==="; exit 1; }
  exit 0
fi
if [ "$WHAT" = adres ]; then      # panel adresi, posta IP havuzu; ayrı bir Postfix kopyasıyla
  python3 $SRC/tests/t_adres.py && bash $SRC/tests/t_adres_nginx.sh && echo "=== adres: GECTI ===" || { echo "=== adres: HATA VAR ==="; exit 1; }
  exit 0
fi
if [ "$WHAT" = unit ]; then       # geçici dizinde, taklit çağrılarla; ortam gerekmez
  rc=0
  python3 $SRC/tests/t_unit.py helper || rc=1
  /opt/hostpanel/venv/bin/python $SRC/tests/t_unit.py panel || rc=1
  [ $rc = 0 ] && echo "=== unit: GECTI ===" || echo "=== unit: HATA VAR ==="; exit $rc
fi
if [ "$WHAT" = all ]; then
  LOGS=$(mktemp -d); rc=0; pids=()
  for s in helper panel accounts mail transfer logarc usage ftp ssl firewall cow unit adres; do bash "$0" "$s" > "$LOGS/$s.log" 2>&1 & pids+=($!); done
  for p in "${pids[@]}"; do wait "$p" || rc=1; done
  for s in helper panel accounts mail transfer logarc usage ftp ssl firewall cow unit adres; do echo "######## $s"; cat "$LOGS/$s.log"; done
  rm -rf "$LOGS"
  echo; [ $rc = 0 ] && echo "=== TUM TESTLER GECTI ===" || echo "=== TESTLERDE HATA VAR ==="
  exit $rc
fi

case "$WHAT" in
  helper) I=helper; PORT=8001; DOMS="hptest hpclone";;
  panel) I=panel; PORT=8002; DOMS="hptest2 hpdemo";;
  accounts) I=accounts; PORT=8003; DOMS="hpcust1 hpcust2 hpcust1b hpres1";;
  mail) I=mail; PORT=8004; DOMS="";;
  usage) I=usage; PORT=8007; DOMS="hpkul1 hpkul2"; export HP_USAGE_TAG=usage HP_USAGE_STEP=2;;
  ftp) I=ftp; PORT=8008; DOMS="hpftp1 hpftp2";;
  ssl) I=ssl; PORT=8009; DOMS="hpssl1 hpssl2"; export HP_CERT_CA=/tmp/hp-test-ssl/ca.pem;;
  logarc) I=logarc; PORT=8006; DOMS="hplog1 hplog2";;
  cow) I=cow; PORT=8010; DOMS=""; export HP_MAILCOW_CONF=/tmp/hp-test-cow/mailcow/mailcow.conf HP_DOCKER=/tmp/hp-test-cow/docker;;
  transfer) I=transfer; PORT=8005; DOMS="hpaktar1 hpaktar2 hpaktar3";;
  up|down) I=manual; PORT=8001; DOMS="hptest hpclone hptest2 hpdemo hpcust1 hpcust2 hpcust1b hpkul1 hpkul2 hpftp1"; export HP_USAGE_TAG=manual HP_USAGE_STEP=20;;
  *) echo "bilinmeyen test: $WHAT"; exit 2;;
esac
T=/usr/local/lib/hp-test-$I
L=/tmp/hp-test-$I
export HP_T=$T HP_SOCK=/run/hostpanel/test-$I.sock HP_TEST_DB=/opt/hostpanel/data/panel-test-$I.db
export HP_CONF_DIR=$L/conf HP_BASE=http://127.0.0.1:$PORT

up() {
  down quiet
  mkdir -p $T && cp -r $SRC/helper/. $T/ && cp -r $SRC/app $T/app
  find $T -name __pycache__ -prune -exec rm -rf {} +
  chmod -R u=rwX,go=rX $T
  mkdir -p $L/conf && chmod 700 $L
  cp -r $SRC/mail $T/mail; chmod -R u=rwX,go=rX $T/mail
  # e-posta sistemi yalnızca dosya üretir (HP_MAIL_ROOT), gerçek postfix/dovecot'a dokunmaz
  export HP_MAIL_ROOT=$L/mailroot; mkdir -p $HP_MAIL_ROOT
  if [ $I = accounts ] || [ $I = mail ] || [ $I = cow ] || [ $I = transfer ]; then
    echo '{"backend":"own"}' > $L/conf/mail-backend.json
    echo '{"active":true,"host":"mail.hptest.invalid"}' > $L/conf/mail-own.json
  fi
  # ayrı yapılandırma dizini: testler canlı bildirim/uzak yedek ayarlarına dokunmaz
  HP_FW_ROOT=$L/fw HP_JOBS=$L/jobs.json HP_MIGRATE=0 HP_NOTIFY_LOOP=0 HP_QUOTA_LOOP=0 HP_REMOTE_TEST_LOCAL=1 HP_XFER_TEST=1 HP_LOGARC_TAG=$I HP_FTP_TAG=$I HP_LOGARC_CA=$L/kok.pem HP_LOGARC_TSA=http://127.0.0.1:8016 HP_WEBMAIL_SOCK=$HP_SOCK.webmail \
    HP_UPDATE_UNIT=hostpanel-update-test-$I HP_UPDATE_LOG=$L/update.log \
    nohup python3 $T/helper.py > $L/helper.log 2>&1 < /dev/null &
  sqlite3 /opt/hostpanel/data/panel.db ".backup '$HP_TEST_DB'"
  chown hostpanel:hostpanel $HP_TEST_DB; chmod 600 $HP_TEST_DB
  for _ in $(seq 1 50); do [ -S $HP_SOCK ] && break; sleep 0.1; done
  sudo -u hostpanel env HP_DB=$HP_TEST_DB /opt/hostpanel/venv/bin/python - <<EOF
import sys, time; sys.path.insert(0, "$T/app")
from core import q, ph, init_db
init_db()
q("DELETE FROM admins WHERE username IN ('tester','gecici','acctadmin')")
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("acctadmin", ph.hash("TestSifre12345"), "KRSXG5CTMVRXEZLUKRSXG5CT", int(time.time())))
q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last) VALUES(?,?,?,?,0)",
  ("tester", ph.hash("TestSifre12345"), "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", int(time.time())))
EOF
  (cd /tmp && exec sudo -u hostpanel env HP_DB=$HP_TEST_DB HP_SOCK=$HP_SOCK \
    /opt/hostpanel/venv/bin/uvicorn main:app --app-dir $T/app --host 127.0.0.1 --port $PORT) \
    > $L/panel.log 2>&1 < /dev/null &
  for _ in $(seq 1 100); do curl -s -o /dev/null $HP_BASE/login && break; sleep 0.1; done
}

down() {
  pkill -f "^python3 $T/helper.py"; pkill -f "uvicorn main:app --app-dir $T/app"; sleep 0.5
  rm -rf $T $HP_TEST_DB $HP_TEST_DB-journal $HP_SOCK $HP_SOCK.webmail $L
  if [ -e /etc/nginx/conf.d/hostpanel-log-$I.conf ]; then flock /run/hostpanel/config.lock rm -f /etc/nginx/conf.d/hostpanel-log-$I.conf; nginx -t 2>/dev/null && systemctl reload nginx; fi
  rm -rf /var/lib/hostpanel-log-$I /var/log/hostpanel-5651-$I
  for d in $DOMS; do
    rm -rf /var/backups/hostpanel/$d.invalid /var/backups/hostpanel/_deleted/*$d.invalid-*
    rm -f /var/log/nginx/$d.invalid.*
  done
  if [ -e /etc/nginx/conf.d/hostpanel-trafik-$I.conf ]; then flock /run/hostpanel/config.lock rm -f /etc/nginx/conf.d/hostpanel-trafik-$I.conf; nginx -t 2>/dev/null && systemctl reload nginx; fi
  rm -rf /var/log/hostpanel-trafik-$I
  if [ -e /run/systemd/system/hostpanel-ftp-$I.service ]; then systemctl stop hostpanel-ftp-$I; rm -f /run/systemd/system/hostpanel-ftp-$I.service; systemctl daemon-reload; fi
  rm -rf /etc/hostpanel/ftp-$I /var/log/hostpanel-ftp-$I
  [ "${1:-}" = quiet ] || echo "test ortami kaldirildi"
}

if [ "$WHAT" = down ]; then down; exit 0; fi
up
if [ "$WHAT" = up ]; then disown -a; echo "test ortami hazir: $HP_BASE (tester / TestSifre12345)"; exit 0; fi
rc=0
case "$WHAT" in
  helper)
    python3 $SRC/tests/t_helper.py all || rc=1
    python3 $SRC/tests/t_helper.py create >/dev/null; python3 $SRC/tests/t_helper.py wp || rc=1;;
  *) /opt/hostpanel/venv/bin/python $SRC/tests/t_$WHAT.py || rc=1;;
esac
grep -q Traceback $L/panel.log && { echo "PANEL LOGUNDA TRACEBACK:"; grep -B2 -A20 Traceback $L/panel.log | head -60; rc=1; }
grep -q Traceback $L/helper.log && { echo "HELPER LOGUNDA TRACEBACK:"; grep -A20 Traceback $L/helper.log | head -40; }
down
echo; [ $rc = 0 ] && echo "=== $WHAT: GECTI ===" || echo "=== $WHAT: HATA VAR ==="
exit $rc
