#!/usr/bin/env python3
"""APEX Settings: the one settings application, shaped like Windows 11 Settings.

A sidebar of sections on the left, a content pane on the right, dark and in the
APEX palette. Every value on every page is read from the running machine, and
the controls that can change something (display mode, volume, language) really
change it.

One process, no daemons: GTK3 through python3-gi, which the image already has.
"""
import os
import re
import socket
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

APP = "ApexOS Settings"
VERSION = "1.0"
BG = "#0b1018"
CARD = "#151c2b"
CARD_HI = "#1c2537"
FG = "#e9eef7"
FG_DIM = "#8b93a6"
ACCENT = "#2fbf71"

PSEUDO = {
    "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2",
    "securityfs", "pstore", "bpf", "debugfs", "tracefs", "configfs",
    "fusectl", "mqueue", "hugetlbfs", "efivarfs", "autofs", "binfmt_misc",
    "rpc_pipefs", "squashfs", "fuse.gvfsd-fuse", "fuse.portal",
}

CSS = """
window { background: %(bg)s; }
.side { background: %(bg)s; border-right: 1px solid #1c2537; }
.side-row { padding: 9px 14px; border-radius: 8px; color: %(fg)s; }
.side-row:hover { background: #161e2e; }
.side-on { background: #1d2739; }
.h1 { font-size: 21px; font-weight: 700; color: %(fg)s; }
.h2 { font-size: 13px; font-weight: 700; color: %(fg)s; }
.k { color: %(dim)s; font-size: 12px; }
.v { color: %(fg)s; font-size: 12px; }
.card { background: %(card)s; border-radius: 10px; }
.row { padding: 12px 16px; }
.sep { background: #1e2839; min-height: 1px; }
.bar trough { min-height: 7px; border-radius: 4px; background: #202b3d; }
.bar progress { min-height: 7px; border-radius: 4px; background: %(accent)s; }
button.flat2 { background-image: none; background-color: #1d2739; color: %(fg)s; border-radius: 8px; padding: 6px 14px; border: 1px solid #26334a; box-shadow: none; }
button.flat2:hover { background-image: none; background-color: #26334a; }
combobox button, button.combo { background-image: none; background-color: #1d2739; color: %(fg)s; border: 1px solid #26334a; border-radius: 8px; box-shadow: none; }
combobox button:hover { background-image: none; background-color: #26334a; }
cellview { color: %(fg)s; background-color: %(card)s; }
menu, menuitem { background-color: %(card)s; color: %(fg)s; }
label.chip { padding: 2px 8px; border-radius: 6px; background: #1d2739; color: %(fg)s; font-size: 11px; }
""" % {"bg": BG, "card": CARD, "fg": FG, "dim": FG_DIM, "accent": ACCENT}


# ---------------------------------------------------------------- machine facts
def run(cmd, timeout=4):
    try:
        p = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True,
                           text=True, timeout=timeout)
        return p.stdout.strip()
    except Exception:
        return ""


def read(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return default


def hostname():
    return socket.gethostname() or read("/etc/hostname") or "apex"


def cpu_model():
    for line in read("/proc/cpuinfo").splitlines():
        if line.lower().startswith("model name"):
            return line.split(":", 1)[1].strip()
    return "Unknown processor"


def meminfo():
    info = {}
    for line in read("/proc/meminfo").splitlines():
        parts = line.split(":")
        if len(parts) == 2:
            info[parts[0]] = int(parts[1].strip().split()[0])  # kB
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", info.get("MemFree", 0))
    return total, max(total - avail, 0)


def kernel():
    return os.uname().release


def apex_version():
    body = read("/etc/apex-release")
    if body:
        return body.splitlines()[0].strip()
    return "ApexOS %s" % VERSION


def gb(kb):
    return "%.1f GB" % (kb / 1024.0 / 1024.0)


def mounts():
    out = []
    seen = set()
    for line in read("/proc/mounts").splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mnt, fstype = parts[0], parts[1].replace("\\040", " "), parts[2]
        if fstype in PSEUDO or mnt.startswith("/run/live") or mnt.startswith("/sys"):
            continue
        if dev in ("none", "proc", "tmpfs"):
            continue
        if mnt in seen:
            continue
        seen.add(mnt)
        try:
            st = os.statvfs(mnt)
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
            used = total - st.f_bfree * st.f_frsize
            if total <= 0:
                continue
            out.append({"mount": mnt, "dev": dev, "fs": fstype,
                        "total": total, "free": free, "used": used})
        except OSError:
            continue
    out.sort(key=lambda d: (d["mount"] != "/", d["mount"]))
    return out


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (n, unit)
        n /= 1024.0


def display_info():
    d = Gdk.Display.get_default()
    mon = d.get_primary_monitor() or d.get_monitor(0)
    geo = mon.get_geometry()
    try:
        refresh = mon.get_refresh_rate() / 1000.0
    except Exception:
        refresh = 0.0
    scale = mon.get_scale_factor()
    return geo.width, geo.height, refresh, scale


def xrandr_refresh():
    """The current mode's refresh, for when Gdk will not report it."""
    for line in run(["xrandr"]).splitlines():
        if "*" in line and re.match(r"\s+\d+x\d+", line):
            m = re.search(r"([\d.]+)\*", line)
            if m:
                return float(m.group(1))
    return 0.0


def xrandr_outputs():
    """[(output, current mode, [modes])] from xrandr, connected outputs only."""
    text = run(["xrandr"])
    outs, cur = [], None
    for line in text.splitlines():
        if " connected" in line:
            name = line.split()[0]
            m = re.search(r"(\d+x\d+)\+", line)
            cur = {"name": name, "current": m.group(1) if m else "", "modes": []}
            outs.append(cur)
        elif cur is not None and re.match(r"\s+\d+x\d+", line):
            mode = line.split()[0]
            if mode not in cur["modes"]:
                cur["modes"].append(mode)
    return outs


def sound_state():
    info = run(["pactl", "info"])
    sink = ""
    for line in info.splitlines():
        if line.lower().startswith("default sink:"):
            sink = line.split(":", 1)[1].strip()
    desc = sink
    listing = run(["pactl", "list", "sinks"])
    name = None
    for line in listing.splitlines():
        s = line.strip()
        if s.startswith("Name:"):
            name = s.split(":", 1)[1].strip()
        elif s.startswith("Description:") and name == sink:
            desc = s.split(":", 1)[1].strip()
    vol, muted = 0, False
    v = run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
    m = re.search(r"(\d+)%", v)
    if m:
        vol = int(m.group(1))
    muted = "yes" in run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"]).lower()
    return desc or "No output device", vol, muted


def network_state():
    conn, dev, ip = "Not connected", "", ""
    active = run(["nmcli", "-t", "-f", "NAME,DEVICE,TYPE", "connection", "show", "--active"])
    for line in active.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[0] not in ("lo",):
            conn, dev = parts[0], parts[1]
            break
    if dev:
        for line in run(["ip", "-4", "-o", "addr", "show", "dev", dev]).splitlines():
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", line)
            if m:
                ip = m.group(1)
                break
    wifis = []
    listing = run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"], timeout=12)
    for line in listing.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[0].strip():
            sig = parts[1].strip()
            sec = parts[2].strip() if len(parts) > 2 else ""
            if parts[0] not in [w[0] for w in wifis]:
                wifis.append((parts[0], sig, sec))
    wifis.sort(key=lambda w: -int(w[1]) if w[1].isdigit() else 0)
    return conn, dev, ip, wifis[:10]


def current_lang():
    """The language this session actually runs in."""
    env = os.environ.get("LANG", "")
    if env:
        return env
    for path in (os.path.expanduser("~/.config/environment.d/10-apex-locale.conf"),
                 "/etc/default/locale"):
        m = re.search(r'^LANG=(\S+)', read(path), re.M)
        if m:
            return m.group(1)
    return "en_US.UTF-8"


# ---------------------------------------------------------------- widgets
def label(text, cls="v", xalign=0.0, wrap=False):
    lb = Gtk.Label(label=text, xalign=xalign)
    lb.get_style_context().add_class(cls)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_max_width_chars(60)
    return lb


def card():
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    box.get_style_context().add_class("card")
    return box


def row(key, value_widget, sub=None):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    box.get_style_context().add_class("row")
    line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    key_widget = key if isinstance(key, Gtk.Widget) else label(key, "k")
    line.pack_start(key_widget, False, False, 0)
    line.pack_end(value_widget, False, False, 0)
    box.pack_start(line, False, False, 0)
    if sub:
        box.pack_start(label(sub, "k"), False, False, 0)
    return box


def separator():
    s = Gtk.Box()
    s.get_style_context().add_class("sep")
    return s


def page(title):
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    outer.set_margin_top(22)
    outer.set_margin_bottom(22)
    outer.set_margin_start(26)
    outer.set_margin_end(26)
    outer.pack_start(label(title, "h1"), False, False, 0)
    return outer


def scrolled(child):
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sw.add(child)
    return sw


# ---------------------------------------------------------------- pages
def page_system():
    total, used = meminfo()
    p = page("System")
    c = card()
    c.pack_start(row(label("Device name"), label(hostname(), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Processor"), label(cpu_model(), "v", 1.0, True)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Installed memory"), label("%s (%s in use)" % (gb(total), gb(used)), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Kernel"), label(kernel(), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("ApexOS version"), label(apex_version(), "v", 1.0)), False, False, 0)
    p.pack_start(c, False, False, 0)
    return scrolled(p)


def page_storage():
    p = page("Storage")
    for m in mounts():
        c = card()
        pct = (m["used"] / float(m["total"])) * 100.0
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        head.pack_start(label(m["mount"] if m["mount"] != "/" else "Local disk (/)", "h2"), False, False, 0)
        head.pack_end(label("%.0f%% used" % pct, "k", 1.0), False, False, 0)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.get_style_context().add_class("row")
        body.pack_start(head, False, False, 0)
        bar = Gtk.ProgressBar()
        bar.get_style_context().add_class("bar")
        bar.set_fraction(min(m["used"] / float(m["total"]), 1.0))
        body.pack_start(bar, False, False, 0)
        body.pack_start(label("%s free of %s  -  %s on %s" % (human(m["free"]), human(m["total"]), m["fs"], m["dev"]), "k"), False, False, 0)
        c.pack_start(body, False, False, 0)
        p.pack_start(c, False, False, 0)
    if not mounts():
        p.pack_start(label("No mounted filesystems were readable.", "k"), False, False, 0)
    return scrolled(p)


def page_display():
    w, h, refresh, scale = display_info()
    if not refresh:
        refresh = xrandr_refresh()
    p = page("Display")
    c = card()
    c.pack_start(row(label("Resolution"), label("%d x %d" % (w, h), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Refresh rate"), label(("%.0f Hz" % refresh) if refresh else "Not reported", "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Scale"), label("%dx" % scale, "v", 1.0)), False, False, 0)
    p.pack_start(c, False, False, 0)

    outs = xrandr_outputs()
    for out in outs:
        c2 = card()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.get_style_context().add_class("row")
        box.pack_start(label(out["name"], "v"), False, False, 0)
        combo = Gtk.ComboBoxText()
        for mode in out["modes"]:
            combo.append_text(mode)
        if out["current"] in out["modes"]:
            combo.set_active(out["modes"].index(out["current"]))
        box.pack_end(combo, False, False, 0)
        c2.pack_start(box, False, False, 0)

        def apply_mode(_btn, name=out["name"], cb=combo):
            mode = cb.get_active_text()
            if mode:
                run(["xrandr", "--output", name, "--mode", mode], timeout=8)

        btn = Gtk.Button(label="Apply")
        btn.get_style_context().add_class("flat2")
        btn.connect("clicked", apply_mode)
        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        foot.get_style_context().add_class("row")
        foot.pack_end(btn, False, False, 0)
        c2.pack_start(foot, False, False, 0)
        p.pack_start(c2, False, False, 0)
    if not outs:
        p.pack_start(label("No display outputs were reported.", "k"), False, False, 0)
    return scrolled(p)


def page_sound():
    desc, vol, muted = sound_state()
    p = page("Sound")
    c = card()
    c.pack_start(row(label("Output"), label(desc, "v", 1.0, True)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Muted"), label("Yes" if muted else "No", "v", 1.0)), False, False, 0)
    p.pack_start(c, False, False, 0)

    c2 = card()
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    body.get_style_context().add_class("row")
    body.pack_start(label("Volume  %d%%" % vol, "h2"), False, False, 0)
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 120, 5)
    scale.set_value(vol)
    scale.set_draw_value(False)
    body.pack_start(scale, False, False, 0)

    def on_volume(_s):
        run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "%d%%" % int(_s.get_value())])

    scale.connect("value-changed", on_volume)

    mute = Gtk.Button(label="Unmute" if muted else "Mute")
    mute.get_style_context().add_class("flat2")

    def on_mute(_b):
        run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
        _b.set_label("Unmute" if _b.get_label() == "Mute" else "Mute")

    mute.connect("clicked", on_mute)
    foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    foot.pack_end(mute, False, False, 0)
    body.pack_start(foot, False, False, 0)
    c2.pack_start(body, False, False, 0)
    p.pack_start(c2, False, False, 0)
    return scrolled(p)


def page_network():
    conn, dev, ip, wifis = network_state()
    p = page("Network")
    c = card()
    c.pack_start(row(label("Connection"), label(conn, "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Interface"), label(dev or "None", "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("IPv4 address"), label(ip or "None", "v", 1.0)), False, False, 0)
    p.pack_start(c, False, False, 0)

    p.pack_start(label("Wi-Fi networks in range", "h2"), False, False, 0)
    c2 = card()
    if wifis:
        for i, (ssid, sig, sec) in enumerate(wifis):
            if i:
                c2.pack_start(separator(), False, False, 0)
            c2.pack_start(row(label(ssid, "v"), label("%s%%  %s" % (sig, sec or "open"), "k", 1.0)), False, False, 0)
    else:
        c2.pack_start(row(label("No networks found", "k"), label("", "k", 1.0)), False, False, 0)
    p.pack_start(c2, False, False, 0)
    return scrolled(p)


def write_locale(lang):
    d = os.path.expanduser("~/.config/environment.d")
    os.makedirs(d, exist_ok=True)
    lang_full = "ar_EG.UTF-8" if lang == "ar" else "en_US.UTF-8"
    other = "en_US.UTF-8" if lang == "ar" else "ar_EG.UTF-8"
    body = "LANG=%s\nLANGUAGE=%s:%s\nLC_MESSAGES=%s\n" % (
        lang_full, lang_full, other, lang_full)
    with open(os.path.join(d, "10-apex-locale.conf"), "w", encoding="utf-8") as fh:
        fh.write(body)


def page_language():
    cur = "ar" if current_lang().startswith("ar") else "en"
    p = page("Language")
    c = card()
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    body.get_style_context().add_class("row")
    body.pack_start(label("Display language", "h2"), False, False, 0)

    g = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
    first = Gtk.RadioButton.new_with_label_from_widget(None, "English")
    second = Gtk.RadioButton.new_with_label_from_widget(first, "العربية")
    if cur == "ar":
        second.set_active(True)
    g.pack_start(first, False, False, 0)
    g.pack_start(second, False, False, 0)
    body.pack_start(g, False, False, 0)
    body.pack_start(label("ApexOS starts in English. Switching to Arabic changes the "
                          "desktop language and signs you out to apply it; the عربي chip "
                          "in the bar does the same.", "k", 0.0, True), False, False, 0)

    btn = Gtk.Button(label="Apply and sign out")
    btn.get_style_context().add_class("flat2")

    def on_apply(_b):
        write_locale("ar" if second.get_active() else "en")
        subprocess.Popen(["xfce4-session-logout", "--logout"], start_new_session=True)

    btn.connect("clicked", on_apply)
    foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    foot.pack_end(btn, False, False, 0)
    body.pack_start(foot, False, False, 0)
    c.pack_start(body, False, False, 0)
    p.pack_start(c, False, False, 0)
    return scrolled(p)


def page_about():
    total, used = meminfo()
    p = page("About")
    c = card()
    body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
    body.get_style_context().add_class("row")
    mark = Gtk.Image()
    for path in ("/usr/share/icons/hicolor/256x256/apps/apex-apex.png",
                 "/usr/share/plymouth/themes/apex/mark.png"):
        if os.path.exists(path):
            mark.set_from_file(path)
            mark.set_pixel_size(84)
            break
    body.pack_start(mark, False, False, 0)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    text.pack_start(label("ApexOS", "h1"), False, False, 0)
    text.pack_start(label(apex_version(), "k"), False, False, 0)
    text.pack_start(label("Linux %s" % kernel(), "k"), False, False, 0)
    body.pack_start(text, False, False, 0)
    c.pack_start(body, False, False, 0)
    p.pack_start(c, False, False, 0)

    c2 = card()
    c2.pack_start(row(label("Processor"), label(cpu_model(), "v", 1.0, True)), False, False, 0)
    c2.pack_start(separator(), False, False, 0)
    c2.pack_start(row(label("Memory"), label("%s of %s in use" % (gb(used), gb(total)), "v", 1.0)), False, False, 0)
    c2.pack_start(separator(), False, False, 0)
    disks = mounts()
    if disks:
        d = disks[0]
        c2.pack_start(row(label("Storage"),
                          label("%s free of %s" % (human(d["free"]), human(d["total"])), "v", 1.0)), False, False, 0)
        c2.pack_start(separator(), False, False, 0)
    c2.pack_start(row(label("Device name"), label(hostname(), "v", 1.0)), False, False, 0)
    p.pack_start(c2, False, False, 0)
    return scrolled(p)


WALL_DIR = "/usr/share/backgrounds/apex"
WALL_EXT = (".png", ".jpg", ".jpeg", ".webp")


def wallpapers():
    out = []
    try:
        for name in sorted(os.listdir(WALL_DIR)):
            if name.lower().endswith(WALL_EXT):
                out.append(os.path.join(WALL_DIR, name))
    except OSError:
        pass
    return out


def current_wallpaper():
    listing = run(["xfconf-query", "-c", "xfdesktop", "-p", "/backdrop/screen0", "-l"])
    for line in listing.splitlines():
        if line.endswith("image-path"):
            value = run(["xfconf-query", "-c", "xfdesktop", "-p", line])
            if value:
                return value
    return ""


def set_wallpaper(path):
    """Every monitor the session knows about, zoomed so it fills without stretching."""
    listing = run(["xfconf-query", "-c", "xfdesktop", "-p", "/backdrop/screen0", "-l"])
    paths = [l for l in listing.splitlines() if l.endswith("image-path")]
    for mon in ("monitor0", "monitorVirtual-1", "monitorVirtual0", "monitorLVDS-1"):
        key = "/backdrop/screen0/%s/image-path" % mon
        if key not in paths:
            run(["xfconf-query", "-c", "xfdesktop", "-p", key, "-s", path, "--create", "-t", "string"])
            run(["xfconf-query", "-c", "xfdesktop", "-p", "/backdrop/screen0/%s/image-style" % mon,
                 "-s", "5", "--create", "-t", "int"])
    for key in paths:
        run(["xfconf-query", "-c", "xfdesktop", "-p", key, "-s", path])
        mon = key.rsplit("/", 1)[0]
        run(["xfconf-query", "-c", "xfdesktop", "-p", mon + "/image-style", "-s", "5", "--create", "-t", "int"])
    run(["xfdesktop", "--reload"])


def page_personalization():
    p = page("Personalization")
    p.pack_start(label("Wallpaper", "h2"), False, False, 0)

    thumbs = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    thumbs.set_homogeneous(False)
    chosen = {"path": current_wallpaper()}

    def mark(active_path):
        for box, path in cards:
            ctx = box.get_style_context()
            if path == active_path:
                ctx.add_class("side-on")
            else:
                ctx.remove_class("side-on")

    def choose(path):
        chosen["path"] = path
        set_wallpaper(path)
        mark(path)

    cards = []
    for path in wallpapers():
        card_box = Gtk.EventBox()
        card_box.get_style_context().add_class("card")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_border_width(8)
        img = Gtk.Image()
        try:
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 220, 124, False)
            img.set_from_pixbuf(pix)
        except Exception:
            img.set_from_icon_name("image-missing", Gtk.IconSize.DIALOG)
        inner.pack_start(img, False, False, 0)
        name = os.path.basename(path)
        inner.pack_start(label(name, "k"), False, False, 0)
        card_box.add(inner)
        card_box.connect("button-release-event", lambda _w, _e, pth=path: choose(pth))
        thumbs.pack_start(card_box, False, False, 0)
        cards.append((card_box, path))

    if not wallpapers():
        thumbs.pack_start(label("No wallpapers found in " + WALL_DIR, "k"), False, False, 0)
    p.pack_start(thumbs, False, False, 0)

    rowbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    rowbox.get_style_context().add_class("row")
    pick = Gtk.Button(label="Choose a picture...")
    pick.get_style_context().add_class("flat2")

    def on_pick(_b):
        dlg = Gtk.FileChooserDialog(title="Choose a wallpaper", transient_for=None,
                                    action=Gtk.FileChooserAction.OPEN)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                        Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        filt = Gtk.FileFilter()
        filt.set_name("Pictures")
        for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
            filt.add_pattern(ext)
        dlg.add_filter(filt)
        dlg.set_current_folder(os.path.expanduser("~/Pictures") if os.path.isdir(os.path.expanduser("~/Pictures")) else os.path.expanduser("~"))
        if dlg.run() == Gtk.ResponseType.OK:
            choose(dlg.get_filename())
        dlg.destroy()

    pick.connect("clicked", on_pick)
    rowbox.pack_start(label("Use one of your own pictures", "k"), False, False, 0)
    rowbox.pack_end(pick, False, False, 0)
    holder = card()
    holder.pack_start(rowbox, False, False, 0)
    p.pack_start(holder, False, False, 0)
    p.pack_start(label("Pictures are zoomed to fill the screen, so they are cropped to fit "
                       "rather than stretched.", "k", 0.0, True), False, False, 0)

    if cards:
        mark(chosen["path"])
    return scrolled(p)


def autologin_user():
    body = read("/etc/lightdm/lightdm.conf.d/50-apex.conf")
    m = re.search(r'^autologin-user=(\S+)', body, re.M)
    return m.group(1) if m else ""


def page_login():
    p = page("Login")
    current = autologin_user()
    c = card()
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    body.get_style_context().add_class("row")
    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
    head.pack_start(label("Sign in automatically", "h2"), False, False, 0)
    switch = Gtk.Switch()
    switch.set_active(bool(current))
    head.pack_end(switch, False, False, 0)
    body.pack_start(head, False, False, 0)
    body.pack_start(label("On: the computer goes straight to the desktop as %s. "
                          "Off: it asks for the password at startup."
                          % (current or "your account"), "k", 0.0, True), False, False, 0)

    def on_toggle(_sw, _state):
        want = "on" if _sw.get_active() else "off"
        subprocess.Popen(["sudo", "-n", "/usr/local/bin/apex-autologin", want], start_new_session=True)

    switch.connect("state-set", on_toggle)
    c.pack_start(body, False, False, 0)
    p.pack_start(c, False, False, 0)
    p.pack_start(label("Changing this takes effect the next time the computer starts.", "k", 0.0, True), False, False, 0)
    return scrolled(p)


def page_updates():
    p = page("Updates")
    c = card()
    c.pack_start(row(label("ApexOS version"), label(apex_version(), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    c.pack_start(row(label("Kernel"), label(kernel(), "v", 1.0)), False, False, 0)
    c.pack_start(separator(), False, False, 0)
    last = read("/var/log/apex-last-update")
    c.pack_start(row(label("Last update"), label(last or "Never checked here", "v", 1.0)), False, False, 0)
    p.pack_start(c, False, False, 0)

    c2 = card()
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    body.get_style_context().add_class("row")
    body.pack_start(label("Security updates install themselves in the background.", "h2"), False, False, 0)
    body.pack_start(label("ApexOS uses the Debian security archive. You can check for and "
                          "install updates now instead of waiting.", "k", 0.0, True), False, False, 0)
    btn = Gtk.Button(label="Check for updates")
    btn.get_style_context().add_class("flat2")

    def on_check(_b):
        if os.path.exists("/usr/local/bin/apex-update"):
            subprocess.Popen(["sudo", "-n", "/usr/local/bin/apex-update"], start_new_session=True)

    btn.connect("clicked", on_check)
    foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
    foot.pack_end(btn, False, False, 0)
    body.pack_start(foot, False, False, 0)
    c2.pack_start(body, False, False, 0)
    p.pack_start(c2, False, False, 0)
    return scrolled(p)


SECTIONS = [
    ("System", "computer", page_system),
    ("Personalization", "preferences-desktop-wallpaper", page_personalization),
    ("Storage", "drive-harddisk", page_storage),
    ("Display", "video-display", page_display),
    ("Sound", "audio-volume-high", page_sound),
    ("Network", "network-wireless", page_network),
    ("Login", "system-users", page_login),
    ("Updates", "system-software-update", page_updates),
    ("Language", "preferences-desktop-locale", page_language),
    ("About", "help-about", page_about),
]


def main():
    GLib.set_prgname("apex-settings")
    GLib.set_application_name(APP)

    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    win = Gtk.Window(title="Settings")
    win.set_default_size(940, 640)
    geo = Gdk.Geometry()
    geo.min_width, geo.min_height = 760, 520
    geo.max_width, geo.max_height = 1000, 760
    win.set_geometry_hints(None, geo, Gdk.WindowHints.MIN_SIZE | Gdk.WindowHints.MAX_SIZE)
    win.set_position(Gtk.WindowPosition.CENTER)
    win.connect("destroy", Gtk.main_quit)

    root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    win.add(root)

    side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    side.get_style_context().add_class("side")
    side.set_size_request(210, -1)
    side.set_margin_top(18)
    side.set_margin_bottom(18)
    side.set_margin_start(10)
    side.set_margin_end(10)

    head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    head.set_margin_bottom(10)
    head.set_margin_start(8)
    mark = Gtk.Image()
    if os.path.exists("/usr/share/icons/hicolor/256x256/apps/apex-apex.png"):
        mark.set_from_file("/usr/share/icons/hicolor/256x256/apps/apex-apex.png")
        mark.set_pixel_size(22)
        head.pack_start(mark, False, False, 0)
    head.pack_start(label("Settings", "h2"), False, False, 0)
    side.pack_start(head, False, False, 0)

    stack = Gtk.Stack()
    stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
    stack.set_transition_duration(120)
    root.pack_start(side, False, False, 0)
    root.pack_start(stack, True, True, 0)

    buttons = []

    def select(i):
        stack.set_visible_child_name(str(i))
        for j, b in enumerate(buttons):
            ctx = b.get_style_context()
            if j == i:
                ctx.add_class("side-on")
            else:
                ctx.remove_class("side-on")

    for i, (name, icon, builder) in enumerate(SECTIONS):
        b = Gtk.Button()
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.get_style_context().add_class("side-row")
        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.LARGE_TOOLBAR)
        img.set_pixel_size(18)
        inner.pack_start(img, False, False, 0)
        inner.pack_start(label(name, "v"), False, False, 0)
        b.add(inner)
        b.connect("clicked", lambda _w, idx=i: select(idx))
        side.pack_start(b, False, False, 0)
        buttons.append(b)

        try:
            stack.add_named(builder(), str(i))
        except Exception as exc:  # a broken section must not take the app down
            box = page(name)
            box.pack_start(label("This section could not read the machine: %s" % exc, "k", 0.0, True), False, False, 0)
            stack.add_named(scrolled(box), str(i))

    select(0)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
