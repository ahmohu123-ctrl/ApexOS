#!/bin/bash
# Everything the ISO is made of, run inside a Debian bookworm container.
# It lives in a file rather than inline in the workflow because the quoting of
# a multi-line shell script inside YAML inside a single-quoted docker argument
# is exactly what broke the last two builds.
set -euo pipefail

apt-get update
apt-get install -y --no-install-recommends \
  live-build debootstrap squashfs-tools xorriso isolinux syslinux-common syslinux-efi \
  mtools dosfstools grub-efi-amd64-bin grub-pc-bin xz-utils zstd ca-certificates \
  curl python3 python3-pil

bash ci/provision.sh
sh auto/config
lb build 2>&1 | tee /build/build.log

# The first menu the stick shows is written by live-build and carries the name
# of the distribution it was built on. Rewrite every generated menu, then
# rebuild only the image: this is what makes the boot menu say ApexOS on both
# BIOS (isolinux) and EFI (grub).
# Every boot menu says ApexOS, on BIOS and on EFI, with the two ways back into
# a machine that will not start properly. The big title on the BIOS menu is a
# picture, so it is replaced, not renamed.
python3 ci/brand-boot-menus.py binary \
  config/includes.chroot/usr/share/plymouth/themes/apex/splash.png

grep -rl "Debian GNU/Linux" binary/ 2>/dev/null | while read -r f; do
  sed -i "s|Debian GNU/Linux 12 (bookworm)|ApexOS|g; s|Debian GNU/Linux|ApexOS|g" "$f"
done || true
# live-build stamps its stages: without clearing the stamp it prints "Skipping
# binary_iso, already done" and the image on disk is the one built before the
# menus were rewritten. That is exactly how a build shipped with Debian's menu
# after the menu had been replaced.
rm -f .build/binary_iso* live-image-amd64.hybrid.iso
lb binary_iso 2>&1 | tee -a /build/build.log
# and prove it, from the finished image, not from the working tree
xorriso -osirrox on -indev live-image-amd64.hybrid.iso \
  -extract /isolinux/isolinux.cfg /tmp/iso-isolinux.cfg >/dev/null 2>&1 || true
echo "---- the menu inside the finished image ----"
grep -E "menu label|label |menu title" /tmp/iso-isolinux.cfg 2>/dev/null || echo "could not read the menu back"

echo "---- what the menus say now ----"
grep -h -i "label\|menu label\|title\|menuentry" binary/isolinux/*.cfg 2>/dev/null | head -20 || true
grep -h -i "^menuentry\|^set default\|^menu label" binary/boot/grub/*.cfg 2>/dev/null | head -20 || true
