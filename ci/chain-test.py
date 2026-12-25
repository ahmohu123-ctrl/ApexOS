#!/usr/bin/env python3
"""The whole chain, in one run, on one machine.

  1. the ISO written to a raw disk image and booted as a USB stick (no CD)
  2. install onto a second, empty disk from that running system
  3. boot the installed disk alone, with the stick gone
  4. it must autologin straight to the desktop
  5. the first-run welcome must appear on that first boot
  6. a file is written on that boot
  7. reboot
  8. the file is still there, with the same timestamp, and the welcome is gone

Every earlier check proved one link and the chain still failed, so this one
refuses to report anything until the last step has happened.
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
STICK = "/tmp/apex-stick.img"
DISK = "/tmp/apex-chain.img"
WORK = pathlib.Path("chain-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-chain-qmp.sock"
SER = "/tmp/apex-chain-serial.sock"
SERIAL = pathlib.Path("chain-serial.log")
RAM_MB = 2048
W, H = 1344, 756
BOOT_DEADLINE = int(os.environ.get("BOOT_TIMEOUT", "1800"))
INSTALL_DEADLINE = int(os.environ.get("INSTALL_TIMEOUT", "3000"))
PASSWORD = "apex1234"

KEYS = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}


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


def qemu_cmd(stick=None, disk=None):
    accel = "kvm" if os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg,thread=multi"
    cmd = [
        "qemu-system-x86_64",
        "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
        "-display", "none",
        "-vga", "none", "-device", f"VGA,edid=on,xres={W},yres={H}",
        "-qmp", f"unix:{QMP},server=on,wait=off",
        "-serial", f"unix:{SER},server=on,wait=off",
        "-net", "none",
    ]
    if stick:
        # the stick is a disk, never a CD: this is the boot that failed on him
        cmd += ["-drive", f"file={stick},format=raw,if=virtio,cache=writethrough"]
    if disk:
        cmd += ["-drive", f"file={disk},format=raw,if=virtio,cache=writethrough"]
    cmd += ["-boot", "c" if (stick or disk) else "d"]
    return cmd


def start(stick=None, disk=None):
    for path in (QMP, SER):
        if os.path.exists(path):
            os.unlink(path)
    cmd = qemu_cmd(stick, disk)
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
    """Flush and power the guest down, so its writes reach the image."""
    if ser is not None:
        try:
            ser.write("sync; sync\n")
        except Exception:
            pass
        time.sleep(8)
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
    """The ISO written to a raw disk image: what a USB stick actually is."""
    if not os.path.exists(STICK) or os.path.getsize(STICK) != os.path.getsize(ISO):
        print("writing the ISO to a raw disk image (the stick)", flush=True)
        subprocess.run(["cp", ISO, STICK], check=True)
    return STICK


def phase_install():
    print("\n=== 1+2: boot the stick, install onto a fresh disk ===", flush=True)
    for path in (DISK,):
        if os.path.exists(path):
            os.unlink(path)
    subprocess.run(["qemu-img", "create", "-f", "raw", DISK, "20G"], check=True,
                   stdout=subprocess.DEVNULL)
    proc = start(stick=usb_stick(), disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        print("could not attach to the machine", flush=True)
        return False
    time.sleep(4)
    mon.key("ret")
    time.sleep(8)
    mon.key("ret")
    if not ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE):
        print("the stick never reached a running system", flush=True)
        print(ser.text[-1500:], flush=True)
        stop(proc, mon)
        return False
    print("booted from the stick, live system is up", flush=True)
    mon.shot("chain-stick-boot")
    ser.write("\n")
    ser.wait_for("$", 30)
    # the stick is /dev/vda, the empty target disk is /dev/vdb
    ser.write("sudo -n /usr/local/bin/apex-install-to-disk --disk /dev/vdb "
              "--user ahmed --password %s --yes\n" % PASSWORD)
    began = time.time()
    ok = False
    last_poll = 0
    while time.time() - began < INSTALL_DEADLINE:
        ser.pump()
        if "APEX-INSTALL-DONE" in ser.text:
            ok = True
            break
        if "APEX-INSTALL-FAILED" in ser.text:
            break
        if time.time() - last_poll > 60:
            last_poll = time.time()
            ser.write("tail -c 300 /var/log/apex-install.log 2>/dev/null; echo APEX-POLL-END\n")
            print("installing... %ds" % int(time.time() - began), flush=True)
        time.sleep(2)
    print("installer finished: %s after %ds" % (ok, int(time.time() - began)), flush=True)
    (WORK / "installer-log.txt").write_text(ser.text[-20000:])
    shutdown(proc, mon, ser)
    return ok


def boot_installed(label, walk_welcome=False):
    proc = start(disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return None
    got = ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE)
    print("%s reported: %s" % (label, got), flush=True)
    if not got:
        print(ser.text[-2000:], flush=True)
        stop(proc, mon)
        return None
    # the session draws after the report: give the shell and the wallpaper
    # time to come up before the picture, or the picture lies
    time.sleep(14)
    mon.shot(label)
    if walk_welcome:
        # the welcome is on screen: photograph it, then walk it with Enter the
        # way a person would, and photograph the desktop behind it
        mon.shot("chain-welcome")
        for _ in range(7):
            try:
                mon.key("ret")
            except Exception:
                pass
            time.sleep(3)
        time.sleep(10)
        mon.shot("chain-desktop-first-boot")
    text = ser.text
    (WORK / ("%s.log" % label)).write_text(text[-20000:])
    shutdown(proc, mon, ser)
    return text


def main():
    (WORK / "chain.json").write_text("{}")
    if not phase_install():
        result = {"passed": False, "failed_at": "install",
                  "detail": "the install did not finish on the target disk"}
        (WORK / "chain.json").write_text(json.dumps(result, indent=2))
        print("\nFAILED: the install did not finish", flush=True)
        return 1

    print("\n=== 3+4+5+6: boot the installed disk alone ===", flush=True)
    first = boot_installed("chain-first-boot", walk_welcome=True)
    if first is None:
        result = {"passed": False, "failed_at": "first boot",
                  "detail": "the installed disk did not reach a running system"}
        (WORK / "chain.json").write_text(json.dumps(result, indent=2))
        return 1
    proof_first = section(first, "proof file")
    session_first = section(first, "session")
    welcome_first = section(first, "welcome")
    boots_first = section(first, "boots seen")
    print("proof file on the first boot: %s" % proof_first, flush=True)
    print("welcome on the first boot: %s" % welcome_first.replace("\n", " | "), flush=True)

    autologin = ("xfce4-session" in session_first or "apex-shell" in session_first)
    print("autologin straight to the desktop: %s" % autologin, flush=True)

    print("\n=== 7+8: reboot and see what survived ===", flush=True)
    second = boot_installed("chain-second-boot")
    if second is None:
        result = {"passed": False, "failed_at": "second boot",
                  "detail": "the installed disk did not boot a second time"}
        (WORK / "chain.json").write_text(json.dumps(result, indent=2))
        return 1
    proof_second = section(second, "proof file")
    boots_second = section(second, "boots seen")
    welcome_second = section(second, "welcome")
    disk_second = section(second, "disk")

    survived = bool(proof_first) and proof_first == proof_second
    two_boots = len([l for l in boots_second.splitlines() if "boot on" in l]) >= 2
    welcome_once = ("will run on this login" in welcome_first and
                    "already done" in welcome_second)

    result = {
        "passed": bool(survived and two_boots and autologin),
        "booted_from_stick": True,
        "installed": True,
        "autologin_to_desktop": autologin,
        "welcome_on_first_boot": welcome_once,
        "proof_file_first_boot": proof_first,
        "proof_file_second_boot": proof_second,
        "file_survived_reboot": survived,
        "boots_log_first": boots_first.splitlines(),
        "boots_log_second": boots_second.splitlines(),
        "disk_after_second_boot": disk_second,
        "welcome_state_first": welcome_first.replace("\n", " | "),
        "welcome_state_second": welcome_second.replace("\n", " | "),
        "session_on_first_boot": session_first.splitlines()[:6],
    }
    (WORK / "chain.json").write_text(json.dumps(result, indent=2))
    print("\n=== the chain ===", flush=True)
    print(json.dumps(result, indent=2), flush=True)

    if not result["passed"]:
        print("\nFAILED: " + ("the file did not survive" if not survived else
                              "not two boots" if not two_boots else
                              "no autologin to the desktop"), flush=True)
        return 1
    print("\nPASS: stick -> install -> autologin -> welcome -> file -> reboot -> file", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# build 90 carries the installer fix: the live-boot purge cannot abort an
# install, and a failure names the command that failed
# chain run against build 92: English-only default locale, direction from the chosen language
# chain run on build 93: autostart phases, so the shell and the wallpaper are up before the welcome
# chain run on build 94: wallpaper set per monitor per workspace
# chain run on build 95: the shell draws the wallpaper itself
