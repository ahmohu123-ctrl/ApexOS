#!/usr/bin/env python3
"""Install ApexOS into a fresh virtual disk and prove the install is real.

The install runs the same script the Install window runs, driven over the
serial console so nothing depends on clicking a button:

  install  - boot the ISO with an empty disk, log in on ttyS0, run
             apex-install-to-disk against the disk, wait for its done line.
  boot 1   - boot the disk alone, with no ISO attached. The installed system
             writes its own report, including a proof file.
  boot 2   - reset that machine and boot it again. The proof file has to still
             be there, and the installed system has to still hold our shell,
             Settings, Brave and the wallpaper.

Every claim in the summary comes from the installed system's own report.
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
DISK = sys.argv[2] if len(sys.argv) > 2 else "/tmp/apex-install.img"
WORK = pathlib.Path("install-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-install-qmp.sock"
SER = "/tmp/apex-install-serial.sock"
SERIAL = pathlib.Path("install-serial.log")
RAM_MB = 2048
W, H = 1344, 756
BOOT_DEADLINE = int(os.environ.get("BOOT_TIMEOUT", "1800"))
INSTALL_DEADLINE = int(os.environ.get("INSTALL_TIMEOUT", "3000"))

KEYS = {c: c for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
KEYS.update({" ": "spc", "-": "minus", ".": "dot", "/": "slash", "_": "shift-minus"})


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
    """Reads and writes the guest's serial console, and keeps a copy on disk."""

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


def type_keys(mon, text):
    """Type into the guest's keyboard: the login screen has the field focused."""
    for ch in text:
        code = KEYS.get(ch)
        if code:
            mon.key(code)
            time.sleep(0.08)


def qemu_cmd(iso=None, disk=None):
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
    if iso:
        cmd += ["-cdrom", iso, "-boot", "d"]
    else:
        cmd += ["-boot", "c"]
    if disk:
        # writethrough: the guest's writes must reach the image file, otherwise
        # killing the machine after the report loses them and survival looks broken
        cmd += ["-drive", f"file={disk},format=raw,if=virtio,cache=writethrough"]
    return cmd


def start(iso=None, disk=None):
    for path in (QMP, SER):
        if os.path.exists(path):
            os.unlink(path)
    cmd = qemu_cmd(iso, disk)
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
    """Flush the guest's writes and power it down, so nothing sits in its page
    cache when the machine goes away. Killing QEMU a few seconds after the
    guest writes a file loses that file, and that is not the installed
    system's fault: it is this harness's. Fall back to quit if the guest will
    not come down on its own."""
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
        print("guest did not power down in %ds, killing it" % timeout, flush=True)
    stop(proc, mon)


def boot_menu(mon, ser):
    for delay in (4, 12):
        time.sleep(delay if delay == 4 else delay - 4)
        try:
            mon.key("ret")
        except Exception:
            pass


def section(text, name):
    m = re.search(r"--- %s ---\n(.*?)(?:\n--- |\nAPEX-REPORT-END)" % re.escape(name), text, re.S)
    return m.group(1).strip() if m else ""


def install_phase():
    print("\n=== phase 1: install onto a fresh disk ===", flush=True)
    if os.path.exists(DISK):
        os.unlink(DISK)
    subprocess.run(["qemu-img", "create", "-f", "raw", DISK, "20G"], check=True,
                   stdout=subprocess.DEVNULL)
    proc = start(iso=ISO, disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        print("could not attach to the machine", flush=True)
        return False
    boot_menu(mon, ser)
    if not ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE):
        print("the live system never reported", flush=True)
        print(ser.text[-1500:], flush=True)
        stop(proc, mon)
        return False
    print("live system is up", flush=True)
    mon.shot("live-desktop")

    # log in on the serial console: the live user has no password
    ser.write("\n")
    # the console autologins as the live user; if it ever asks, answer it
    ser.wait_for("$", 30)
    if "login:" in ser.text[-400:]:
        ser.write("apex\n")
        time.sleep(2)
        ser.pump()
        if "assword" in ser.text[-200:]:
            ser.write("\n")
        time.sleep(2)
        ser.pump()
    print("console is ready, starting the installer", flush=True)

    cmd = ("sudo -n /usr/local/bin/apex-install-to-disk --disk /dev/vda "
           "--user ahmed --password apex1234 --yes\n")
    ser.write(cmd)
    began = time.time()
    ok = False
    failed = ""
    last_poll = 0
    while time.time() - began < INSTALL_DEADLINE:
        ser.pump()
        if "APEX-INSTALL-DONE" in ser.text:
            ok = True
            break
        if "APEX-INSTALL-FAILED" in ser.text:
            failed = "APEX-INSTALL-FAILED"
            break
        # the installer writes to /var/log/apex-install.log, so ask the console
        # for the tail of that file instead of waiting for output that never comes
        if time.time() - last_poll > 45:
            last_poll = time.time()
            ser.write("tail -c 400 /var/log/apex-install.log 2>/dev/null; echo APEX-POLL-END\n")
            print("installing... %ds" % int(time.time() - began), flush=True)
        time.sleep(2)
    print("installer finished: %s after %ds" % (ok, int(time.time() - began)), flush=True)
    if not ok:
        print(ser.text[-3000:], flush=True)
    (WORK / "installer-log.txt").write_text(ser.text[-20000:])
    shutdown(proc, mon, ser)
    return ok


def boot_installed(label, login=False):
    proc = start(iso=None, disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return None, None, None
    got = ser.wait_for("APEX-REPORT-END", BOOT_DEADLINE)
    print("%s reported: %s" % (label, got), flush=True)
    if got:
        mon.shot(label)
        # the report has just written its proof file; give the guest's own
        # journal time to commit it before this harness powers the machine off
        time.sleep(6)
    if got and login:
        # log in as the account the installer created, then let the desktop
        # draw before the picture
        time.sleep(6)
        # the first-run welcome is on screen: photograph it, then walk it with
        # the keyboard the way a person would, and photograph what is behind it
        mon.shot("installed-welcome")
        for _ in range(7):
            try:
                mon.key("ret")
            except Exception:
                pass
            time.sleep(3)
        time.sleep(10)
        type_keys(mon, "apex1234")
        mon.key("ret")
        print("logged in on the installed machine", flush=True)
        for attempt in range(1, 6):
            time.sleep(18)
            mon.shot("installed-desktop" if attempt == 1 else "installed-desktop-%d" % attempt)
    return proc, mon, ser


def main():
    if not install_phase():
        print("FAILED: the install did not complete", flush=True)
        return 1

    print("\n=== phase 2: first boot of the installed disk ===", flush=True)
    proc, mon, ser = boot_installed("installed-first-boot", login=True)
    if ser is None:
        print("FAILED: could not attach to the installed machine", flush=True)
        return 1
    first = ser.text
    (WORK / "first-boot.log").write_text(first[-20000:])
    shutdown(proc, mon, ser)
    proof_first = section(first, "proof file")
    print("proof file on first boot: %s" % proof_first, flush=True)

    try:
        inspect_image("first-boot")
    except Exception as exc:
        # the disk dump is a diagnostic: it explains a failure, it must never
        # create one, and it has taken this workflow down before
        print("disk inspection skipped: %s" % exc, flush=True)
        (WORK / "disk-first-boot.txt").write_text("inspection failed: %s\n" % exc)

    print("\n=== phase 3: reboot the installed disk ===", flush=True)
    proc, mon, ser = boot_installed("installed-second-boot")
    if ser is None:
        print("FAILED: could not attach to the installed machine", flush=True)
        return 1
    second = ser.text
    (WORK / "second-boot.log").write_text(second[-20000:])
    shutdown(proc, mon, ser)

    try:
        inspect_image("second-boot")
    except Exception as exc:
        print("disk inspection skipped: %s" % exc, flush=True)
        (WORK / "disk-second-boot.txt").write_text("inspection failed: %s\n" % exc)

    proof_second = section(second, "proof file")
    pieces = section(second, "installed pieces")
    boots = section(second, "boots seen")
    disk = section(second, "disk")
    missing = [l for l in pieces.splitlines() if l.startswith("MISS")]

    summary = {
        "boot_records": boots.splitlines(),
        "proof_file_first_boot": proof_first,
        "proof_file_second_boot": proof_second,
        "missing_pieces": missing,
        "installed_pieces": pieces.splitlines(),
        "disk": disk,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2))
    print("\n=== install proof ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)

    failures = []
    if not proof_first:
        failures.append("the installed system never wrote its proof file")
    if not proof_second:
        failures.append("no proof file after the reboot")
    elif proof_first and proof_second != proof_first:
        failures.append("the proof file changed between boots, so nothing survived")
    if missing:
        failures.append("missing from the installed system: " + ", ".join(missing))
    if failures:
        print("\nFAILED: " + "; ".join(failures), flush=True)
        return 1
    print("\nPASS: installed, rebooted, proof file and branding survived", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# re-run against the build with GRUB in the image
