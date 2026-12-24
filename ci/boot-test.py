#!/usr/bin/env python3
"""Boot the built ISO in QEMU and prove the desktop is real.

- boots the ISO with no network and no disk, at the design's own 1344x756
- waits for the image's own report to reach the serial console
- screenshots the running desktop, then clicks the dock's browser icon and
  screenshots again to show the window chrome
- fails when the screen is blank or idle memory is over budget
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

ISO = sys.argv[1]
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
        self.read()                      # greeting
        self.cmd("qmp_capabilities")

    def read(self):
        while b"\n" in self.buf or not self.buf:
            try:
                chunk = self.sock.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            self.buf += chunk
            if b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                return json.loads(line)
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

    def click(self, x, y):
        def ev(kind, axis, value):
            return {"type": kind, "data": {"axis": axis, "value": int(value)}}
        ax = x / W * 32767
        ay = y / H * 32767
        self.cmd("input-send-event", events=[ev("abs", "x", ax), ev("abs", "y", ay)])
        time.sleep(0.4)
        self.cmd("input-send-event", events=[{"type": "btn", "data": {"down": True, "button": "left"}}])
        time.sleep(0.15)
        self.cmd("input-send-event", events=[{"type": "btn", "data": {"down": False, "button": "left"}}])


def start_qemu(with_tablet=True):
    for path in (QMP,):
        if os.path.exists(path):
            os.unlink(path)
    if SERIAL.exists():
        SERIAL.unlink()
    # /dev/kvm exists on some runners but the user cannot open it, so test access
    kvm = os.path.exists("/dev/kvm") and os.access("/dev/kvm", os.R_OK | os.W_OK)
    accel = "kvm" if kvm else "tcg,thread=multi"
    print("accelerator:", accel, flush=True)
    cmd = [
        "qemu-system-x86_64",
        "-m", str(RAM_MB), "-smp", "2", "-accel", accel,
        "-cdrom", ISO, "-boot", "d",
        "-display", "none",
        "-vga", "none", "-device", f"VGA,edid=on,xres={W},yres={H}",
    ]
    if with_tablet:
        # an absolute pointer, so the dock can be clicked by coordinates
        cmd += ["-device", "qemu-xhci,id=xhci", "-device", "usb-tablet,bus=xhci.0"]
    cmd += [
        "-qmp", f"unix:{QMP},server=on,wait=off",
        "-serial", f"file:{SERIAL}",
        "-no-reboot", "-net", "none",
    ]
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.Popen(cmd)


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
        print(f"screendump produced no file for {name}", flush=True)
        return None
    img = Image.open(ppm).convert("RGB")
    png = WORK / f"{name}.png"
    img.save(png)
    spread = round(ImageStat.Stat(img.convert("L")).stddev[0], 2)
    print(f"{name}: {img.size[0]}x{img.size[1]} luminance stddev {spread}", flush=True)
    return {"path": str(png), "size": list(img.size), "stddev": spread}


def serial_text():
    return SERIAL.read_text(errors="replace") if SERIAL.exists() else ""


def used_mb(text):
    m = re.search(r"^Mem:\s+(\d+)\s+(\d+)\s+", text, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def main():
    proc = start_qemu()
    # if the pointer device is not available in this QEMU, boot anyway
    time.sleep(8)
    if proc.poll() is not None:
        print("QEMU refused the pointer device; booting without it", flush=True)
        proc = start_qemu(with_tablet=False)
    started = time.time()
    report = ""
    shots = {}
    mon = None
    for _ in range(60):
        try:
            mon = Monitor(QMP)
            break
        except Exception:
            time.sleep(1)
    # the boot in progress: the splash is up for the first minute or two
    boot_shots = [(30, "boot-1"), (75, "boot-2"), (120, "boot-3")]
    while time.time() - started < DEADLINE:
        if proc.poll() is not None:
            print("QEMU exited before the desktop reported", flush=True)
            break
        elapsed = time.time() - started
        while boot_shots and elapsed >= boot_shots[0][0] and mon is not None:
            _, name = boot_shots.pop(0)
            shots[name] = screenshot(mon, name)
        report = serial_text()
        if "APEX-REPORT-END" in report:
            print("desktop reported after %ds" % int(time.time() - started), flush=True)
            break
        time.sleep(5)
    else:
        print("timed out waiting for the desktop report", flush=True)

    time.sleep(3)
    try:
        if mon is None:
            mon = Monitor(QMP)
        shots["desktop"] = screenshot(mon, "desktop")
        # the dock's Brave icon: five 30 px tiles with 9 px gaps, centred, in a
        # 42 px bar flush to the bottom; Brave is the second tile
        total = 5 * 30 + 4 * 9
        x = W / 2 - total / 2 + (1 * 39 + 15)
        y = H - 21
        print("clicking the dock browser icon at %d,%d" % (x, y), flush=True)
        mon.click(x, y)
        time.sleep(30)
        shots["window"] = screenshot(mon, "desktop-browser")
        mon.cmd("quit")
    except Exception as exc:                      # noqa: BLE001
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
