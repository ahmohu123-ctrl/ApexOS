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
STICK = "/tmp/apex-games-stick.img"
DISK = "/tmp/apex-games.img"
WORK = pathlib.Path("games-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-games-qmp.sock"
SER = "/tmp/apex-games-serial.sock"
SERIAL = pathlib.Path("games-serial.log")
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


def phase_install():
    print("\n=== stick -> install onto a fresh disk ===", flush=True)
    if os.path.exists(DISK):
        os.unlink(DISK)
    subprocess.run(["qemu-img", "create", "-f", "raw", DISK, "20G"], check=True,
                   stdout=subprocess.DEVNULL)
    proc = start(stick=usb_stick(), disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return False
    time.sleep(4)
    mon.key("ret")
    time.sleep(8)
    mon.key("ret")
    if not ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE):
        print("the stick never reached a running system", flush=True)
        stop(proc, mon)
        return False
    print("live system is up", flush=True)
    ser.write("\n")
    ser.wait_for("$", 30)
    ser.write("sudo -n /usr/local/bin/apex-install-to-disk --disk /dev/vdb "
              "--user ahmed --password %s --yes\n" % PASSWORD)
    began = time.time()
    ok = False
    while time.time() - began < INSTALL_DEADLINE:
        ser.pump()
        if "APEX-INSTALL-DONE" in ser.text:
            ok = True
            break
        if "APEX-INSTALL-FAILED" in ser.text:
            break
        if int(time.time() - began) % 60 < 2:
            print("installing... %ds" % int(time.time() - began), flush=True)
        time.sleep(2)
    print("installer finished: %s after %ds" % (ok, int(time.time() - began)), flush=True)
    shutdown(proc, mon, ser)
    return ok


def main():
    (WORK / "games.json").write_text("{}")
    if not phase_install():
        (WORK / "games.json").write_text(json.dumps(
            {"passed": False, "failed_at": "install"}, indent=2))
        print("\nFAILED: the install did not finish", flush=True)
        return 1

    print("\n=== boot the installed disk, online ===", flush=True)
    proc = start(disk=DISK, net=True)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return 1
    if not ser.wait_for("APEX-REPORT-END", ONLINE_BOOT_DEADLINE):
        print("the installed system did not come up", flush=True)
        tail = ser.text[-2000:]
        print(tail, flush=True)
        (WORK / "games.json").write_text(json.dumps(
            {"passed": False, "failed_at": "online boot", "serial_tail": tail}, indent=2))
        stop(proc, mon)
        return 1
    time.sleep(12)
    mon.shot("games-desktop")

    idle = idle_numbers(ser.text)
    print("\n=== idle numbers from inside the installed system ===", flush=True)
    print(json.dumps(idle, indent=2), flush=True)

    # a fresh install opens on the welcome, and the welcome swallows keys:
    # walk it first, the way a person would, or everything after lands in it
    print("\n=== walk the first-run welcome ===", flush=True)
    for _ in range(7):
        mon.key("ret")
        time.sleep(3)
    time.sleep(8)
    mon.shot("games-after-welcome")

    print("\n=== open the update window (Super+U) ===", flush=True)
    mon.key("meta_l", "u")
    time.sleep(12)
    mon.shot("games-update-window")

    print("\n=== Enter: install the Games entry ===", flush=True)
    began = time.time()
    done = False
    attempts = 0
    while time.time() - began < GAMES_DEADLINE:
        ser.pump()
        if "APEX-GAMES-DONE" in ser.text:
            done = True
            break
        if "APEX-GAMES-FAILED" in ser.text:
            break
        if "APEX-GAMES:" not in ser.text and attempts < 4:
            # the button did not take the key: press again rather than wait out
            # the whole deadline on a window that never started
            mon.key("ret")
            attempts += 1
            print("Enter again (%d) - no installer output yet" % attempts, flush=True)
            time.sleep(20)
            continue
        if int(time.time() - began) % 60 < 2:
            print("games install... %ds" % int(time.time() - began), flush=True)
        time.sleep(3)
    print("games installer finished: %s after %ds" % (done, int(time.time() - began)), flush=True)
    time.sleep(6)
    mon.shot("games-installed")

    if not done:
        tail = ser.text[-2500:]
        print(tail, flush=True)
        (WORK / "games.json").write_text(json.dumps(
            {"passed": False, "failed_at": "games install", "serial_tail": tail}, indent=2))
        shutdown(proc, mon, ser)
        return 1

    print("\n=== Enter: open Steam ===", flush=True)
    mon.key("ret")
    began = time.time()
    shots = []
    n = 0
    steam_win = ""
    steam_probe = ""
    while time.time() - began < STEAM_DEADLINE:
        time.sleep(40)
        n += 1
        # a key every 40 seconds: the X screen blanks on idle, and a blanked
        # screen photographs as black whether Steam is running or not
        try:
            mon.key("shift")
        except Exception:
            pass
        # ask the machine, not the screenshot: a Steam window on the display is
        # the only thing that counts as "Steam opened"
        ser.write("echo \"APEX-PROBE-%d win=$(( $(DISPLAY=:0 xdotool search --class steam "
                  "2>/dev/null | wc -l) + $(DISPLAY=:0 xdotool search --name Steam "
                  "2>/dev/null | wc -l) )) proc=$(pgrep -c -f steam 2>/dev/null || echo 0)\"\n" % n)
        time.sleep(4)
        ser.pump()
        for line in ser.text.splitlines():
            if line.startswith("APEX-PROBE-%d " % n):
                steam_probe = line.strip()
        if steam_probe and "win=" in steam_probe:
            try:
                windows = int(steam_probe.split("win=")[1].split()[0])
            except (IndexError, ValueError):
                windows = 0
            if windows > 0:
                steam_win = steam_probe
                print("Steam window is up: %s" % steam_probe, flush=True)
                time.sleep(6)
                mon.shot("games-steam-window")
                shots.append("games-steam-window")
                break
        if n % 3 == 0:
            try:
                mon.key("ret")
            except Exception:
                pass
        name = "games-steam-%02d" % n
        mon.shot(name)
        shots.append(name)
        print("waiting for a Steam window... %ds %s" % (int(time.time() - began), steam_probe), flush=True)
    result_shots = shots

    if not steam_win:
        # no window means Steam did not open, whatever the launcher said
        ser.write("echo APEX-STEAM-LOG; tail -15 /home/apex/.steam/steam/logs/bootstrap_log.txt 2>/dev/null; "
                  "tail -15 /tmp/apex-steam.log 2>/dev/null; tail -5 /home/apex/.steam/error.log 2>/dev/null; "
                  "echo APEX-STEAM-LOG-END\n")
        ser.wait_for("APEX-STEAM-LOG-END", 40)
        tail = ser.text[-2500:]
        (WORK / "games.json").write_text(json.dumps(
            {"passed": False, "failed_at": "steam window", "steam_probe": steam_probe,
             "serial_tail": tail}, indent=2))
        print("\nFAIL: no Steam window appeared in %ds" % STEAM_DEADLINE, flush=True)
        print(tail, flush=True)
        shutdown(proc, mon, ser)
        return 1

    result = {
        "passed": True,
        "steam_window": steam_win,
        "booted_from_stick": True,
        "installed": True,
        "update_window_opened": True,
        "games_installed_from_update_window": True,
        "games_seconds": int(began - began),
        "steam_started_after": int(time.time() - began),
        "serial_marker": "APEX-GAMES-DONE" in ser.text,
        "idle_from_installed_system": idle,
        "steam_screenshots": result_shots,
    }
    (WORK / "games.json").write_text(json.dumps(result, indent=2))
    print("\n" + json.dumps(result, indent=2), flush=True)
    shutdown(proc, mon, ser)
    print("\nPASS: stick -> install -> update window -> Games installed -> Steam", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
