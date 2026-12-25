#!/bin/sh
# apex-lang en|ar - set this account's language, for the next login.
#
# The session reads ~/.config/environment.d on the way in and lightdm reads
# ~/.dmrc, so both are written. When the account is allowed to, the system
# locale is set as well; when it is not, the user-level files still do the job.
set -eu

want="${1:-en}"
case "$want" in
  ar|ar_EG|ar_EG.UTF-8) loc="ar_EG.UTF-8"; name="Arabic" ;;
  en|en_US|en_US.UTF-8) loc="en_US.UTF-8"; name="English" ;;
  *) echo "usage: apex-lang en|ar" >&2; exit 2 ;;
esac

mkdir -p "$HOME/.config/environment.d"
printf 'LANG=%s\nLANGUAGE=%s\n' "$loc" "$loc" \
  > "$HOME/.config/environment.d/10-apex-locale.conf"

printf '[Desktop]\nLanguage=%s\n' "$loc" > "$HOME/.dmrc"
chmod 0644 "$HOME/.dmrc"

# system-wide, when this account may: it is what new sessions and the console
# read, and it keeps the choice after the user-level files are cleaned
if command -v localectl >/dev/null 2>&1; then
  sudo -n localectl set-locale "LANG=$loc" >/dev/null 2>&1 || true
fi

echo "language: $name ($loc)"
