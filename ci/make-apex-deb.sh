#!/bin/bash
# Build the apex-desktop package out of what the image already installed.
#
# Why a package: an installed system has to be able to receive a fix to
# ApexOS's own pieces through the update window, the same way it receives
# everything else. Files dropped in by the image builder can never be updated;
# files owned by a package can.
set -euo pipefail
INC="${1:?usage: make-apex-deb.sh <includes.chroot> <outdir> [version]}"
OUT="${2:?usage: make-apex-deb.sh <includes.chroot> <outdir> [version]}"
VER="${3:-$(cat "$(dirname "$0")/apex-version")}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
PKG="$WORK/apex-desktop"
mkdir -p "$PKG/DEBIAN" "$PKG/usr/local/bin" "$PKG/usr/share/applications" "$PKG/etc/sudoers.d"

# the scripts the image installs, exactly as they are in the image
for f in "$INC"/usr/local/bin/apex-*; do
  [ -e "$f" ] || continue
  install -m 0755 "$f" "$PKG/usr/local/bin/$(basename "$f")"
done
for f in "$INC"/usr/share/applications/apex-*.desktop; do
  [ -e "$f" ] || continue
  install -m 0644 "$f" "$PKG/usr/share/applications/$(basename "$f")"
done
for f in "$INC"/etc/sudoers.d/apex*; do
  [ -e "$f" ] || continue
  install -m 0440 "$f" "$PKG/etc/sudoers.d/$(basename "$f")"
done

cat > "$PKG/DEBIAN/control" <<CTL
Package: apex-desktop
Version: $VER
Section: x11
Priority: optional
Architecture: all
Maintainer: ApexOS <apex@localhost>
Depends: python3, python3-gi, gir1.2-gtk-3.0
Description: ApexOS desktop pieces
 The shell, the settings window, the welcome, the update window and the
 installer helper that make an ApexOS install an ApexOS install. They live in
 a package so an installed system can receive fixes through the update window
 instead of having to be reinstalled.
CTL

# the conffiles belong to the package: keep them on upgrade
find "$PKG/etc" -type f 2>/dev/null | sed "s|^$PKG||" > "$PKG/DEBIAN/conffiles" || true

mkdir -p "$OUT"
deb="$OUT/apex-desktop_${VER}_all.deb"
dpkg-deb --build --root-owner-group "$PKG" "$deb" >/dev/null
echo "$deb"
