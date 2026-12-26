#!/usr/bin/env python3
"""Install ApexOS the way that already works, and photograph it.

Run 5: the machine is asked about sudo before the installer is blamed.

The window is not in this path at all: the installer that the chain runs proved
is started from the machine's own console, the screen is photographed while it
works, and then the machine is rebooted with the stick taken away. If the
picture of that boot is a desktop, he can install ApexOS today.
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
WORK = pathlib.Path("cli-proof")
WORK.mkdir(exist_ok=True)
STICK = "/tmp/apex-cli-stick.img"
DISK = "/tmp/apex-cli.img"
QMP = "/tmp/apex-cli-qmp.sock"
SER = "/tmp/apex-cli-serial.sock"
SERIAL = WORK / "cli-serial.log"
RAM_MB = 3072
W, H = 1344, 756
PASSWORD = "apex1234"
BOOT_DEADLINE = int(os.environ.get("BOOT_TIMEOUT", "1800"))
INSTALL_DEADLINE = int(os.environ.get("INSTALL_TIMEOUT", "2400"))
ONLINE_BOOT_DEADLINE = int(os.environ.get("ONLINE_BOOT_TIMEOUT", "2400"))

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
        if ppm.exists():
            try:
                from PIL import Image
                out = WORK / ("%s.png" % name)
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


def looks_like_desktop(path):
    if path is None:
        return False
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        px = list(im.getdata())
        coloured = sum(1 for r, g, b in px if max(r, g, b) - min(r, g, b) > 25)
        return len(px) > 0 and coloured / len(px) > 0.15
    except Exception:
        return False


def qemu_cmd(stick=None, disk=None):
    accel = "kvm" if os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg,thread=multi"
    cmd = ["qemu-system-x86_64", "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
           "-display", "none", "-vga", "none",
           "-device", "VGA,edid=on,xres=%d,yres=%d" % (W, H),
           "-qmp", "unix:%s,server=on,wait=off" % QMP,
           "-serial", "unix:%s,server=on,wait=off" % SER,
           "-net", "none"]
    if stick:
        cmd += ["-drive", "file=%s,format=raw,if=virtio,cache=writethrough" % stick]
    if disk:
        cmd += ["-drive", "file=%s,format=raw,if=virtio,cache=writethrough" % DISK]
    cmd += ["-boot", "c"]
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


def shutdown(proc, mon, ser, timeout=180):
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
                print("guest powered down after %ds" % int(time.time() - began), flush=True)
                return
            try:
                ser.pump()
            except Exception:
                pass
            time.sleep(2)
    stop(proc, mon)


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

    print("\n=== boot the stick, as he would ===", flush=True)
    proc = start(stick=usb_stick(), disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        print("the machine did not start", flush=True)
        return 1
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
    desk = mon.shot("cli-01-desktop")
    record("the live desktop draws", looks_like_desktop(desk), "cli-01-desktop",
           "frame is a desktop" if looks_like_desktop(desk) else "frame is not a desktop")

    # --- why sudo might refuse: ask the machine before blaming the installer --
    probe = ("id; echo ---; sudo -n id -u; echo SUDOID-$?; echo ---; "
             "cat /etc/sudoers.d/10-apex-live 2>&1; echo ---; ls -l /etc/sudoers.d/ 2>&1; "
             "echo ---; sudo -n -l 2>&1 | head -20; echo SUDOPROBE-END")
    ser.write("\n")
    time.sleep(1)
    ser.write(probe + "\n")
    ser.wait_for("SUDOPROBE-END", 90)
    ser.pump()
    notes["sudo_probe"] = ser.text[-2000:]
    print("\n=== sudo probe ===\n%s" % notes["sudo_probe"], flush=True)

    # --- the installer, started from the machine's own console --------------
    # the stick is the first virtio drive, so the disk to install onto is the
    # second one: /dev/vda is the live medium itself and the installer rightly
    # refuses to wipe it
    command = ("sudo -n /usr/local/bin/apex-install-to-disk --disk /dev/vdb "
               "--user ahmed --password %s --yes; echo CLIEXIT-$?" % PASSWORD)
    print("\n=== starting the installer: %s" % command, flush=True)
    time.sleep(2)
    ser.write("\n")
    time.sleep(1)
    ser.write(command + "\n")
    notes["command"] = command
    began = time.time()
    frames = 0
    finished = False
    while time.time() - began < INSTALL_DEADLINE:
        ser.pump()
        # the console echoes the command line back, so a plain substring match
        # finds the marker in the echo and calls the install finished four
        # seconds in; only a line that is exactly CLIEXIT-<number> is the
        # installer's own exit
        found = re.search(r"(?m)^CLIEXIT-(\d+)\s*$", ser.text.replace("\r", ""))
        if found:
            finished = found.group(1) == "0"
            break
        if frames < 60 and int(time.time() - began) >= frames * 60:
            mon.shot("cli-install-%02d" % frames)
            frames += 1
        time.sleep(2)
    notes["install_seconds"] = int(time.time() - began)
    notes["frames"] = frames
    ser.pump()
    tail = ser.text[-2500:]
    notes["console_tail"] = tail
    print("\n=== the console says ===\n%s" % tail, flush=True)
    mon.shot("cli-02-after-install")
    record("the installer ran and finished", finished, "cli-02-after-install",
           "%ds, %d frames" % (notes["install_seconds"], frames))

    # the installer writes its own log; read it back before shutting down
    ser.write("tail -25 /var/log/apex-install.log 2>&1; echo LOGEND-$?\n")
    ser.wait_for("LOGEND-", 60)
    ser.pump()
    notes["install_log"] = ser.text[-3000:]
    print("\n=== the installer's log ===\n%s" % notes["install_log"], flush=True)

    shutdown(proc, mon, ser)

    if not finished:
        # nothing was installed, so booting the disk would only prove that an
        # empty disk does not boot: stop here and say why
        record("the installed system boots to a desktop", False, "cli-02-after-install",
               "the installer did not finish, so there was nothing to boot")
        (WORK / "cli.json").write_text(json.dumps({"passed": False, "checks": checks,
                                                   "notes": notes}, indent=2))
        print("\nthe installer did not finish; not booting an empty disk", flush=True)
        return 1

    # --- the machine without the stick: the only proof that matters ---------
    print("\n=== boot the installed disk ===", flush=True)
    proc = start(disk=True)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        print("the machine did not start from the disk", flush=True)
        return 1
    time.sleep(10)
    for _ in range(8):
        mon.key("ret")
        time.sleep(5)
    began = time.time()
    final = None
    while time.time() - began < ONLINE_BOOT_DEADLINE:
        mon.key("shift_l")
        time.sleep(20)
        final = mon.shot("cli-boot-%d" % int((time.time() - began) / 20))
        if looks_like_desktop(final):
            break
    final = mon.shot("cli-03-installed-desktop")
    lit = looks_like_desktop(final)
    record("the installed system boots to a desktop", lit, "cli-03-installed-desktop",
           "frame is a desktop" if lit else "frame is not a desktop")
    if ser is not None:
        ser.pump()
        notes["installed_console"] = ser.text[-2000:]

    passed = all(c["passed"] for c in checks)
    (WORK / "cli.json").write_text(json.dumps({"passed": passed, "checks": checks,
                                               "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]},
                            indent=2), flush=True)
    shutdown(proc, mon, ser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
