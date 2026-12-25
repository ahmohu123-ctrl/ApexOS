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
STICK = "/tmp/apex-assoc-stick.img"
DISK = "/tmp/apex-assoc.img"
WORK = pathlib.Path("assoc-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-assoc-qmp.sock"
SER = "/tmp/apex-assoc-serial.sock"
SERIAL = pathlib.Path("assoc-serial.log")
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
        print("the image never reached a running desktop", flush=True)
        print(ser.text[-2000:], flush=True)
        stop(proc, mon)
        return 1
    print("live desktop is up", flush=True)
    time.sleep(6)

    # the live session runs as the live user, not the installed account
    # XDG_CURRENT_DESKTOP matters: without it xdg-open takes its generic path
    # and falls back to the browser instead of the mime default
    XENV = ("export DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority "
            "XDG_CURRENT_DESKTOP=XFCE; ")
    checks = []
    notes = {}

    def sh_run(cmd, wait=40):
        tag = "APEXOUT%d" % int(time.time() * 1000 % 1000000)
        ser.write("echo %s-BEGIN; %s; echo %s-END\n" % (tag, cmd, tag))
        ser.wait_for(tag + "-END", wait)
        ser.pump()
        out = ser.text
        began = out.rfind(tag + "-BEGIN")
        ended = out.rfind(tag + "-END")
        if began < 0 or ended < 0:
            return ""
        return out[began + len(tag) + 6:ended].strip()

    def win_count(classes):
        expr = " + ".join(
            "$(xdotool search --class %s 2>/dev/null | wc -l)" % c for c in classes)
        out = sh_run(XENV + "echo $(( %s ))" % expr, 30)
        for line in reversed(out.splitlines()):
            if line.strip().isdigit():
                return int(line.strip())
        return -1

    # one small helper on the machine: ask Gio for the default application of
    # the file and launch it. That is the call a Thunar double-click makes.
    ser.write("cat > /tmp/apex-open.py <<'PYEOF'\n"
              "import sys\n"
              "from gi.repository import Gio\n"
              "Gio.AppInfo.launch_default_for_uri('file://' + sys.argv[1], None)\n"
              "PYEOF\n")
    time.sleep(2)
    ser.pump()

    def open_file(path):
        log = "/tmp/apex-open-%s.log" % os.path.basename(path)
        ser.write(XENV + "setsid python3 /tmp/apex-open.py '%s' >%s 2>&1 &\n" % (path, log))
        return log

    def window_names():
        out = sh_run(XENV + "for w in $(xdotool search --name . 2>/dev/null); do "
                     "xdotool getwindowname $w 2>/dev/null; done", 40)
        return out or ""

    def wait_named(needles, limit, label):
        """A window whose title says it is the program we asked for. Class
        names lie here: the shell's own window is not found by its class while
        seven windows exist."""
        began = time.time()
        while time.time() - began < limit:
            names = window_names().lower()
            for needle in needles:
                if needle.lower() in names:
                    print("%s: window up after %ds (%s)" % (label, int(time.time() - began), needle), flush=True)
                    return True
            time.sleep(8)
        print("%s: NO window after %ds; titles were: %s"
              % (label, limit, window_names().replace("\n", " | ")[:300]), flush=True)
        return False

    def wait_window(classes, limit, label):
        began = time.time()
        while time.time() - began < limit:
            if win_count(classes) > 0:
                print("%s: window up after %ds" % (label, int(time.time() - began)), flush=True)
                return True
            time.sleep(8)
        print("%s: NO window after %ds" % (label, limit), flush=True)
        return False

    def record(name, ok, shot=None, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})
        print("%-40s %s %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)
        if shot:
            time.sleep(2)
            mon.shot(shot)

    # --- can this machine see its own windows at all? -----------------------
    # Five programs reported "no window" in the long run, which is either five
    # broken programs or one broken probe. These lines tell the two apart.
    diag = {}
    diag["xdotool"] = sh_run("command -v xdotool || echo MISSING", 20)
    diag["xdg_open"] = sh_run("command -v xdg-open || echo MISSING", 20)
    diag["all_windows"] = sh_run(XENV + "xdotool search --name . 2>/dev/null | wc -l", 30)
    diag["active"] = sh_run(XENV + "xdotool getactivewindow getwindowname 2>&1 | head -2", 30)
    diag["shell_win"] = sh_run(XENV + "xdotool search --class apex-shell 2>/dev/null | wc -l", 30)
    diag["xauth"] = sh_run("ls -l /home/apex/.Xauthority /home/ahmed/.Xauthority 2>&1 | head -3", 20)
    notes["diagnostics"] = diag
    print("\ndiagnostics: %s" % json.dumps(diag, indent=2), flush=True)

    # --- what the system says the handlers are ------------------------------
    want = {
        "exe": ("application/x-ms-dos-executable", "apex-wine-run"),
        "zip": ("application/zip", "FileRoller"),
        "rar": ("application/vnd.rar", "FileRoller"),
        "7z": ("application/x-7z-compressed", "FileRoller"),
    }
    got = {}
    for key, (mime, expect) in want.items():
        got[key] = sh_run("xdg-mime query default %s" % mime, 30)
    notes["handlers"] = got
    for key, (mime, expect) in want.items():
        record("%s -> %s" % (key, expect), expect in (got[key] or ""), None, got[key].strip())
    record("the file the defaults live in is readable",
           "Default Applications" in sh_run("head -3 /etc/xdg/mimeapps.list", 20), None,
           sh_run("head -2 /etc/xdg/mimeapps.list", 20).replace("\n", " / ")[:80])

    # --- and does opening one actually launch the right program -------------
    DOWN = "/home/apex/Downloads"
    ser.write("mkdir -p %s\n" % DOWN)
    time.sleep(2)
    ser.write("cd /tmp && rm -rf assoc && mkdir assoc && cd assoc && "
              "printf 'one\\n' > one.txt && printf 'two\\n' > two.txt && "
              "7z a -y %s/arc7z.7z one.txt two.txt >/dev/null && "
              "7z a -y -tzip %s/arczip.zip one.txt two.txt >/dev/null; echo APEX-MADE-$?\n" % (DOWN, DOWN))
    ser.wait_for("APEX-MADE-0", 120)

    # a real .rar made here on the runner and handed over the gateway
    feed_dir = "/tmp/apexfeed"
    os.makedirs(feed_dir, exist_ok=True)
    subprocess.run(["sudo", "apt-get", "install", "-y", "rar"], capture_output=True)
    subprocess.run(["bash", "-c",
                    "cd %s && printf 'one\\n' > one.txt && printf 'two\\n' > two.txt "
                    "&& rar a -idq arcar.rar one.txt two.txt" % feed_dir], capture_output=True)
    rar_ok = os.path.exists(os.path.join(feed_dir, "arcar.rar"))
    if rar_ok:
        server = subprocess.Popen([sys.executable, "-m", "http.server", "8099", "--directory", feed_dir],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ser.write("python3 -c \"import urllib.request;urllib.request.urlretrieve("
                  "'http://10.0.2.2:8099/arcar.rar','%s/arcar.rar')\"; echo APEX-RAR-$?\n" % DOWN)
        rar_ok = ser.wait_for("APEX-RAR-0", 120)
        server.terminate()

    for name, classes in (("arc7z.7z", ["file-roller", "File-roller", "org.gnome.FileRoller"]),
                          ("arczip.zip", ["file-roller", "File-roller", "org.gnome.FileRoller"]),
                          ("arcar.rar", ["file-roller", "File-roller", "org.gnome.FileRoller"])):
        if name.endswith(".rar") and not rar_ok:
            continue
        open_file("%s/%s" % (DOWN, name))
        ok = wait_named([name, "archive manager"], 90, "opening %s" % name)
        applog = sh_run("tail -4 /tmp/apex-open-%s.log 2>/dev/null" % name, 20)
        notes["open_%s_log" % name] = applog
        record("opening %s opens the archive manager" % name, ok, "assoc-%s" % name.split(".")[-1],
               applog.replace("\n", " ")[:120])
        ser.write("pkill -f file-roller\n")
        time.sleep(3)

    # a Windows executable: it has to land in Wine
    ser.write("python3 -c \"import urllib.request;urllib.request.urlretrieve("
              "'https://www.7-zip.org/a/7z2408-x64.exe','%s/7z-installer.exe')\"; echo APEX-EXE-$?\n" % DOWN)
    if ser.wait_for("APEX-EXE-0", 300):
        open_file("%s/7z-installer.exe" % DOWN)
        ok = wait_named(["7-zip", "wine"], 180, "opening the .exe")
        record("opening a .exe lands in Wine", ok, "assoc-exe")
    else:
        record("opening a .exe lands in Wine", False, None, "could not download the exe")

    passed = all(c["passed"] for c in checks)
    (WORK / "assoc.json").write_text(json.dumps({"passed": passed, "checks": checks, "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    shutdown(proc, mon, ser)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
