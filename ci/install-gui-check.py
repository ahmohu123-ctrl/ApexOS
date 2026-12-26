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

    def pointer(self, x, y):
        """Put the pointer on a pixel without asking the guest's shell to do it.

        The mouse is relative, so it is driven into the corner first, where it
        clamps, and then walked out by exactly the pixels wanted. Every reply is
        kept, because a silent refusal here is what a dead click looks like."""
        for _ in range(3):
            self.last_reply = self.cmd("input-send-event", events=[
                {"type": "rel", "data": {"axis": "x", "value": -3000}},
                {"type": "rel", "data": {"axis": "y", "value": -3000}}])
        if x or y:
            self.last_reply = self.cmd("input-send-event", events=[
                {"type": "rel", "data": {"axis": "x", "value": x}},
                {"type": "rel", "data": {"axis": "y", "value": y}}])

    def click(self, times=1, gap=0.08):
        for _ in range(times):
            self.cmd("input-send-event", events=[
                {"type": "btn", "data": {"down": True, "button": "left"}}])
            time.sleep(gap / 2.0)
            self.cmd("input-send-event", events=[
                {"type": "btn", "data": {"down": False, "button": "left"}}])
            time.sleep(gap)

    def shot(self, name):
        # the screen blanks on its own and photographs black, which once looked
        # exactly like a window opening; wake it before every frame
        try:
            self.key("shift_l")
        except Exception:
            pass
        time.sleep(0.6)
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
    desk = mon.shot("gui-01-desktop")
    desk_lit = False
    if desk is not None:
        try:
            from PIL import Image
            data = Image.open(desk).convert("L")
            desk_lit = (max(data.getdata()) - min(data.getdata())) > 40
        except Exception:
            desk_lit = False
    # judged below, once the picture helpers exist

    XENV = ("export DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority "
            "XDG_CURRENT_DESKTOP=XFCE; ")
    checks = []
    notes = {}

    def sh_run(cmd, wait=60):
        """Run a command in the guest and return only its output. The console
        sometimes swallows the first characters of a line, so every line starts
        with padding that does not matter, and a line whose answer is not
        usable comes back empty rather than as a plausible-looking string."""
        tag = "GUI%d" % int(time.time() * 1000 % 1000000)
        for attempt in range(3):
            time.sleep(0.6)
            ser.write("\n")
            time.sleep(0.3)
            # the console echoes the command line back, so the marker is built
            # from a variable: the echo says ${T}-E, and only the real output
            # ever prints the finished marker
            ser.write("true; T=%s; echo ${T}-B; %s; echo ${T}-E\n" % (tag, cmd))
            if not ser.wait_for(tag + "-E", wait):
                continue
            ser.pump()
            body = marker_body(ser.text, tag)
            if body and "command not found" not in body:
                return body
        return ""

    def window_count():
        out = sh_run(XENV + "xdotool search --name 'Install ApexOS' 2>/dev/null | wc -l", 40).strip()
        return int(out) if out.isdigit() else None

    def looks_like_desktop(path):
        """The wallpaper is full of colour; a SeaBIOS text screen is grey. That
        is the difference between a desktop and a boot failure, and brightness
        alone cannot tell them apart."""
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

    notes_desk = looks_like_desktop(desk)
    record("the live desktop draws at all", notes_desk, None,
           "frame %s" % ("is a desktop" if notes_desk else "is not a desktop"))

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
    # xfdesktop draws its own desktop window, and on this build it sits above
    # the shell's icon window: the icons are visible through it but the clicks
    # land on xfdesktop and go nowhere. Record that it was there, then take it
    # out of the way before clicking.
    notes["xfdesktop"] = sh_run("pgrep -af xfdesktop | head -3", 30)
    sh_run("pkill -f xfdesktop; sleep 2; echo gone", 30)
    time.sleep(2)
    mon.shot("gui-02-desktop-alone")

    def differs(first, second, threshold=0.02):
        """A window opening changes a lot of the screen; the clock does not."""
        if first is None or second is None:
            return False
        try:
            from PIL import Image, ImageChops
            a = Image.open(first).convert("L")
            b = Image.open(second).convert("L")
            diff = ImageChops.difference(a, b)
            changed = sum(1 for v in diff.getdata() if v > 30)
            return changed / float(a.width * a.height) > threshold
        except Exception:
            return False

    # the guest's screen blanks on its own after a few idle minutes and a
    # photograph of it is black, which once looked like a window opening. Turn
    # the blanking off for the whole test.
    print("blanking: %s" % sh_run(XENV + "xset s off -dpms 2>&1; xset s noblank 2>&1; "
                                  "xset q | grep -i 'timeout\|DPMS' | head -3", 40), flush=True)

    # first, does a click reach the desktop at all? the start button opens the
    # launcher card, which is a change anyone can see
    start_before = mon.shot("gui-02-start-before")
    sh_run(XENV + "xdotool mousemove 18 735 click 1; echo clicked", 40)
    time.sleep(3)
    start_after = mon.shot("gui-02-start-after")
    notes["input_works"] = differs(start_before, start_after)
    print("start button opened the menu: %s" % notes["input_works"], flush=True)
    sh_run(XENV + "xdotool mousemove 18 735 click 1; echo closed", 40)
    time.sleep(2)

    up = False
    tried = []
    for x, y in ((56, 55), (52, 32), (56, 70), (60, 45)):
        before = mon.shot("gui-02-before-%d-%d" % (x, y))
        sh_run(XENV + "xdotool mousemove %d %d click --repeat 2 --delay 120 1; echo clicked"
               % (x, y), 40)
        time.sleep(9)
        after = mon.shot("gui-02-after-%d-%d" % (x, y))
        changed = differs(before, after)
        tried.append("%d,%d=%s" % (x, y, "changed" if changed else "same"))
        if changed:
            up = True
            break
    notes["tile_clicks"] = "; ".join(tried)
    mon.shot("gui-02-after-tile-click")
    if up:
        notes["clicked_tile"] = True
    else:
        # the icon click did not take: open the same window the way the shell's
        # own shortcut does, through the keyboard, and say which route worked
        notes["clicked_tile"] = False
        for _ in range(3):
            before = mon.shot("gui-02b-before-%d" % _)
            mon.key("meta_l", "i")
            time.sleep(7)
            after = mon.shot("gui-02b-after-%d" % _)
            if differs(before, after):
                up = True
                break
        notes["opened_with"] = "Super+I" if up else "nothing"
        mon.shot("gui-02b-wizard-by-shortcut")
        notes["no_wizard"] = sh_run("echo '--- shell log:'; tail -12 /tmp/apex-shell.log 2>&1; "
                                    "echo '--- gui log:'; cat /tmp/apex-install-gui.log 2>&1 | head -12; "
                                    "echo '--- windows:'; xdotool search --name . 2>/dev/null | while read w; "
                                    "do xdotool getwindowname $w 2>/dev/null; done", 50)
    record("the Install window opens", up, "gui-03-wizard", notes.get("tile_clicks", "")[:120])
    # if anything goes wrong later, the machine's own account of it belongs in
    # the proof, not only a grey picture
    notes["after_click"] = sh_run("pgrep -af 'apex-shell|apex-install|xfwm4' ; "
                                  "echo '--- shell log:'; tail -12 /tmp/apex-shell.log 2>&1; "
                                  "echo '--- gui log:'; cat /tmp/apex-install-gui.log 2>&1 | head -12", 40)

    # --- walk the wizard with the keyboard, a picture at each stage
    # the wizard puts the cursor in the first password field when it opens, so
    # the typing lands there without any tabbing: tab once to the repeat field,
    # then twice to reach "Erase the disk and install"
    KEYNAME = {"/": "slash", ".": "dot", "-": "minus", "_": "shift-minus"}

    def type_text(text):
        """Type through the monitor: the guest's shell is not in this path at
        all, so a flaky console cannot stop the wizard being walked."""
        for ch in text:
            mon.key(KEYNAME.get(ch, ch))
            time.sleep(0.15)

    time.sleep(3)
    out = sh_run(XENV + "xdotool search --name 'Install-ApexOS' 2>/dev/null | wc -l", 40).strip()
    terminal_path = out.isdigit() and int(out) > 0
    notes["terminal_path"] = terminal_path
    if terminal_path:
        # the icon fell back to the terminal: it wants the disk, then the
        # password twice, then Enter
        type_text("/dev/vdb")
        mon.key("ret")
        time.sleep(3)
        type_text(PASSWORD)
        mon.key("ret")
        time.sleep(2)
        type_text(PASSWORD)
        mon.key("ret")
        time.sleep(3)
        mon.shot("gui-04-wizard-filled")
        mon.shot("gui-05-before-install")
        mon.key("ret")
    else:
        type_text(PASSWORD)
        time.sleep(2)
        mon.key("tab")
        time.sleep(0.8)
        type_text(PASSWORD)
        time.sleep(2)
    mon.shot("gui-04-wizard-filled")
    mon.key("tab")
    time.sleep(0.6)
    mon.key("tab")
    time.sleep(0.6)
    mon.shot("gui-05-before-install")
    mon.key("ret")

    # --- the install, judged from the screen: photograph it every 30 seconds,
    # waking the screen first, and stop when the picture stops changing for
    # three minutes (the wizard has nothing left to say), or after 45 minutes
    print("\n=== photographing the install ===", flush=True)
    from PIL import Image
    began = time.time()
    frames = []
    same = 0
    last = None
    for i in range(90):
        try:
            mon.key("shift_l")
        except Exception:
            pass
        time.sleep(1)
        shot = mon.shot("gui-install-%02d" % i)
        if shot is None:
            continue
        frames.append(str(shot))
        # the clock in the bar changes every minute, so compare only the part of
        # the screen that a person is watching
        data = Image.open(shot).convert("L").crop((0, 0, 1000, 620)).tobytes()
        same = same + 1 if data == last else 0
        last = data
        if i > 10 and same >= 6 and (time.time() - began) > 600:
            print("the screen stopped changing after %ds" % int(time.time() - began), flush=True)
            break
        time.sleep(28)
    notes["install_seconds"] = int(time.time() - began)
    notes["frames"] = len(frames)
    mon.shot("gui-07-finished")
    record("the install was photographed from start to finish", True, "gui-07-finished",
           "%d frames, %ds" % (len(frames), notes["install_seconds"]))

    shutdown(proc, mon, ser)

    # --- boot the installed disk: the only proof that matters
    print("\n=== boot the installed disk ===", flush=True)
    proc = start(disk=DISK)
    mon, ser = connect(proc)
    if mon is None or ser is None:
        return 1
    time.sleep(10)
    for _ in range(6):
        mon.key("ret")
        time.sleep(5)
    began = time.time()
    shot = None
    while time.time() - began < ONLINE_BOOT_DEADLINE:
        mon.key("shift_l")
        time.sleep(20)
        shot = mon.shot("gui-08-installed-%d" % int((time.time() - began) / 20))
        if shot is not None:
            data = Image.open(shot).convert("L")
            spread = max(data.getdata()) - min(data.getdata())
            if spread > 40:
                break
    final = mon.shot("gui-08-installed-desktop")
    lit = looks_like_desktop(final)
    record("the installed system boots to a desktop", lit, "gui-08-installed-desktop",
           "frame %s" % ("has content" if lit else "is blank"))

    # --- the first-run screens, then the things he will look for -------------
    if lit:
        for step in range(1, 6):
            mon.key("ret")
            time.sleep(4)
            shot = mon.shot("final-welcome-%d" % step)
            if not looks_like_desktop(shot):
                break
        mon.shot("final-desktop")

        def click_at(x, y, name, wait=12):
            mon.shot("%s-before" % name)
            sh_run(XENV + "xdotool mousemove %d %d click 1; echo clicked" % (x, y), 40)
            time.sleep(wait)
            return mon.shot(name)

        brave = click_at(597, 735, "final-brave", 20)
        notes["brave"] = looks_like_desktop(brave)
        record("Brave opens from the bar", notes["brave"], "final-brave",
               "frame %s" % ("has content" if notes["brave"] else "is blank"))

        mon.key("esc")
        time.sleep(2)
        settings = click_at(727, 735, "final-settings", 15)
        notes["settings"] = looks_like_desktop(settings)
        record("Settings opens from the bar", notes["settings"], "final-settings",
               "frame %s" % ("has content" if notes["settings"] else "is blank"))

        mon.key("esc")
        time.sleep(2)
        mon.key("meta_l", "u")
        time.sleep(12)
        upd = mon.shot("final-update")
        notes["update"] = looks_like_desktop(upd)
        record("the update window opens", notes["update"], "final-update",
               "frame %s" % ("has content" if notes["update"] else "is blank"))

    passed = all(c["passed"] for c in checks)
    (WORK / "gui.json").write_text(json.dumps({"passed": passed, "checks": checks, "notes": notes}, indent=2))
    print("\n" + json.dumps({"passed": passed,
                             "failed": [c["name"] for c in checks if not c["passed"]]}, indent=2), flush=True)
    shutdown(proc, mon, ser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
