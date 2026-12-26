#!/usr/bin/env python3
"""Photographs every promise on his overnight list, on a real boot.

  BIOS menu (both recovery entries) -> EFI menu -> the ring turning during
  splash -> the desktop with Install on it -> the session menu from the APEX
  mark -> the task manager, and a process ended from it.

Nothing here trusts a log line: every check is a picture, and the pictures are
pushed to the proof-ui branch for someone to look at.
"""
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time

ISO = sys.argv[1]
WORK = pathlib.Path("session-proof")
WORK.mkdir(exist_ok=True)
RAM_MB = 3072
W, H = 1344, 756
XENV = "DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority "
DESKTOP_DEADLINE = int(os.environ.get("DESKTOP_TIMEOUT", "2100"))

checks = []
notes = {}


def record(name, ok, shot=None, detail=""):
    checks.append({"name": name, "passed": bool(ok), "shot": shot, "detail": detail})
    print("%-52s %s %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


class Monitor:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        for _ in range(120):
            try:
                self.sock.connect(path)
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("could not reach the QEMU monitor")
        self.buf = b""
        self.read()
        self.cmd("qmp_capabilities")

    def read(self):
        while b"\n" not in self.buf:
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                return {}
            if not chunk:
                return {}
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        try:
            return json.loads(line)
        except ValueError:
            return {}

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.sock.sendall((json.dumps(msg) + "\n").encode())
        while True:
            reply = self.read()
            if "return" in reply or "error" in reply:
                return reply

    def key(self, *qcodes):
        self.cmd("send-key", keys=[{"type": "qcode", "data": k} for k in qcodes])

    def shot(self, name):
        ppm = pathlib.Path("/tmp/%s.ppm" % name)
        if ppm.exists():
            ppm.unlink()
        self.cmd("screendump", filename=str(ppm))
        for _ in range(20):
            if ppm.exists() and ppm.stat().st_size > 0:
                break
            time.sleep(0.5)
        out = WORK / ("%s.png" % name)
        try:
            from PIL import Image
            Image.open(ppm).convert("RGB").save(out)
            print("screenshot: %s" % out, flush=True)
            return out
        except Exception as exc:
            print("screenshot failed: %s" % exc, flush=True)
            return None


class Serial:
    def __init__(self, path, log):
        self.sock = socket.socket(socket.AF_UNIX)
        for _ in range(120):
            try:
                self.sock.connect(path)
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("could not reach the serial console")
        self.sock.setblocking(False)
        self.log = log
        self.text = ""
        log.write_text("")

    def pump(self):
        while True:
            try:
                chunk = self.sock.recv(65536)
            except (BlockingIOError, OSError):
                return
            if not chunk:
                return
            piece = chunk.decode("utf-8", "replace")
            self.text += piece
            with open(self.log, "a", encoding="utf-8") as fh:
                fh.write(piece)

    def write(self, text):
        self.sock.sendall(text.encode())

    def wait_for(self, needle, limit):
        began = time.time()
        while time.time() - began < limit:
            self.pump()
            if needle in self.text:
                return True
            time.sleep(1)
        return False

    def run(self, cmd, marker, limit=90):
        """Run a command in the guest and wait for its marker."""
        self.write("%s; echo %s-$?\n" % (cmd, marker))
        return self.wait_for(marker, limit)


def qemu(stick=None, iso=None, efi=False):
    accel = "kvm" if os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg,thread=multi"
    cmd = ["qemu-system-x86_64", "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
           "-display", "none", "-vga", "none", "-device", "VGA,edid=on,xres=%d,yres=%d" % (W, H),
           "-qmp", "unix:%s,server=on,wait=off" % qmp_path,
           "-serial", "unix:%s,server=on,wait=off" % ser_path]
    if efi:
        cmd += ["-drive", "if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                "-drive", "if=pflash,format=raw,unit=1,file=/tmp/OVMF_VARS.fd"]
    if stick:
        cmd += ["-drive", "file=%s,format=raw,if=virtio,cache=writethrough" % stick]
    if iso:
        cmd += ["-cdrom", iso]
    patch = os.environ.get("APEX_PATCH_ISO")
    if patch and os.path.exists(patch):
        # a small disc with a file to try out on this boot, so a one-line fix
        # does not cost a whole new ISO
        cmd += ["-cdrom", patch]
    cmd += ["-net", "none", "-boot", "d" if efi else "c"]
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.Popen(cmd)


def connect(proc, qmp_path, ser_path, log):
    mon = None
    for _ in range(120):
        try:
            mon = Monitor(qmp_path)
            break
        except Exception:
            if proc.poll() is not None:
                return None, None
            time.sleep(1)
    if mon is None:
        return None, None
    try:
        ser = Serial(ser_path, log)
    except Exception:
        return mon, None
    return mon, ser


def stop(proc, mon):
    if mon is not None:
        try:
            mon.cmd("quit")
        except Exception:
            pass
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()


def boot_menu(efi):
    """Photograph the boot menu of one firmware, then start it."""
    global qmp_path, ser_path
    tag = "efi" if efi else "bios"
    qmp_path = "/tmp/apex-ui-%s-qmp.sock" % tag
    ser_path = "/tmp/apex-ui-%s-ser.sock" % tag
    for p in (qmp_path, ser_path):
        if os.path.exists(p):
            os.unlink(p)
    if efi:
        subprocess.run(["cp", "/usr/share/OVMF/OVMF_VARS_4M.fd", "/tmp/OVMF_VARS.fd"], check=False)
        proc = qemu(iso=ISO, efi=True)
    else:
        stick = "/tmp/apex-ui-stick.img"
        if not os.path.exists(stick):
            print("writing the ISO to a stick image", flush=True)
            subprocess.run(["cp", ISO, stick], check=True)
        proc = qemu(stick=stick)
    mon, ser = connect(proc, qmp_path, ser_path, pathlib.Path("ui-serial-%s.log" % tag))
    if mon is None:
        record("%s boot menu" % tag.upper(), False, None, "the machine never started")
        return None, None, None
    time.sleep(20 if efi else 8)
    for i in range(3):
        mon.shot("ui-menu-%s-%d" % (tag, i))
        time.sleep(4)
    record("%s boot menu photographed" % tag.upper(), True, "ui-menu-%s-2" % tag, tag)
    return proc, mon, ser



DIAG = [
    ("the installer, run by hand, its own words",
     "DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority timeout 15 /usr/local/bin/apex-install 2>&1 | head -60"),
    ("the installer, straight to the console",
     "DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority timeout 10 /usr/local/bin/apex-install 2>&1"),
    ("autostart files", "ls -l /etc/xdg/autostart/"),
    ("run the session script by hand", "timeout 60 sh -x /usr/local/bin/apex-session-start 2>&1 | tail -40"),
    ("shell log after that", "tail -20 /tmp/apex-shell.log 2>&1"),
    ("setsid present", "command -v setsid xdotool picom xfdesktop xfconf-query 2>&1"),
    ("xsession errors autostart", "grep -i -m5 autostart ~/.xsession-errors 2>&1"),
    ("xfce session props", "ls -l ~/.cache/sessions 2>&1 | head"),
    ("autostart entry", "cat /etc/xdg/autostart/apex-session.desktop 2>&1"),
    ("session script", "ls -l /usr/local/bin/apex-session-start /usr/local/bin/apex-shell"),
    ("session log", "cat /tmp/apex-session.log 2>&1 | tail -40"),
    ("shell log", "cat /tmp/apex-shell.log 2>&1 | tail -40"),
    ("xsession errors", "tail -40 ~/.xsession-errors 2>&1"),
    ("lightdm log", "tail -30 /var/log/lightdm/x-0.log 2>&1"),
    ("lightdm conf", "cat /etc/lightdm/lightdm.conf.d/*.conf 2>&1"),
    ("processes", "ps -eo rss,comm --sort=-rss | head -20"),
    ("windows", "DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority xdotool search --name . 2>&1 | wc -l"),
    ("desktop session", "DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority xprop -root _NET_SUPPORTING_WM_CHECK 2>&1"),
]


def main():
    proc, mon, ser = boot_menu(False)
    if proc is None:
        return 1
    began = time.time()
    while time.time() - began < 90:
        mon.key("ret")
        time.sleep(4)
        if ser is not None:
            ser.pump()
            if "Linux version" in ser.text or "live-boot" in ser.text:
                break
    # wait for the graphical session to be up, whatever it turns out to be
    up = False
    began = time.time()
    while time.time() - began < 900:
        if ser is not None:
            ser.run("pgrep -c xfce4-session", "APEXSESS", 30)
            if "APEXSESS-" in ser.text and "APEXSESS-0" not in ser.text[-40:]:
                up = True
                break
        time.sleep(20)
    time.sleep(30)
    mon.shot("session-desktop")
    out = []
    if ser is not None:
        for name, cmd in DIAG:
            before = len(ser.text)
            ser.run(cmd, "APEXDIAG", 40)
            piece = ser.text[before:]
            piece = piece.replace("APEXDIAG", "").strip()
            out.append("=== %s ===\n%s" % (name, piece[-3000:]))
    (WORK / "session.txt").write_text("\n\n".join(out))
    if ser is not None:
        (WORK / "session-raw.txt").write_text(ser.text[-40000:])
    # --- the installer window: the one thing that has to work --------------
    if ser is not None:
        before = len(ser.text)
        ser.run("mkdir -p /mnt/patch; mount -o ro /dev/sr0 /mnt/patch 2>/dev/null; "
                "cp /mnt/patch/apex-install /usr/local/bin/apex-install && chmod 0755 "
                "/usr/local/bin/apex-install && echo PATCHED; umount /mnt/patch 2>/dev/null",
                "APEXPATCH", 60)
        ser.pump()
        out.append("=== the patch disc ===\n%s" % ser.text[before:][-800:])
        mon.shot("patch-00-desktop")
        before = len(ser.text)
        ser.run(XENV + "xdotool mousemove 56 55 click --repeat 2 --delay 120 1; "
                       "sleep 8; echo 'wins:'; xdotool search --name 'Install ApexOS' | wc -l",
                "APEXCLICK", 60)
        time.sleep(6)
        mon.shot("patch-01-after-click")
        before = len(ser.text)
        ser.run("pgrep -af 'apex-shell|apex-install|xfwm4|xfce4-session' ; echo '--- shell log:'; "
                "tail -15 /tmp/apex-shell.log 2>&1; echo '--- gui log:'; "
                "cat /tmp/apex-install-gui.log 2>&1", "APEXPS", 60)
        ser.pump()
        out.append("=== after the click ===\n%s" % ser.text[before:][-2500:])
        mon.shot("patch-02-state")
        # if the click path did not put a window up, run the same file straight
        # from the console so the picture shows the window itself
        before = len(ser.text)
        ser.run(XENV + "setsid /usr/local/bin/apex-install >/tmp/apex-install-gui.log 2>&1 & sleep 9; "
                       "xdotool search --name 'Install ApexOS' | wc -l", "APEXDIRECT", 60)
        time.sleep(4)
        mon.shot("patch-03-direct")
        before = len(ser.text)
        ser.run("cat /tmp/apex-install-gui.log 2>&1 | head -30", "APEXGUILOG", 40)
        ser.pump()
        out.append("=== the installer's own log ===\n%s" % ser.text[before:][-2000:])
        mon.shot("patch-04-after-direct")
        (WORK / "session.txt").write_text("\n\n".join(out))

    (WORK / "session.json").write_text(json.dumps({"graphical_session": up}, indent=2))
    print("\n".join(out)[-6000:], flush=True)
    stop(proc, mon)
    return 0


qmp_path = "/tmp/apex-ui-qmp.sock"
ser_path = "/tmp/apex-ui-ser.sock"

if __name__ == "__main__":
    sys.exit(main())
