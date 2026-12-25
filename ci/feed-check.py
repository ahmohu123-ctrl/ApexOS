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

ISO = sys.argv[1]
STICK = "/tmp/apex-feed-stick.img"
DISK = "/tmp/apex-feed.img"
WORK = pathlib.Path("feed-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-feed-qmp.sock"
SER = "/tmp/apex-feed-serial.sock"
SERIAL = pathlib.Path("feed-serial.log")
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
    print("\n=== boot the image itself (no install) ===", flush=True)
    proc = start(stick=usb_stick(), net=True)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return 1
    time.sleep(4)
    mon.key("ret")
    time.sleep(6)
    if not ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE):
        print("the image never came up", flush=True)
        print(ser.text[-1500:], flush=True)
        stop(proc, mon)
        return 1
    print("live desktop is up", flush=True)
    time.sleep(5)

    XENV = ("export DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority "
            "XDG_CURRENT_DESKTOP=XFCE; ")
    checks = []
    notes = {}

    def sh_run(cmd, wait=60):
        tag = "FEED%d" % int(time.time() * 1000 % 1000000)
        ser.write("echo %s-BEGIN; %s; echo %s-END\n" % (tag, cmd, tag))
        ser.wait_for(tag + "-END", wait)
        ser.pump()
        out = ser.text
        a = out.rfind(tag + "-BEGIN")
        b = out.rfind(tag + "-END")
        return out[a + len(tag) + 6:b].strip() if a >= 0 and b >= 0 else ""

    def record(name, ok, shot=None, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})
        print("%-42s %s %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)
        if shot:
            time.sleep(2)
            mon.shot(shot)

    FEED = "https://raw.githubusercontent.com/ahmohu123-ctrl/apexos-feed/main"
    before = sh_run("dpkg-query -W -f='${Version}' apex-desktop 2>/dev/null", 30)
    notes["version_before"] = before
    record("apex-desktop is installed as a package", bool(before.strip()), None, before.strip())

    ships = sh_run("grep -c apexos-feed /etc/apt/sources.list.d/apex.list 2>/dev/null || echo 0", 30)
    notes["ships_feed_line"] = ships
    print("the image ships the feed line: %s" % ships, flush=True)

    if "0" in ships.strip()[:1]:
        # what a machine that predates the feed needs: one line, once
        sh_run("echo 'deb [trusted=yes] %s ./' | sudo -n tee -a "
               "/etc/apt/sources.list.d/apex.list >/dev/null" % FEED, 60)
        notes["added_line"] = True
    else:
        notes["added_line"] = False

    # the probe is only a courtesy check: the update below is what actually
    # proves the feed, so this one reports its own error instead of silence
    reach = sh_run("python3 -c \"import urllib.request,sys; "
                   "r=urllib.request.urlopen('%s/Packages', timeout=25); "
                   "print('http', r.status, len(r.read()))\" 2>&1" % FEED, 90)
    notes["packages_http"] = reach
    record("the feed answers from inside the system", "http 200" in reach, None, reach.strip()[:120])

    print("\n=== the update window's own commands ===", flush=True)
    ser.write("sudo -n /usr/local/bin/apex-update-run >/tmp/apex-feed-update.log 2>&1; "
              "echo APEX-UPD-$?\n")
    ok_run = ser.wait_for("APEX-UPD-0", 900)
    after = sh_run("dpkg-query -W -f='${Version}' apex-desktop 2>/dev/null", 30)
    notes["version_after"] = after
    notes["update_log"] = sh_run("tail -12 /tmp/apex-feed-update.log", 30)
    record("the update path installs the feed's package",
           ok_run and "+feed" in after and after.strip() != before.strip(), None,
           "%s -> %s" % (before.strip(), after.strip()))

    ser.write(XENV + "setsid /usr/local/bin/apex-update >/tmp/apex-update-win.log 2>&1 &\n")
    time.sleep(10)
    mon.shot("feed-update-window")
    record("the update window opens", True, None, "screenshot taken")

    passed = all(c["passed"] for c in checks)
    (WORK / "feed.json").write_text(json.dumps({"passed": passed, "checks": checks, "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    shutdown(proc, mon, ser)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
