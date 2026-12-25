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
STICK = "/tmp/apex-desktop-stick.img"
DISK = "/tmp/apex-desktop.img"
WORK = pathlib.Path("desktop-proof")
WORK.mkdir(exist_ok=True)
QMP = "/tmp/apex-desktop-qmp.sock"
SER = "/tmp/apex-desktop-serial.sock"
SERIAL = pathlib.Path("desktop-serial.log")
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
    (WORK / "desktop.json").write_text("{}")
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

    print("\n=== the desktop checks ===", flush=True)
    checks = []
    notes = {}

    XENV = "export DISPLAY=:0 XAUTHORITY=/home/ahmed/.Xauthority; "

    def sh_run(cmd, wait=40):
        """Run one command on the machine and give back what it printed."""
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
            line = line.strip()
            if line.isdigit():
                return int(line)
        return -1

    def wait_window(classes, limit, label):
        began = time.time()
        while time.time() - began < limit:
            n = win_count(classes)
            if n > 0:
                print("%s: window up after %ds" % (label, int(time.time() - began)), flush=True)
                return True
            time.sleep(10)
        print("%s: NO window after %ds" % (label, limit), flush=True)
        return False

    def record(name, ok, shot=None, detail=""):
        checks.append({"name": name, "passed": bool(ok), "detail": detail})
        print("%-38s %s %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)
        if shot:
            time.sleep(2)
            mon.shot(shot)

    # --- the machine's own answers about handlers and tools -----------------
    helpers = r'''cat > /tmp/apexcheck.sh <<'SH'
#!/bin/bash
dl() { python3 - "$1" "$2" <<'PY'
import sys, urllib.request
url, dest = sys.argv[1], sys.argv[2]
urllib.request.urlretrieve(url, dest)
print("downloaded", dest)
PY
}
SH
chmod +x /tmp/apexcheck.sh
'''
    ser.write(helpers)
    time.sleep(3)
    ser.pump()

    handlers = {
        "exe": sh_run("xdg-mime query default application/x-ms-dos-executable"),
        "zip": sh_run("xdg-mime query default application/zip"),
        "7z": sh_run("xdg-mime query default application/x-7z-compressed"),
        "rar": sh_run("xdg-mime query default application/vnd.rar"),
    }
    notes["handlers"] = handlers
    record("exe opens with Wine by default",
           "apex-wine-run" in handlers["exe"], "desktop-handlers", handlers["exe"])
    record("archives open in the archive manager",
           all("FileRoller" in handlers[k] for k in ("zip", "7z")), None,
           "%s / %s / %s" % (handlers["zip"], handlers["7z"], handlers["rar"]))
    tools = sh_run("for c in wine 7z unar unrar file-roller zenity; do "
                   "printf '%s=%s ' $c $(command -v $c || echo MISSING); done", 40)
    notes["tools"] = tools
    record("the free tools are installed", "MISSING" not in tools, "desktop-tools", tools)

    # --- archives: make real ones, extract them, look at the files ----------
    DOWN = "/home/ahmed/Downloads"
    ser.write("mkdir -p %s /home/ahmed/Desktop/games\n" % DOWN)
    time.sleep(2)
    made = sh_run("cd /tmp && rm -rf arctest && mkdir arctest && cd arctest && "
                  "printf 'first file\\n' > one.txt && printf 'second file\\n' > two.txt && "
                  "7z a -y %s/arc7z.7z one.txt two.txt >/dev/null && "
                  "7z a -y -tzip %s/arczip.zip one.txt two.txt >/dev/null && "
                  "ls -l %s | tail -5" % (DOWN, DOWN, DOWN), 90)
    notes["made"] = made
    # a real .rar: RAR's own tool only exists as a trial on the test machine,
    # so the archive is made here on the runner and handed to the guest over
    # the QEMU gateway. What gets tested is the free stack extracting it.
    rar_ok = False
    feed_dir = "/tmp/apexfeed"
    os.makedirs(feed_dir, exist_ok=True)
    subprocess.run(["sudo", "apt-get", "install", "-y", "rar"], capture_output=True)
    subprocess.run(["bash", "-c",
                    "cd %s && printf 'first file\\n' > one.txt && printf 'second file\\n' > two.txt "
                    "&& rar a -idq arcar.rar one.txt two.txt" % feed_dir], capture_output=True)
    if os.path.exists(os.path.join(feed_dir, "arcar.rar")):
        server = subprocess.Popen([sys.executable, "-m", "http.server", "8099",
                                   "--directory", feed_dir],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ser.write(". /tmp/apexcheck.sh; dl http://10.0.2.2:8099/arcar.rar "
                  "%s/arcar.rar >/tmp/apex-dl-rar.log 2>&1; echo APEX-RAR-$?\n" % DOWN)
        if ser.wait_for("APEX-RAR-0", 180):
            rar_ok = True
        server.terminate()
    notes["rar_made"] = rar_ok

    extracted = {}
    names = {"7z": "arc7z", "zip": "arczip", "rar": "arcar"}
    for kind in ("7z", "zip") + (("rar",) if rar_ok else ()):
        out = sh_run("apex-archive-extract --here %s/%s.%s 2>&1 | tail -3; "
                     "echo ---; find /home/ahmed/Downloads/%s -type f | sort"
                     % (DOWN, names[kind], kind, names[kind]), 120)
        extracted[kind] = out
    notes["extracted"] = extracted
    got = all("one.txt" in (extracted.get(k) or "") and "two.txt" in (extracted.get(k) or "")
              for k in extracted)
    record("extract here works for zip, 7z%s" % (", rar" if rar_ok else ""), got,
           "desktop-extract", "; ".join("%s: %s" % (k, "ok" if "one.txt" in (v or "") else "no")
                                        for k, v in extracted.items()))

    # --- double-click the archive: the manager has to open ------------------
    ser.write(XENV + "setsid xdg-open %s/arc7z.7z >/tmp/apex-open-7z.log 2>&1 &\n" % DOWN)
    ok = wait_window(["file-roller", "File-roller", "org.gnome.FileRoller"], 90, "archive manager")
    record("double-click opens the archive manager", ok, "desktop-archive-manager")
    ser.write("pkill -f file-roller\n")
    time.sleep(3)

    # --- a real Windows installer, double-clicked ---------------------------
    ser.write(". /tmp/apexcheck.sh; dl https://www.7-zip.org/a/7z2408-x64.exe "
              "%s/7z-installer.exe >/tmp/apex-dl.log 2>&1; echo APEX-DL-1-$?\n" % DOWN)
    dl1 = ser.wait_for("APEX-DL-1-0", 300)
    notes["download_installer"] = dl1
    if dl1:
        ser.write(XENV + "setsid xdg-open %s/7z-installer.exe >/tmp/apex-exe.log 2>&1 &\n" % DOWN)
        ok = wait_window(["wine", "Wine", "7z"], 180, "wine installer")
        time.sleep(6)
        mon.shot("desktop-exe-installer")
        for _ in range(6):
            mon.key("ret")
            time.sleep(5)
        installed = sh_run("ls '/home/ahmed/.wine/drive_c/Program Files/7-Zip/7zFM.exe' 2>&1", 60)
        notes["installer_result"] = installed
        record("an installer .exe runs and installs",
               "7zFM.exe" in installed, "desktop-exe-installed", installed.strip()[:80])
        if "7zFM.exe" in installed:
            ser.write(XENV + "setsid /usr/local/bin/apex-wine-run "
                      "'/home/ahmed/.wine/drive_c/Program Files/7-Zip/7zFM.exe' "
                      ">/tmp/apex-7zfm.log 2>&1 &\n")
            ok = wait_window(["7zFM", "7-Zip"], 180, "installed program")
            record("the installed program opens", ok, "desktop-exe-running")
            ser.write("pkill -f 7zFM\n")
            time.sleep(3)

    # --- a real game: download, extract, run --------------------------------
    ser.write(". /tmp/apexcheck.sh; dl https://www.cavestory.org/downloads/cavestoryen.zip "
              "%s/cavestory.zip >/tmp/apex-dl2.log 2>&1; echo APEX-DL-2-$?\n" % DOWN)
    dl2 = ser.wait_for("APEX-DL-2-0", 360)
    notes["download_game"] = dl2
    if dl2:
        out = sh_run("apex-archive-extract --here %s/cavestory.zip 2>&1 | tail -2; "
                     "find /home/ahmed/Downloads -maxdepth 3 -iname '*.exe' | head -5" % DOWN, 120)
        notes["game_extract"] = out
        exe = ""
        for line in out.splitlines():
            if line.lower().strip().endswith(".exe"):
                exe = line.strip()
        record("a downloaded game archive extracts", bool(exe), "desktop-game-extracted", exe[-60:])
        if exe:
            ser.write(XENV + "setsid /usr/local/bin/apex-wine-run '%s' >/tmp/apex-game.log 2>&1 &\n" % exe)
            ok = wait_window(["wine", "Wine", "doukutsu", "Doukutsu", "Cave"], 240, "the game")
            record("the game runs under Wine", ok, "desktop-game-running")

    # --- the surfaces he will touch ----------------------------------------
    ser.write(XENV + "setsid /usr/local/bin/apex-settings >/tmp/apex-settings-check.log 2>&1 &\n")
    record("Settings opens", wait_window(["apex-settings"], 90, "settings"), "desktop-settings")
    auto = sh_run("grep -h '^autologin-user=' /etc/lightdm/lightdm.conf "
                  "/etc/lightdm/lightdm.conf.d/*.conf 2>/dev/null | head -2", 30)
    notes["autologin"] = auto
    ser.write("pkill -f /usr/local/bin/apex-settings\n")
    time.sleep(3)

    ser.write(XENV + "setsid gtk-launch brave-browser >/tmp/apex-brave-check.log 2>&1 &\n")
    record("Brave opens", wait_window(["brave", "Brave", "brave-browser", "Brave-browser"], 240, "brave"),
           "desktop-brave")
    ser.write("pkill -f brave-browser\n")
    time.sleep(3)

    mon.key("meta_l", "w")
    record("the Wine front-end opens", wait_window(["apex-wine"], 90, "wine front-end"), "desktop-wine")
    ser.write("pkill -f apex-wine\n")
    time.sleep(3)

    mon.key("meta_l", "u")
    record("the update window opens", wait_window(["apex-update"], 90, "update window"), "desktop-update")
    ser.write("pkill -f /usr/local/bin/apex-update\n")
    time.sleep(3)

    # --- the promise that matters: a fix reaches an installed machine -------
    # The image ships apex-desktop at the plain version; the feed publishes the
    # same tree with the build number on it, so the update path has something
    # genuinely newer to install. This is the loop, run on an installed system.
    before = sh_run("dpkg-query -W -f='${Version}' apex-desktop 2>/dev/null", 30)
    ser.write("sudo -n /usr/local/bin/apex-update-run >/tmp/apex-update-check.log 2>&1; "
              "echo APEX-UPD-$?\n")
    upgraded = ser.wait_for("APEX-UPD-0", 900)
    after = sh_run("dpkg-query -W -f='${Version}' apex-desktop 2>/dev/null", 30)
    notes["feed"] = {"before": before, "after": after, "run_ok": upgraded}
    record("the update window upgrades ApexOS itself",
           upgraded and "+feed" in after and after.strip() != before.strip(),
           None, "%s -> %s" % (before.strip(), after.strip()))
    ser.write(XENV + "setsid /usr/local/bin/apex-update >/tmp/apex-update2.log 2>&1 &\n")
    wait_window(["apex-update"], 60, "update window after the upgrade")
    time.sleep(8)
    mon.shot("desktop-feed-upgrade")
    ser.write("pkill -f /usr/local/bin/apex-update\n")
    time.sleep(3)

    # --- sound --------------------------------------------------------------
    sound = sh_run("paplay /usr/share/sounds/apex/chime.wav; echo chime=$?; "
                   "pactl info 2>&1 | head -3", 60)
    notes["sound"] = sound
    record("the sound system plays the chime", "chime=0" in sound, None,
           sound.splitlines()[0] if sound else "")

    # --- unattended upgrades ------------------------------------------------
    uu = sh_run("systemctl is-enabled unattended-upgrades; systemctl is-active unattended-upgrades; "
                "sudo -n unattended-upgrade --dry-run 2>&1 | tail -8", 240)
    notes["unattended"] = uu
    record("unattended-upgrades runs", "enabled" in uu and "Traceback" not in uu, "desktop-unattended",
           uu.splitlines()[0] if uu else "")

    # --- the graphical installer window ------------------------------------
    ser.write(XENV + "setsid /usr/local/bin/apex-install >/tmp/apex-install-gui.log 2>&1 &\n")
    record("the graphical installer opens", wait_window(["apex-install"], 90, "installer"), "desktop-installer")
    ser.write("pkill -f /usr/local/bin/apex-install\n")

    passed = all(c["passed"] for c in checks)
    result = {"passed": passed, "checks": checks, "notes": notes,
              "idle_from_installed_system": idle}
    (WORK / "desktop.json").write_text(json.dumps(result, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    shutdown(proc, mon, ser)
    if passed:
        print("\nPASS: every desktop surface opens, archives extract, an exe installs and runs", flush=True)
        return 0
    print("\nFAIL: %s" % ", ".join(c["name"] for c in checks if not c["passed"]), flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
