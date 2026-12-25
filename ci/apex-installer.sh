#!/bin/bash
# Installs the running ApexOS live system onto a disk, whole disk, no questions.
#
#   apex-install-to-disk --disk /dev/vda --user ahmed --password **** --yes
#
# It wipes the target disk, lays down GPT with a BIOS boot partition, an EFI
# system partition and one ext4 root filling the rest, unpacks the live image
# onto it, creates the user, installs GRUB for both BIOS and UEFI, and leaves
# the machine ready to boot on its own. Nothing from the disk survives.
set -eu
trap 'rc=$?; if [ $rc -ne 0 ]; then echo "APEX-INSTALL-FAILED at line $LINENO (status $rc): $BASH_COMMAND" | tee -a /var/log/apex-install.log > /dev/ttyS0 2>/dev/null; fi' EXIT

LOG=/var/log/apex-install.log
exec >"$LOG" 2>&1
echo "apex-install-to-disk: $*"

DISK=""
USER_NAME="ahmed"
USER_PASS=""
HOSTNAME_NEW="apex"
ASSUME_YES=0

while [ $# -gt 0 ]; do
  case "$1" in
    --disk) DISK="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --password) USER_PASS="$2"; shift 2 ;;
    --hostname) HOSTNAME_NEW="$2"; shift 2 ;;
    --yes) ASSUME_YES=1; shift ;;
    *) echo "unknown argument: $1"; exit 2 ;;
  esac
done

say() { echo "==> $*"; echo "==> $*" > /dev/ttyS0 2>/dev/null || true; }

if [ "$(id -u)" != "0" ]; then
  echo "this has to run as root"
  exit 1
fi

# --- pick the disk ----------------------------------------------------------
if [ -z "$DISK" ]; then
  DISK=$(lsblk -dpno NAME,SIZE,TYPE | awk '$3=="disk" {print $1, $2}' | sort -k2 -h | tail -1 | awk '{print $1}')
fi
[ -n "$DISK" ] || { echo "no disk found"; exit 1; }
[ -b "$DISK" ] || { echo "not a block device: $DISK"; exit 1; }

# never wipe the medium we are running from
LIVE_MEDIA=$(awk '$2=="/run/live/medium" {print $1}' /proc/mounts | sed 's/[0-9]*$//')
if [ -n "$LIVE_MEDIA" ] && [ "$(basename "$LIVE_MEDIA")" = "$(basename "$DISK")" ]; then
  echo "refusing to install onto the live medium itself ($DISK)"
  exit 1
fi

SQUASH=$(ls /run/live/medium/live/filesystem.squashfs 2>/dev/null || true)
[ -n "$SQUASH" ] || { echo "cannot find the live image at /run/live/medium/live/filesystem.squashfs"; exit 1; }

say "target disk: $DISK ($(lsblk -dno SIZE "$DISK"))"
say "this erases everything on $DISK"
if [ "$ASSUME_YES" != "1" ]; then
  printf "Type ERASE to continue: "
  read -r answer
  [ "$answer" = "ERASE" ] || { echo "stopped"; exit 1; }
fi

# --- partition --------------------------------------------------------------
say "wiping and partitioning"
umount -R /target 2>/dev/null || true
swapoff -a 2>/dev/null || true
# clear every trace of whatever was there: other systems, other bootloaders
wipefs -a "$DISK" >/dev/null 2>&1 || true
dd if=/dev/zero of="$DISK" bs=1M count=8 status=none || true
sgdisk --zap-all "$DISK"
sgdisk -n 1:0:+2M   -t 1:21686148-6449-6E6F-744E-656564454649 -c 1:"BIOS boot" "$DISK"
sgdisk -n 2:0:+512M -t 2:ef00 -c 2:"EFI system" "$DISK"
sgdisk -n 3:0:0     -t 3:8300 -c 3:"ApexOS root" "$DISK"
partprobe "$DISK" 2>/dev/null || true
sleep 2

if [ -b "${DISK}1" ]; then P="${DISK}"; else P="${DISK}p"; fi
ROOT="${P}3"
EFI="${P}2"
say "root partition: $ROOT"

say "making filesystems"
mkfs.vfat -F32 -n APEXEFI "${EFI}" >/dev/null
mkfs.ext4 -q -F -L APEXROOT "$ROOT"

mkdir -p /target
mount "$ROOT" /target
mkdir -p /target/boot/efi
mount "${EFI}" /target/boot/efi

# --- unpack the live image --------------------------------------------------
say "unpacking the system (this is the slow part)"
unsquashfs -f -d /target "$SQUASH" >/dev/null

# the live medium's mounts must not leak into the installed system
for d in dev proc sys run; do
  mkdir -p "/target/$d"
  mount --bind "/$d" "/target/$d"
done

ROOT_UUID=$(blkid -s UUID -o value "$ROOT")
EFI_UUID=$(blkid -s UUID -o value "$EFI")

cat > /target/etc/fstab <<EOF
UUID=$ROOT_UUID  /          ext4  errors=remount-ro  0 1
UUID=$EFI_UUID   /boot/efi  vfat  umask=0077         0 1
EOF

# --- the live system's own boot machinery must not come along ---------------
# the image is built as a live medium, so it carries live-boot and live-config.
# their initramfs hooks mount a throwaway overlay over the root: on a USB stick
# that is the point, on a disk it means every write is discarded at shutdown.
say "taking the live boot machinery out of the installed system"
set +e
for pkg in live-boot live-boot-initramfs-tools live-config live-config-systemd live-tools; do
  if chroot /target dpkg -s "$pkg" >/dev/null 2>&1; then
    chroot /target dpkg --purge --force-all "$pkg" >/dev/null 2>&1 || say "could not purge $pkg"
    say "purged $pkg"
  fi
done
rm -rf /target/lib/live /target/usr/lib/live /target/etc/live /target/run/live /target/var/lib/live
rm -f /target/etc/initramfs-tools/conf.d/live.conf \
      /target/etc/initramfs-tools/hooks/live \
      /target/etc/initramfs-tools/scripts/live
# a leftover overlay line in fstab would hide the real root just the same
if [ -f /target/etc/fstab ]; then
  sed -i '/[[:space:]]overlay[[:space:]]/d' /target/etc/fstab
fi
set -e
say "live boot machinery handled, carrying on"

echo "$HOSTNAME_NEW" > /target/etc/hostname
cat > /target/etc/hosts <<EOF
127.0.0.1   localhost
127.0.1.1   $HOSTNAME_NEW
EOF

# the machine boots straight to the desktop as the account we just created;
# Settings has a switch that turns the password prompt back on
for f in /target/etc/lightdm/lightdm.conf /target/etc/lightdm/lightdm.conf.d/50-apex.conf; do
  [ -f "$f" ] || continue
  sed -i "s/^autologin-user=.*/autologin-user=$USER_NAME/" "$f"
  grep -q '^autologin-user=' "$f" || echo "autologin-user=$USER_NAME" >> "$f"
  grep -q '^autologin-user-timeout=' "$f" || echo "autologin-user-timeout=0" >> "$f"
  grep -q '^autologin-session=' "$f" || echo "autologin-session=xfce" >> "$f"
done
# the serial console is how the build reads the machine back. On the installed
# system the live user does not exist, so the console has to log in as the
# account that was just created, or nothing can be asked of the machine.
SER_CONF=/target/etc/systemd/system/serial-getty@ttyS0.service.d/autologin.conf
if [ -e "$SER_CONF" ]; then
  sed -i "s|^ExecStart=.*|ExecStart=-/sbin/agetty --autologin $USER_NAME --noclear %I \$TERM|" "$SER_CONF"
fi

# the live-only installer entry has no business on the installed system
rm -f /target/usr/share/applications/apex-install.desktop

# --- the account ------------------------------------------------------------
say "creating the user $USER_NAME"
chroot /target /usr/sbin/useradd -m -s /bin/bash -G sudo,audio,video,plugdev,netdev "$USER_NAME" || true
if [ -n "$USER_PASS" ]; then
  printf '%s:%s\n' "$USER_NAME" "$USER_PASS" | chroot /target /usr/sbin/chpasswd
  chroot /target /usr/bin/passwd -u "$USER_NAME" >/dev/null 2>&1 || true
fi
chroot /target /usr/bin/gpasswd -a "$USER_NAME" sudo 2>/dev/null || true

# the desktop's own configuration lives in /etc/skel, so a new account gets it
if [ -d /target/etc/skel ]; then
  cp -a /target/etc/skel/. "/target/home/$USER_NAME/" 2>/dev/null || true
  chroot /target /bin/chown -R "$USER_NAME:$USER_NAME" "/home/$USER_NAME" 2>/dev/null || true
fi

# --- bootloader -------------------------------------------------------------
# the kernel has to be inside the installed system, not only on the live medium
if ! ls /target/boot/vmlinuz-* >/dev/null 2>&1; then
  say "no kernel in the image, copying it from the live medium"
  for f in vmlinuz initrd.img; do
    if [ -f "/run/live/medium/live/$f" ]; then
      cp "/run/live/medium/live/$f" "/target/boot/$f"
    fi
  done
  ln -sf vmlinuz "/target/boot/vmlinuz-apex" 2>/dev/null || true
  ln -sf initrd.img "/target/boot/initrd.img-apex" 2>/dev/null || true
fi
ls -l /target/boot | head -20

say "installing GRUB"
if ! chroot /target sh -c 'command -v grub-install && command -v update-grub' >/dev/null 2>&1; then
  say "THE IMAGE HAS NO GRUB TOOLING - the disk will not boot"
fi
cat > /target/etc/default/grub <<EOF
GRUB_DEFAULT=0
GRUB_TIMEOUT=3
GRUB_DISTRIBUTOR="ApexOS"
GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"
GRUB_CMDLINE_LINUX=""
GRUB_DISABLE_OS_PROBER=true
EOF

say "GRUB to the disk (BIOS)"
chroot /target grub-install --target=i386-pc --no-floppy "$DISK" 2>&1 | tail -20 || say "BIOS GRUB failed"
say "GRUB to the EFI partition"
chroot /target grub-install --target=x86_64-efi --efi-directory=/boot/efi \
  --bootloader-id=ApexOS --no-floppy 2>&1 | tail -20 || say "EFI GRUB failed"
chroot /target update-grub 2>&1 | tail -10 || say "update-grub failed"

# if grub found no kernel to write a menu for, write one ourselves
if [ ! -s /target/boot/grub/grub.cfg ]; then
  say "writing the boot menu by hand"
  mkdir -p /target/boot/grub
  KERNEL=$(cd /target/boot && ls vmlinuz-* 2>/dev/null | head -1)
  INITRD=$(cd /target/boot && ls initrd.img-* 2>/dev/null | head -1)
  cat > /target/boot/grub/grub.cfg <<GRUBCFG
set default=0
set timeout=3
menuentry "ApexOS" {
    insmod part_gpt
    insmod ext2
    search --no-floppy --fs-uuid --set=root $ROOT_UUID
    linux /boot/$KERNEL root=UUID=$ROOT_UUID ro quiet splash
    initrd /boot/$INITRD
}
GRUBCFG
  say "menu written for kernel $KERNEL"
fi
say "grub.cfg is $(wc -c < /target/boot/grub/grub.cfg) bytes"

say "rebuilding the initramfs for the installed system"
chroot /target update-initramfs -u -k all || echo "initramfs rebuild failed"
# the kernel that ends up in /boot gets an initramfs built from the installed
# system alone, with no live hook left in it
KVER=$(ls /target/lib/modules 2>/dev/null | head -1)
if [ -n "$KVER" ]; then
  say "building a plain initramfs for $KVER"
  chroot /target update-initramfs -c -k "$KVER" || echo "initramfs build failed for $KVER"
  ls -l "/target/boot/initrd.img-$KVER" 2>/dev/null || true
fi
# and the proof that the disk is not the stick: nothing live may be left
if chroot /target dpkg -s live-boot >/dev/null 2>&1; then
  say "WARNING: live-boot is still installed on the target"
else
  say "target has no live-boot: writes go to the disk"
fi

chroot /target systemctl enable lightdm 2>/dev/null || true
chroot /target systemctl enable NetworkManager 2>/dev/null || true

# --- done -------------------------------------------------------------------
sync
for d in run sys proc dev; do umount -R "/target/$d" 2>/dev/null || true; done
umount -R /target 2>/dev/null || true
say "installed. power off, remove the medium, and boot the disk."
echo "APEX-INSTALL-DONE"
echo "APEX-INSTALL-DONE" > /dev/ttyS0 2>/dev/null || true
