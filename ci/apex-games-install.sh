#!/bin/sh
# Installs the Games entry: Steam with Steam Play, and Wine for Windows programs.
#
# It runs from the update window, on a machine that is already installed, with
# the network up. Everything it does is apt; the window only shows the output.
# The marker it writes at the end is what the window reads to know the work is
# done, so the button never has to lie about it.
set -u
export DEBIAN_FRONTEND=noninteractive

MARK=/var/lib/apex/games-installed
LOG=/var/log/apex-games.log

say() {
  echo "==> $*"
  # the serial console carries the same lines, so a check can wait on them
  echo "APEX-GAMES: $*" > /dev/ttyS0 2>/dev/null || true
}

if [ "$(id -u)" != "0" ]; then
  echo "this has to run as root"
  exit 1
fi

say "enabling 32-bit packages (Steam and Wine need them)"
dpkg --add-architecture i386 || true

say "reading the package lists"
apt-get update || { echo "could not reach the archives; nothing changed"; exit 1; }

# steam-installer is Debian's Steam bootstrap: it installs the client, and the
# client fetches its own updates and Proton the first time they are needed.
say "installing Steam"
apt-get install -y --no-install-recommends steam-installer || {
  echo "Steam could not be installed from the archives"
  echo "APEX-GAMES-FAILED steam" > /dev/ttyS0 2>/dev/null || true
  exit 2
}

say "installing Wine, both architectures, and winetricks"
apt-get install -y --no-install-recommends wine wine64 wine32 winetricks || {
  echo "Wine could not be installed from the archives"
  echo "APEX-GAMES-FAILED wine" > /dev/ttyS0 2>/dev/null || true
  exit 3
}

say "adding the Games entries to the launcher"
for name in steam wine; do
  case "$name" in
    steam) exec_line="/usr/games/steam"; title="Steam"; comment="Steam, with Steam Play for Windows games" ;;
    wine)  exec_line="/usr/local/bin/apex-wine"; title="Wine"; comment="Run a Windows program with Wine" ;;
  esac
  cat > "/usr/share/applications/apex-$name.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$title
Comment=$comment
Exec=$exec_line
Icon=$name
Terminal=false
Categories=Game;
EOF
done

mkdir -p /var/lib/apex
{
  echo "installed $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  echo "steam: $(command -v steam || echo missing)"
  echo "wine: $(command -v wine || echo missing)"
} > "$MARK"

say "done"
echo "Games are installed. Steam is in the launcher; the first start downloads the client and Proton."
echo "APEX-GAMES-DONE" > /dev/ttyS0 2>/dev/null || true
exit 0
