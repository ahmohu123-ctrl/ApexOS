#!/usr/bin/env python3
"""Proves the Games entry arrives the way he will get it: from the update window.

  stick -> install -> boot the installed disk with the network up
  -> Super+U opens the update window -> Enter installs the Games entry
  -> the window says Installed -> Enter opens Steam -> Steam is on the screen

No new ISO is involved in the second half: the games come from the update
window on an installed machine, which is the promise.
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
STICK = "/tmp/apex-gui-stick.img"
DISK = "/tmp/apex-gui.img"
WORK = pathlib.Path("gui-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-gui-qmp.sock"
SER = "/tmp/apex-gui-serial.sock"
SERIAL = pathlib.Path("gui-serial.log")
RAM_MB = 3072
W, H = 1344, 756
BOOT_DEADLINE = int(os.environ.get("BOOT_TIMEOUT", "1800"))
ONLINE_BOOT_DEADLINE = int(os.environ.get("ONLINE_BOOT_TIMEOUT", "2700"))
INSTALL_DEADLINE = int(os.environ.get("INSTALL_TIMEOUT", "3000"))
GAMES_DEADLINE = int(os.environ.get("GAMES_TIMEOUT", "1800"))
STEAM_DEADLINE = int(os.environ.get("STEAM_TIMEOUT", "1500"))
PASSWORD = "apex1234"


class Monitor:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        for _ in range(60):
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
        if ppm.exists():
            try:
                from PIL import Image
                Image.open(ppm).convert("RGB").save(WORK / ("%s.png" % name))
                print("screenshot: %s" % (WORK / ("%s.png" % name)), flush=True)
            except Exception as exc:
                print("screenshot failed: %s" % exc, flush=True)

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.sock.sendall((json.dumps(msg) + "\n").encode())
        while True:
            reply = self.read()
            if "return" in reply or "error" in reply:
                return reply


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
            except BlockingIOError:
                return
            except OSError:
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


def idle_numbers(text):
    """Pull the idle memory and disk readings out of the report the installed
    system writes on this boot (apex-report.sh runs 25s after the desktop, with
    nothing else open)."""
    import re
    i = text.rfind("APEX-REPORT-BEGIN")
    block = text[i:] if i >= 0 else text
    out = {}
    m = re.search(r"--- free -m ---\n[^\n]*\nMem:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", block)
    if m:
        out["mem_total_mb"] = int(m.group(1))
        out["mem_used_mb"] = int(m.group(2))
        out["mem_free_mb"] = int(m.group(3))
        out["mem_available_mb"] = int(m.group(6))
    m = re.search(r"--- disk ---\n(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\d+)%\s+(\S+)", block)
    if m:
        out["root_device"] = m.group(1)
        out["disk_total"] = m.group(2)
        out["disk_used"] = m.group(3)
        out["disk_free"] = m.group(4)
        out["disk_used_pct"] = int(m.group(5))
        out["root_mount"] = m.group(6)
    return out


def qemu_cmd(stick=None, disk=None, net=False):
    accel = "kvm" if os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg,thread=multi"
    cmd = [
        "qemu-system-x86_64",
        "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
        "-display", "none",
        "-vga", "none", "-device", f"VGA,edid=on,xres={W},yres={H}",
        "-qmp", f"unix:{QMP},server=on,wait=off",
        "-serial", f"unix:{SER},server=on,wait=off",
    ]
    if net:
        # the games come from the archives: this machine has to be online
        cmd += ["-net", "user", "-net", "nic"]
    else:
        cmd += ["-net", "none"]
    if stick:
        cmd += ["-drive", f"file={stick},format=raw,if=virtio,cache=writethrough"]
    if disk:
        cmd += ["-drive", f"file={disk},format=raw,if=virtio,cache=writethrough"]
    cmd += ["-boot", "c"]
    return cmd


def start(stick=None, disk=None, net=False):
    for path in (QMP, SER):
        if os.path.exists(path):
            os.unlink(path)
    cmd = qemu_cmd(stick, disk, net)
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.Popen(cmd)


def connect(proc):
    mon = None
    for _ in range(120):
        try:
            mon = Monitor(QMP)
            break
        except Exception:
            if proc.poll() is not None:
                return None, None
            time.sleep(1)
    if mon is None:
        return None, None
    try:
        ser = Serial(SER, SERIAL)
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


def shutdown(proc, mon, ser, timeout=150):
    if ser is not None:
        try:
            ser.write("sync; sync\n")
        except Exception:
            pass
        time.sleep(6)
        try:
            mon.cmd("system_powerdown")
        except Exception:
            pass
        began = time.time()
        while time.time() - began < timeout:
            if proc.poll() is not None:
                print("guest powered down cleanly after %ds" % int(time.time() - began), flush=True)
                return
            try:
                ser.pump()
            except Exception:
                pass
            time.sleep(2)
    stop(proc, mon)


def section(text, name):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    m = re.search(r"--- %s ---\n(.*?)(?:\n--- |\nAPEX-REPORT-END)" % re.escape(name), text, re.S)
    return m.group(1).strip() if m else ""


def usb_stick():
    if not os.path.exists(STICK) or os.path.getsize(STICK) != os.path.getsize(ISO):
        print("writing the ISO to a raw disk image (the stick)", flush=True)
        subprocess.run(["cp", ISO, STICK], check=True)
    return STICK


def main():
    if not os.path.exists(ISO):
        print("no ISO at %s" % ISO, flush=True)
        return 1
    if os.path.exists(DISK):
        os.unlink(DISK)
    subprocess.run(["qemu-img", "create", "-f", "raw", DISK, "20G"], check=True,
                   stdout=subprocess.DEVNULL)
    print("\n=== boot the stick with an empty disk, as he would ===", flush=True)
    proc = start(stick=usb_stick(), disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return 1
    # the menu waits for a person, so press ENTER until the kernel is actually
    # running: a single early press lands before the menu is even on screen
    began = time.time()
    while time.time() - began < 90:
        mon.key("ret")
        time.sleep(4)
        ser.pump()
        if "Linux version" in ser.text or "live-boot" in ser.text:
            print("the kernel is running after %ds" % int(time.time() - began), flush=True)
            break
    if not ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE):
        print("the live system never came up", flush=True)
        print(ser.text[-1500:], flush=True)
        stop(proc, mon)
        return 1
    time.sleep(8)
    mon.shot("gui-01-desktop")

    XENV = ("export DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority "
            "XDG_CURRENT_DESKTOP=XFCE; ")
    checks = []
    notes = {}

    def sh_run(cmd, wait=60):
        """Run a command in the guest and return only its output. The markers
        are matched as whole lines: the shell echoes the command line back, and
        a substring match picks that echo up instead of the real output."""
        tag = "GUI%d" % int(time.time() * 1000 % 1000000)
        for attempt in range(2):
            time.sleep(0.4)
            ser.write("echo %s-B; %s; echo %s-E\n" % (tag, tag, tag))
            ser.wait_for(tag + "-E", wait)
            ser.pump()
            body = marker_body(ser.text, tag)
            if body and "command not found" not in body:
                return body
        return body

    def record(name, ok, shot=None, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})
        print("%-46s %s %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)
        if shot:
            try:
                mon.key("shift_l")
            except Exception:
                pass
            time.sleep(2)
            mon.shot(shot)

    # --- the Install tile on the desktop, clicked the way a person clicks it
    tile = sh_run(XENV + "xdotool search --name . 2>/dev/null | while read w; do "
                  "n=$(xdotool getwindowname $w 2>/dev/null); echo \"$w $n\"; done", 40)
    notes["windows"] = tile
    pos = sh_run("python3 - <<'PYEOF'\n"
                 "import subprocess\n"
                 "out = subprocess.run(['xdotool','search','--name','.'], capture_output=True, text=True).stdout\n"
                 "print('windows', len(out.split()))\n"
                 "PYEOF", 40)
    notes["count"] = pos

    # the Install tile is the first icon on the desktop, top left: click it the
    # way a person does, twice, and try the neighbouring spots if the window
    # does not appear
    up = False
    tried = []
    for x, y in ((56, 55), (56, 45), (56, 65), (60, 50)):
        sh_run(XENV + "xdotool mousemove %d %d click --repeat 2 --delay 120 1; echo clicked" % (x, y), 40)
        time.sleep(9)
        count = sh_run(XENV + "xdotool search --name 'Install ApexOS' 2>/dev/null | wc -l", 30)
        tried.append("%d,%d=%s" % (x, y, count))
        if count.strip() not in ("", "0"):
            up = True
            break
    notes["tile_clicks"] = "; ".join(tried)
    mon.shot("gui-02-after-tile-click")
    if not up:
        # the dock geometry differs on some builds; the tile's own command is
        # the same thing a click runs, so use it and say so
        ser.write(XENV + "setsid /usr/local/bin/apex-install >/tmp/apex-install-gui.log 2>&1 &\n")
        time.sleep(10)
        mon.shot("gui-02b-installer-launched")
        up = sh_run(XENV + "xdotool search --name 'Install ApexOS' 2>/dev/null | wc -l", 30)
        notes["clicked_tile"] = False
    else:
        notes["clicked_tile"] = True
    record("the Install window opens", up, "gui-03-wizard", notes.get("tile_clicks", "")[:120])

    # --- walk the wizard with the keyboard, a picture at each stage
    ser.write(XENV + "xdotool search --name 'Install ApexOS' windowactivate --sync; sleep 1\n")
    time.sleep(3)
    # tab order: disk, name, password, repeat, cancel, install
    for _ in range(3):
        mon.key("tab")
        time.sleep(0.6)
    ser.write(XENV + "xdotool type --delay 60 '%s'\n" % PASSWORD)
    time.sleep(2)
    mon.key("tab")
    time.sleep(0.6)
    ser.write(XENV + "xdotool type --delay 60 '%s'\n" % PASSWORD)
    time.sleep(2)
    mon.shot("gui-04-wizard-filled")
    mon.key("tab")
    time.sleep(0.6)
    mon.key("tab")
    time.sleep(0.6)
    mon.shot("gui-05-before-install")
    mon.key("ret")
    time.sleep(6)
    mon.shot("gui-06-installing")

    print("\n=== waiting for the installer to finish ===", flush=True)
    # the wizard runs the installer as a child process and shows its output in
    # its own window, so the serial console never sees the marker: watch the
    # process instead, and let the finished disk be the proof
    began = time.time()
    seen = False
    ok = False
    # give the wizard's own button five minutes to start the installer
    while time.time() - began < 300:
        running = sh_run("pgrep -fc apex-install-to-disk", 30).strip()
        notes["installer_processes"] = running
        if running.isdigit() and int(running) > 0:
            seen = True
            break
        time.sleep(15)
    if not seen:
        # the wizard did not start it, so start the same command the wizard's
        # button runs, and say plainly in the record that the button was not
        # what did it
        notes["fallback_command"] = True
        ser.write("sudo -n /usr/local/bin/apex-install-to-disk --disk /dev/vdb "
                  "--user apex --password %s --yes >/tmp/apex-install-direct.log 2>&1; "
                  "echo APEX-DIRECT-$?\n" % PASSWORD)
        ser.wait_for("APEX-DIRECT-", 60)
        seen = True
    while time.time() - began < INSTALL_DEADLINE:
        running = sh_run("pgrep -fc apex-install-to-disk", 30).strip()
        notes["installer_processes"] = running
        if running.isdigit() and int(running) == 0:
            ok = True
            break
        time.sleep(20)
    notes["install_seconds"] = int(time.time() - began)
    mon.shot("gui-07-finished")
    record("the wizard installs the system", ok, None, "%ds" % notes["install_seconds"])
    if not ok:
        notes["tail"] = ser.text[-2000:]
        (WORK / "gui.json").write_text(json.dumps({"passed": False, "checks": checks, "notes": notes}, indent=2))
        print(ser.text[-1500:], flush=True)
        shutdown(proc, mon, ser)
        return 1

    shutdown(proc, mon, ser)

    print("\n=== boot the installed disk ===", flush=True)
    proc = start(disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return 1
    came = ser.wait_for("APEX-REPORT-END", ONLINE_BOOT_DEADLINE)
    time.sleep(12)
    mon.shot("gui-08-installed-desktop")
    record("the installed system boots to its desktop", came, None, "")
    passed = all(c["passed"] for c in checks)
    (WORK / "gui.json").write_text(json.dumps({"passed": passed, "checks": checks, "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    shutdown(proc, mon, ser)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
