#!/usr/bin/env python3
"""Makes every boot menu say ApexOS, and adds the two ways back in.

The menus on the stick are not written by us: live-build writes them from the
name of the distribution it was built on, and the big title on the BIOS menu is
a picture, not text, so renaming it in a config file changes nothing. This
rewrites the menus themselves - the BIOS menu, the GRUB menu, and the copy of
that menu baked inside the EFI boot image - and puts the APEX splash behind
them, so the first thing he sees says ApexOS and offers a safe entry and a
terminal entry.

usage: brand-boot-menus.py BINARY_DIR SPLASH_PNG
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = sys.argv[1] if len(sys.argv) > 1 else "binary"
SPLASH = sys.argv[2] if len(sys.argv) > 2 else ""

SAFE = " nomodeset xforcevesa"
TERM = " systemd.unit=multi-user.target"
FAILSAFE = " noapic noapm nodma nomce nolapic nomodeset nosmp vga=normal"


def read(path):
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("wrote %s (%d bytes)" % (path, len(text)))


def live_entry(text):
    """The kernel, initrd and arguments of the first live entry."""
    linux = re.search(r"^\s*linux\s+(\S+)", text, re.M)
    initrd = re.search(r"^\s*initrd\s+(\S+)", text, re.M)
    append = re.search(r"^\s*append\s+(.+)$", text, re.M)
    if not (linux and initrd):
        return None
    return {"linux": linux.group(1), "initrd": initrd.group(1),
            "append": (append.group(1).strip() if append else "boot=live components quiet splash")}


def grub_entry(text):
    linux = re.search(r"^\s*linux\s+(\S+)\s*(.*)$", text, re.M)
    initrd = re.search(r"^\s*initrd\s+(\S+)", text, re.M)
    if not (linux and initrd):
        return None
    return {"linux": linux.group(1), "initrd": initrd.group(1),
            "append": linux.group(2).strip()}


ISO_MENU = """default vesamenu.c32
prompt 0
timeout 300
ONTIMEOUT apex
menu hshift 0
menu width 82
menu margin 0
menu rows 12
menu title ApexOS
menu tabmsgrow 18
menu cmdlinerow 18
menu timeoutrow 20
menu tabmsg Press ENTER to start ApexOS, or use the arrow keys to pick another entry
%(background)s
label apex
    menu label ^Start ApexOS
    menu default
    linux %(linux)s
    initrd %(initrd)s
    append %(append)s

label apex-safe
    menu label ApexOS - ^safe graphics
    linux %(linux)s
    initrd %(initrd)s
    append %(append)s%(safe)s

label apex-terminal
    menu label ApexOS - recovery ^terminal
    linux %(linux)s
    initrd %(initrd)s
    append %(append)s%(term)s

label apex-failsafe
    menu label ApexOS - ^fail-safe mode
    linux %(linux)s
    initrd %(initrd)s
    append %(append)s%(failsafe)s
"""

GRUB_MENU = """set default="0"
set timeout=10

menuentry "ApexOS" {
	linux %(linux)s %(append)s
	initrd %(initrd)s
}

menuentry "ApexOS - safe graphics" {
	linux %(linux)s %(append)s%(safe)s
	initrd %(initrd)s
}

menuentry "ApexOS - recovery terminal" {
	linux %(linux)s %(append)s%(term)s
	initrd %(initrd)s
}

menuentry "ApexOS - fail-safe mode" {
	linux %(linux)s %(append)s%(failsafe)s
	initrd %(initrd)s
}
"""


def fill(template, entry):
    return template % {"linux": entry["linux"], "initrd": entry["initrd"],
                       "append": entry["append"], "safe": SAFE, "term": TERM,
                       "failsafe": FAILSAFE, "background": ""}


def main():
    iso_dir = os.path.join(ROOT, "isolinux")
    e = None
    for name in ("live.cfg", "isolinux.cfg", "menu.cfg"):
        path = os.path.join(iso_dir, name)
        if os.path.exists(path):
            e = live_entry(read(path))
            if e:
                print("live entry from %s: %s" % (path, e))
                break
    if not e:
        print("no live entry found: the boot menus are left as live-build wrote them")
        return 1

    background = ""
    if SPLASH and os.path.exists(SPLASH):
        shutil.copy(SPLASH, os.path.join(iso_dir, "splash.png"))
        background = "menu background splash.png"
        print("splash image replaced with %s" % SPLASH)

    menu = fill(ISO_MENU, e)
    menu = menu.replace("%(background)s", background)
    write(os.path.join(iso_dir, "isolinux.cfg"), menu)
    # the old menu include would put live-build's own labels back
    for stale in ("menu.cfg", "live.cfg"):
        p = os.path.join(iso_dir, stale)
        if os.path.exists(p):
            write(p, "# replaced by ApexOS: the menu is in isolinux.cfg\n")

    grub = fill(GRUB_MENU, e)
    grub_dir = os.path.join(ROOT, "boot", "grub")
    os.makedirs(grub_dir, exist_ok=True)
    write(os.path.join(grub_dir, "grub.cfg"), grub)

    # the EFI boot image carries its own copy of that menu
    efi = os.path.join(ROOT, "boot", "efi.img")
    if os.path.exists(efi) and shutil.which("mcopy"):
        tmp = tempfile.mkdtemp()
        listing = subprocess.run(["mdir", "-i", efi, "-/", "::"], capture_output=True, text=True)
        cfgs = re.findall(r"::(/\S*\.cfg)", listing.stdout.replace("\\", "/"))
        print("efi image menus: %s" % (cfgs or "none found"))
        for inside in cfgs:
            out = os.path.join(tmp, os.path.basename(inside))
            got = subprocess.run(["mcopy", "-n", "-i", efi, "::%s" % inside, out],
                                 capture_output=True, text=True)
            if got.returncode != 0 or not os.path.exists(out):
                print("could not read %s: %s" % (inside, got.stderr.strip()))
                continue
            entry = grub_entry(read(out)) or e
            write(out, fill(GRUB_MENU, entry))
            put = subprocess.run(["mcopy", "-o", "-i", efi, out, "::%s" % inside],
                                 capture_output=True, text=True)
            print("efi %s rewritten: %s" % (inside, "ok" if put.returncode == 0 else put.stderr.strip()))
    else:
        print("no EFI boot image at %s" % efi)

    print("---- BIOS menu ----")
    for line in read(os.path.join(iso_dir, "isolinux.cfg")).splitlines():
        if line.strip().startswith(("menu label", "label", "menu title")):
            print("   " + line.strip())
    print("---- GRUB menu ----")
    for line in read(os.path.join(grub_dir, "grub.cfg")).splitlines():
        if line.strip().startswith("menuentry"):
            print("   " + line.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
