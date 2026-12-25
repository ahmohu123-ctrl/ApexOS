#!/bin/sh
# Turns the password prompt on or off for the account that owns this machine.
# Settings calls this; nothing else does.
set -eu
WANT="${1:-}"
CONF=/etc/lightdm/lightdm.conf.d/50-apex.conf
CONF2=/etc/lightdm/lightdm.conf
USER_NAME=$(id -un "${SUDO_USER:-root}" 2>/dev/null || echo "${SUDO_USER:-apex}")

[ -f "$CONF" ] || { mkdir -p /etc/lightdm/lightdm.conf.d; : > "$CONF"; }

case "$WANT" in
  on)
    sed -i "/^autologin-user=/d" "$CONF"
    printf 'autologin-user=%s\nautologin-user-timeout=0\nautologin-session=apex\n' "$USER_NAME" >> "$CONF"
    ;;
  off)
    sed -i "/^autologin-user=/d" "$CONF"
    printf 'autologin-user=\nautologin-user-timeout=0\n' >> "$CONF"
    ;;
  *) echo "usage: apex-autologin on|off"; exit 2 ;;
esac
echo "autologin is now $WANT for $USER_NAME"
