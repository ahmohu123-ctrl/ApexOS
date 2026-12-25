#!/usr/bin/env python3
"""Adds the two ways back into a machine that will not start properly.

He has no second computer and no Windows behind this one, so the boot menu has
to offer a way in: a graphics-safe entry and an entry that comes up as a
terminal instead of a desktop. Both are copies of the live entry with extra
kernel arguments, written for the BIOS menu (isolinux) and the EFI menu (grub).
"""
import os
import re
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "binary"

SAFE_ARGS = " nomodeset xforcevesa"
TERM_ARGS = " systemd.unit=multi-user.target"

SAFE_NAME = "ApexOS - safe graphics"
TERM_NAME = "ApexOS - recovery terminal"


def isolinux_entries(text):
    """Split a syslinux cfg into (header, [block, ...]) at blank lines."""
    parts = re.split(r"\n\s*\n", text.strip("\n"))
    header, blocks = [], []
    for p in parts:
        if re.match(r"^\s*(label|menu label|include|default|prompt|timeout|ui|menu)\b", p.strip()):
            if p.strip().startswith("label ") and not header:
                blocks.append(p)
            elif blocks:
                blocks.append(p)
            else:
                header.append(p)
        else:
            header.append(p)
    return header, blocks


def rewrite_isolinux(text):
    out = text
    m = re.search(r"^label\s+(\S+)\n((?:\t.*\n?)*)", text, re.M)
    if not m:
        return text
    label, body = m.group(1), m.group(2)
    block = text[m.start():m.end()]
    new = []
    for name, extra in ((SAFE_NAME, SAFE_ARGS), (TERM_NAME, TERM_ARGS)):
        b = block.replace("label " + label, "label " + label + "-" + re.sub(r"\W+", "-", name.split(" - ")[-1]), 1)
        b = re.sub(r"^(\s*menu label\s+).*$", r"\1" + name, b, flags=re.M)
        if "menu label" not in b:
            b = b.replace("label ", "menu label " + name + "\nlabel ", 1)
        b = re.sub(r"^(\s*append\s+.*)$", lambda mm: mm.group(1) + extra, b, flags=re.M)
        new.append(b)
    return out + "\n" + "\n".join(new) + "\n"


def rewrite_grub(text):
    m = re.search(r"^menuentry\s+.*?^\}\n?", text, re.M | re.S)
    if not m:
        return text
    block = m.group(0)
    title = re.search(r'^menuentry\s+"([^"]*)"', block, re.M)
    base = title.group(1) if title else "ApexOS"
    new = []
    for name, extra in ((SAFE_NAME, SAFE_ARGS), (TERM_NAME, TERM_ARGS)):
        b = block.replace('"%s"' % base, '"%s"' % name, 1)
        b = re.sub(r"^(\s*linux\s+.*)$", lambda mm: mm.group(1) + extra, b, flags=re.M)
        new.append(b)
    return text + "\n" + "\n".join(new) + "\n"


def main():
    done = []
    for dirpath, _dirs, files in os.walk(ROOT):
        for name in files:
            path = os.path.join(dirpath, name)
            if not name.endswith(".cfg"):
                continue
            text = open(path, encoding="utf-8", errors="replace").read()
            if "ApexOS - recovery" in text:
                continue
            if re.search(r"^label\s+live", text, re.M):
                new = rewrite_isolinux(text)
            elif re.search(r"^menuentry\s+", text, re.M):
                new = rewrite_grub(text)
            else:
                continue
            if new != text:
                open(path, "w", encoding="utf-8").write(new)
                done.append(path)
    print("recovery entries added to: %s" % (", ".join(done) or "nothing"))
    for p in done:
        print("---- %s" % p)
        for line in open(p, encoding="utf-8", errors="replace").read().splitlines():
            if "ApexOS" in line:
                print("   " + line.strip())


if __name__ == "__main__":
    main()
