#!/bin/sh
# Install ApexOS from a terminal window: the same installer the command line
# uses, with the two questions a person has to answer. This is what the
# desktop's Install ApexOS icon opens when the windowed installer is not
# available, and it is the route that is proven to work.
set -u
echo "Install ApexOS"
echo "This erases the whole disk you choose. There is no undo."
echo
echo "The disks on this machine:"
lsblk -dpno NAME,SIZE,MODEL 2>/dev/null | sed 's/^/    /'
echo
echo "The USB stick you booted from is the one about the size of the image."
echo "If you pick it, the installer will refuse and you can try again."
echo
printf "Disk to install onto (for example /dev/sda): "
read -r DISK
[ -n "${DISK:-}" ] || { echo "No disk given. Nothing was changed."; exit 1; }

printf "Password for the new account (typed twice, not shown): "
stty -echo 2>/dev/null || true
read -r PASS1
stty echo 2>/dev/null || true
echo
printf "Again: "
stty -echo 2>/dev/null || true
read -r PASS2
stty echo 2>/dev/null || true
echo
if [ "$PASS1" != "$PASS2" ] || [ -z "$PASS1" ]; then
  echo "The two passwords do not match, or one of them is empty. Nothing was changed."
  exit 1
fi

echo
echo "Starting. The machine will say when it is done, about twenty minutes."
echo
sudo /usr/local/bin/apex-install-to-disk --disk "$DISK" --user ahmed --password "$PASS1"

# the terminal stays open at the end so the last lines can be read
echo
echo "Press Enter to close this window."
read -r _
