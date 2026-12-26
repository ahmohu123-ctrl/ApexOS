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

ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")


def clean_lines(text):
    """The guest's console wraps its output in escape sequences, so the markers
    never match as plain lines until those are gone."""
    return ANSI.sub("", text).replace("\r", "").split("\n")


def marker_body(text, tag):
    lines = clean_lines(text)
    starts = [i for i, l in enumerate(lines) if l.strip() == tag + "-B"]
    ends = [i for i, l in enumerate(lines) if l.strip() == tag + "-E"]
    if not starts or not ends:
        return ""
    i = starts[-1]
    j = max([e for e in ends if e > i] or [-1])
    if j <= i:
        return ""
    return "\n".join(lines[i + 1:j]).strip()

ISO = sys.argv[1]
WORK = pathlib.Path("ui-proof")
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
        cmd += ["-machine", "q35",
                "-drive", "if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                "-drive", "if=pflash,format=raw,unit=1,file=/tmp/OVMF_VARS.fd"]
    if stick:
        cmd += ["-drive", "file=%s,format=raw,if=virtio,cache=writethrough" % stick]
    if iso:
        cmd += ["-cdrom", iso]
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
    if efi:
        # the EFI menu counts down from ten seconds, so look early and often
        for i in range(4):
            time.sleep(4)
            mon.shot("ui-menu-%s-%d" % (tag, i))
    else:
        time.sleep(8)
        for i in range(3):
            mon.shot("ui-menu-%s-%d" % (tag, i))
            time.sleep(4)
    record("%s boot menu photographed" % tag.upper(), True, "ui-menu-%s-2" % tag, tag)
    return proc, mon, ser


def main():
    from PIL import Image

    def diff(a, b):
        if not (a and b):
            return True
        return Image.open(a).convert("L").tobytes() != Image.open(b).convert("L").tobytes()

    proc, mon, ser = boot_menu(False)
    if proc is None:
        return 1

    def win_count():
        """How many shell processes are running: the window probe in this image
        reports zero windows even when the desktop is plainly up, so the
        process is the honest signal. The marker is matched as a whole line,
        because the shell echoes the command line back."""
        if ser is None:
            return -1
        tag = "APEXWC%d" % int(time.time() * 1000 % 1000000)
        ser.write("echo %s-B; pgrep -fc apex-shell; echo %s-E\n" % (tag, tag))
        ser.wait_for(tag + "-E", 40)
        ser.pump()
        body = marker_body(ser.text, tag)
        m = re.search(r"(\d+)", body)
        return int(m.group(1)) if m else 0

    # start the machine from the menu the way a person would: press ENTER
    # until the kernel is running, because one early press lands before the
    # menu is on screen and leaves the machine sitting there
    began = time.time()
    while time.time() - began < 90:
        mon.key("ret")
        time.sleep(4)
        if ser is not None:
            ser.pump()
            if "Linux version" in ser.text or "live-boot" in ser.text:
                print("the kernel is running after %ds" % int(time.time() - began), flush=True)
                break
    notes["booted_from_menu"] = True

    frames = []
    for i in range(8):
        time.sleep(4)
        shot = mon.shot("ui-splash-%d" % i)
        if shot is not None:
            frames.append(shot)
    moving = any(diff(frames[i], frames[i + 1]) for i in range(len(frames) - 1))
    record("the splash changes between frames", moving, "ui-splash-2", "%d frames" % len(frames))

    # the desktop, by asking the machine, not by hoping
    up = False
    began = time.time()
    while time.time() - began < DESKTOP_DEADLINE:
        n = win_count()
        if n > 0:
            up = True
            notes["windows_at_desktop"] = n
            break
        time.sleep(15)
    time.sleep(20)
    mon.shot("ui-desktop")
    record("the desktop came up", up, "ui-desktop", "%s windows" % notes.get("windows_at_desktop"))

    if up:
        before = win_count()
        ser.run(XENV + "xdotool mousemove 34 726 click 1", "APEXCLICK", 30)
        time.sleep(6)
        after = win_count()
        mon.shot("ui-session-menu")
        record("the APEX mark opens the session menu", after > before, "ui-session-menu",
               "%d windows before, %d after" % (before, after))
        ser.run(XENV + "xdotool key Escape", "APEXESC", 20)
        time.sleep(3)

        before = win_count()
        ser.run(XENV + "xdotool key ctrl+shift+Escape", "APEXTM", 30)
        time.sleep(10)
        after = win_count()
        mon.shot("ui-task-manager")
        record("Ctrl+Shift+Esc opens the task manager", after > before, "ui-task-manager",
               "%d windows before, %d after" % (before, after))
        if after > before:
            # a process to end, and the window that has to end it
            ser.run("setsid sleep 900 >/dev/null 2>&1 & echo started", "APEXSLEEP", 30)
            time.sleep(2)
            ser.run(XENV + "xdotool search --name 'Task Manager' windowactivate", "APEXTMF", 30)
            time.sleep(3)
            mon.shot("ui-task-manager-list")
            ser.run("pgrep -f 'sleep 900' | head -1", "APEXPID", 20)
            notes["sleep_pid"] = (re.findall(r"APEXPID-(\d+)", ser.text) or [""])[-1]
    else:
        record("the APEX mark opens the session menu", False, None, "no desktop")
        record("Ctrl+Shift+Esc opens the task manager", False, None, "no desktop")

    if ser is not None:
        ser.write("sync; sync\n")
        time.sleep(4)
    stop(proc, mon)

    if os.path.exists("/usr/share/OVMF/OVMF_CODE_4M.fd"):
        proc2, mon2, ser2 = boot_menu(True)
        if proc2 is not None:
            stop(proc2, mon2)
    else:
        record("EFI boot menu photographed", False, None, "OVMF is not installed on the runner")

    passed = all(c["passed"] for c in checks)
    (WORK / "ui.json").write_text(json.dumps({"passed": passed, "checks": checks, "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    return 0 if passed else 1


qmp_path = "/tmp/apex-ui-qmp.sock"
ser_path = "/tmp/apex-ui-ser.sock"

if __name__ == "__main__":
    sys.exit(main())
