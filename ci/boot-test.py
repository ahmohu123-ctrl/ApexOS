#!/usr/bin/env python3
"""Boot the built ISO in QEMU and prove the desktop is real.

- `--dry-run` starts QEMU with the same flags against a dummy image and quits
  after five seconds, so a bad flag costs seconds instead of a whole build.
- otherwise: boots the ISO with no network and no disk at the design's own
  1344x756, waits for the image's own report on the serial console, screenshots
  the boot in progress and the finished desktop, and reads idle memory from
  inside the running system.
"""
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time

from PIL import Image, ImageStat

ISO = sys.argv[-1]
WORK = pathlib.Path("boot-proof")
WORK.mkdir(exist_ok=True)
SERIAL = pathlib.Path("serial.log")
QMP = "/tmp/apex-qmp.sock"
RAM_MB = 2048
BUDGET_MB = 1000
W, H = 1344, 756
DEADLINE = int(os.environ.get("BOOT_TIMEOUT", "2400"))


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

    def cmd(self, name, **args):
        msg = {"execute": name}
        if args:
            msg["arguments"] = args
        self.sock.sendall((json.dumps(msg) + "\n").encode())
        while True:
            reply = self.read()
            if "return" in reply or "error" in reply:
                return reply


def usb_image(iso):
    """The ISO written to a raw disk image: what a USB stick actually is."""
    stick = "/tmp/apex-stick.img"
    if not os.path.exists(stick) or os.path.getsize(stick) != os.path.getsize(iso):
        print("writing the ISO to a raw disk image", flush=True)
        subprocess.run(["cp", iso, stick], check=True)
    return stick


def qemu_cmd(iso):
    accel = "kvm" if os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg,thread=multi"
    return [
        "qemu-system-x86_64",
        "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
        *(["-drive", "file=%s,format=raw,if=virtio" % usb_image(iso), "-boot", "c"]
          if os.environ.get("APEX_BOOT_USB") == "1" else ["-cdrom", iso, "-boot", "d"]),
        "-display", "none",
        "-vga", "none", "-device", f"VGA,edid=on,xres={W},yres={H}",
        "-qmp", f"unix:{QMP},server=on,wait=off",
        "-serial", f"file:{SERIAL}",
        "-no-reboot", "-net", "none",
    ]


def start_qemu():
    if os.path.exists(QMP):
        os.unlink(QMP)
    if SERIAL.exists():
        SERIAL.unlink()
    cmd = qemu_cmd(ISO)
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.Popen(cmd)


def dry_run():
    """The same command line, a dummy image, five seconds."""
    dummy = "/tmp/dummy.iso"
    with open(dummy, "wb") as fh:
        fh.write(b"\0" * (1024 * 1024))
    cmd = qemu_cmd(dummy) + ["-S"]
    print("+ " + " ".join(cmd), flush=True)
    err = open("/tmp/qemu-dryrun.err", "wb")
    proc = subprocess.Popen(cmd, stderr=err)
    time.sleep(5)
    alive = proc.poll() is None
    if alive:
        proc.kill()
    err.close()
    said = open("/tmp/qemu-dryrun.err", errors="replace").read().strip()
    if said:
        print("qemu said: " + said[:800], flush=True)
    if not alive:
        print("DRY RUN FAILED: the command line was refused", flush=True)
        return 1
    print("dry run ok: the command line is accepted", flush=True)
    return 0


def screenshot(mon, name):
    ppm = pathlib.Path(f"/tmp/{name}.ppm")
    if ppm.exists():
        ppm.unlink()
    mon.cmd("screendump", filename=str(ppm))
    for _ in range(20):
        if ppm.exists() and ppm.stat().st_size > 0:
            break
        time.sleep(0.5)
    if not ppm.exists():
        print("screendump produced no file for " + name, flush=True)
        return None
    img = Image.open(ppm).convert("RGB")
    png = WORK / f"{name}.png"
    img.save(png)
    spread = round(ImageStat.Stat(img.convert("L")).stddev[0], 2)
    print("%s: %dx%d luminance stddev %s" % (name, img.size[0], img.size[1], spread), flush=True)
    return {"path": str(png), "size": list(img.size), "stddev": spread}


def serial_text():
    return SERIAL.read_text(errors="replace") if SERIAL.exists() else ""


def used_mb(text):
    m = re.search(r"^Mem:\s+(\d+)\s+(\d+)\s+", text, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def main():
    proc = start_qemu()
    started = time.time()
    report = ""
    shots = {}
    mon = None
    for _ in range(60):
        try:
            mon = Monitor(QMP)
            break
        except Exception:
            if proc.poll() is not None:
                break
            time.sleep(1)
    # the live ISO's boot menu waits for a key: press Enter, twice in case the
    # menu is still drawing when the first one lands
    if mon is not None:
        for delay in (4, 12):
            time.sleep(delay if delay == 4 else delay - 4)
            try:
                mon.key("ret")
                print("sent Enter to the boot menu", flush=True)
            except Exception as exc:
                print("could not send Enter: %s" % exc, flush=True)
    pending = [(45, "boot-1"), (150, "boot-2"), (240, "boot-3")]
    while time.time() - started < DEADLINE:
        if proc.poll() is not None:
            print("QEMU exited before the desktop reported", flush=True)
            break
        elapsed = time.time() - started
        while pending and elapsed >= pending[0][0] and mon is not None:
            _, name = pending.pop(0)
            shots[name] = screenshot(mon, name)
        report = serial_text()
        if "APEX-REPORT-END" in report:
            print("desktop reported after %ds" % int(time.time() - started), flush=True)
            break
        time.sleep(5)
    else:
        print("timed out waiting for the desktop report", flush=True)

    # the session paints a few seconds after it reports: give it room
    time.sleep(25)
    try:
        if mon is None:
            mon = Monitor(QMP)
        # the session may still be painting when the report lands: take a few
        # frames a few seconds apart and keep the first one that is not blank
        for attempt in range(1, 9):
            # the screen blanks on idle and photographs black: a keystroke
            # before the frame is what wakes it
            try:
                mon.key("shift_l")
            except Exception:
                pass
            time.sleep(2)
            shot = screenshot(mon, "desktop" if attempt == 1 else "desktop-%d" % attempt)
            if shot and shot["stddev"] >= 3:
                shots["desktop"] = shot
                break
            time.sleep(6)
        if os.environ.get("APEX_OPEN_SETTINGS", "1") == "1":
            try:
                mon.key("meta_l", "s")
                print("sent Super+S to open Settings", flush=True)
            except Exception as exc:
                print("could not send Super+S: %s" % exc, flush=True)
            time.sleep(16)
            for attempt in range(1, 4):
                shot = screenshot(mon, "settings" if attempt == 1 else "settings-%d" % attempt)
                if shot and shot["stddev"] >= 3:
                    shots["settings"] = shot
                    break
                time.sleep(6)
        mon.cmd("quit")
    except Exception as exc:
        print("monitor problem: %s" % exc, flush=True)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()

    (WORK / "serial.log").write_text(report)
    total_mb, used = used_mb(report)
    summary = {
        "iso": ISO,
        "boot_seconds": int(time.time() - started),
        "desktop_reported": "APEX-REPORT-END" in report,
        "screenshots": shots,
        "mem_total_mb": total_mb,
        "mem_used_mb": used,
        "budget_mb": BUDGET_MB,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2))

    print("\n=== boot proof ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)
    if report:
        start = report.find("APEX-REPORT-BEGIN")
        print("\n=== serial report ===", flush=True)
        print(report[start:start + 4000] if start >= 0 else report[-4000:], flush=True)

    failures = []
    if "APEX-REPORT-END" not in report:
        failures.append("the desktop never reported; the screen did not reach a running session")
    if not shots.get("desktop") or shots["desktop"]["stddev"] < 3:
        failures.append("the screenshot is blank")
    if used is None:
        failures.append("no memory reading came back from the booted system")
    elif used > BUDGET_MB:
        failures.append("idle memory %s MB is over the %s MB budget" % (used, BUDGET_MB))
    if failures:
        print("\nFAILED: " + "; ".join(failures), flush=True)
        return 1
    print("\nPASS: desktop up, %s MB idle of %s MB" % (used, total_mb), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
