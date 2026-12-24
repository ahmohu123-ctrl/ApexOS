#!/bin/sh
# The commands behind the update window. Everything here is what Debian itself
# would run; the window only shows it.
set -u
export DEBIAN_FRONTEND=noninteractive
echo "==> apt-get update"
apt-get update || { echo "could not reach the archives; nothing changed"; exit 1; }
echo "==> apt-get dist-upgrade"
apt-get -y -o Dpkg::Options::=--force-confold dist-upgrade
rc=$?
apt-get -y autoremove --purge >/dev/null 2>&1 || true
echo "==> finished with status $rc"
exit $rc
