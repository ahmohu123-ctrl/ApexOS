#!/usr/bin/env python3
"""APEX desktop shell: the launcher card, the bottom bar and the status cluster.

Geometry is taken from the design target at 1344x756 and scaled by the screen
width, so the desktop matches the target at that resolution and keeps its
proportions everywhere else.

Only the browser is installed; every other tile is drawn dimmed and does nothing.
"""
import os
import re
import subprocess
import sys
import time
import traceback

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

REF_W, REF_H = 1344.0, 756.0

FG = "#e9eef7"
FG_DIM = "#8b93a6"
ACCENT = "#2fbf71"

# (label, icon, command): only what is really installed. The icon names are the
# applications' own, so the tiles show their real artwork from the icon theme.
PINS = [
    ("Brave", "brave-browser", "brave-browser", "[Bb]rave"),
    ("Files", "system-file-manager", "thunar", "Thunar"),
    ("Terminal", "utilities-terminal", "xfce4-terminal", "[Xx]fce4-terminal"),
    ("Settings", "preferences-system", "apex-settings", "[Aa]pex-settings"),
    ("Install", "drive-harddisk", "calamares", "[Cc]alamares"),
]

# the dock: the APEX mark first, then the same four
DOCK = [
    ("apex-apex", None, None),
    ("brave-browser", "brave-browser", "[Bb]rave"),
    ("system-file-manager", "thunar", "Thunar"),
    ("utilities-terminal", "xfce4-terminal", "[Xx]fce4-terminal"),
    ("preferences-system", "apex-settings", "[Aa]pex-settings"),
]

ARABIC_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
ARABIC_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
                 "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def installed(cmd):
    return subprocess.run(["sh", "-c", "command -v %s >/dev/null 2>&1" % cmd]).returncode == 0


def system_facts():
    """(label, value) pairs read from this machine."""
    facts = []
    try:
        info = {}
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    info[parts[0]] = int(parts[1].strip().split()[0])
        total = info.get("MemTotal", 0) / 1048576.0
        avail = info.get("MemAvailable", info.get("MemFree", 0)) / 1048576.0
        facts.append(("Memory", "%.1f GB free of %.1f GB" % (avail, total)))
    except OSError:
        pass
    try:
        st = os.statvfs("/")
        free = st.f_bavail * st.f_frsize / 1073741824.0
        size = st.f_blocks * st.f_frsize / 1073741824.0
        facts.append(("Storage", "%.1f GB free of %.1f GB" % (free, size)))
    except OSError:
        pass
    try:
        with open("/proc/uptime", encoding="utf-8") as fh:
            mins = int(float(fh.read().split()[0]) // 60)
        facts.append(("Uptime", "%dh %02dm" % (mins // 60, mins % 60)))
    except OSError:
        pass
    return facts


def recent_files(limit=2):
    path = os.path.expanduser("~/.local/share/recently-used.xbel")
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            body = fh.read()
    except OSError:
        return []
    out = []
    for m in re.finditer(r'<bookmark href="([^"]+)"[^>]*modified="([^"]+)"', body):
        href, modified = m.group(1), m.group(2)
        name = os.path.basename(href.split("://")[-1]).replace("%20", " ")
        if name:
            out.append((name, modified[:10]))
        if len(out) >= limit:
            break
    return out


class Shell:
    def __init__(self):
        self.screen = Gdk.Screen.get_default()
        self.W = self.screen.get_width()
        self.H = self.screen.get_height()
        self.k = self.W / REF_W
        self.css()
        self.windows = []
        self.geom = []
        self.build_launcher()
        self.build_bar()
        self.present()
        self.tick()
        GLib.timeout_add_seconds(15, self.tick)

    # scale a reference pixel value to this screen
    def s(self, v):
        return max(1, int(round(v * self.k)))

    def css(self):
        k = self.k
        css = f"""
        window {{ background-color: transparent; }}
        #launcher {{
            background-color: rgba(13, 16, 24, 0.90);
            border: 1px solid rgba(255,255,255,0.10);
            border-radius: {self.s(16)}px;
        }}
        #bar {{
            background-color: rgba(10, 12, 18, 0.72);
            border-top: 1px solid rgba(255,255,255,0.08);
        }}
        #status {{
            background-color: rgba(13, 16, 24, 0.80);
            border: 1px solid rgba(255,255,255,0.09);
            border-radius: {self.s(10)}px;
        }}
        #word {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(15)}px; font-weight: bold; }}
        #version {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(9)}px; }}
        #search {{
            background-color: rgba(255,255,255,0.06);
            color: {FG};
            border: 1px solid rgba(255,255,255,0.09);
            border-radius: {self.s(10)}px;
            padding: {self.s(8)}px {self.s(11)}px;
            font-family: Carlito, Noto Sans; font-size: {self.s(11)}px;
        }}
        #section {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        .tile {{ border-radius: {self.s(10)}px; padding: {self.s(4)}px {self.s(1)}px; }}
        .tile:hover {{ background-color: rgba(255,255,255,0.07); }}
        .tile label {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        .tile.missing label {{ color: {FG_DIM}; }}
        #recent-name {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(10)}px; }}
        #recent-meta {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        #chip-name {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(10)}px; }}
        #chip-host {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        #power {{ color: {FG_DIM}; font-size: {self.s(13)}px; }}
        #clock {{ color: {FG}; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: {self.s(13)}px; font-weight: bold; }}
        #indicator {{ color: {FG}; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: {self.s(10)}px; }}
        #indicator-dim {{ color: {FG_DIM}; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: {self.s(9)}px; }}
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css.encode())
        Gtk.StyleContext.add_provider_for_screen(
            self.screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def window(self, name, width, height, x, y):
        win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        win.set_decorated(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_keep_above(True)
        win.set_type_hint(Gdk.WindowTypeHint.DOCK)
        win.set_resizable(False)
        win.stick()
        win.set_name(name)
        win.set_default_size(width, height)
        # children are added by the caller after this, so the window is only
        # shown once everything is inside it: show_all() here left the cards
        # and the bar empty
        self.windows.append(win)
        self.geom.append((width, height, x, y))
        return win

    def present(self):
        for win in self.windows:
            win.show_all()

        def place():
            for win, (width, height, x, y) in zip(self.windows, self.geom):
                win.resize(width, height)
                win.move(x, y)
            return False

        GLib.idle_add(place)

    # --- launcher card: reference geometry 8, 325, 373x381 ---
    def build_launcher(self):
        win = self.window("launcher", self.s(373), self.s(381), self.s(8), self.s(325))
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(6))
        card.set_border_width(self.s(13))
        win.add(card)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(8))
        badge = Gtk.Image.new_from_icon_name("apex-apex", Gtk.IconSize.DND)
        badge.set_pixel_size(self.s(24))
        head.pack_start(badge, False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        w = Gtk.Label(label="APEX OS")
        w.set_name("word")
        w.set_xalign(0)
        v = Gtk.Label(label="1.0 - LIGHT")
        v.set_name("version")
        v.set_xalign(0)
        titles.pack_start(w, False, False, 0)
        titles.pack_start(v, False, False, 0)
        head.pack_start(titles, False, False, 0)
        card.pack_start(head, False, False, 0)

        search = Gtk.Entry()
        search.set_name("search")
        search.set_placeholder_text("Search apps, files, and settings...")
        search.connect("changed", self.on_search)
        card.pack_start(search, False, False, 2)
        self.search = search

        card.pack_start(self.section("PINNED APPS"), False, False, 2)

        grid = Gtk.Grid()
        grid.set_row_spacing(self.s(3))
        grid.set_column_homogeneous(True)
        card.pack_start(grid, False, False, 0)
        self.tiles = []
        for i, (label, icon, cmd, klass) in enumerate(PINS):
            tile = self.make_tile(label, icon, cmd, klass)
            grid.attach(tile, i % 6, i // 6, 1, 1)
            self.tiles.append((label, tile))

        recents = recent_files()
        card.pack_start(self.section("RECENT FILES"), False, False, 6)
        if recents:
            for name, when in recents:
                card.pack_start(self.recent_row(name, when), False, False, 0)
        else:
            empty = Gtk.Label(label="Nothing opened yet")
            empty.set_name("recent-meta")
            empty.set_xalign(0)
            card.pack_start(empty, False, False, 0)

        card.pack_start(self.system_strip(), False, False, self.s(14))
        card.pack_end(self.footer(), False, False, 0)

    def system_strip(self):
        """Real numbers from this machine, so the card carries facts, not filler."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(3))
        box.pack_start(self.section("SYSTEM"), False, False, self.s(2))
        for key, value in system_facts():
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(6))
            a = Gtk.Label(label=key)
            a.set_name("recent-meta")
            a.set_xalign(0)
            b = Gtk.Label(label=value)
            b.set_name("recent-name")
            b.set_xalign(1)
            row.pack_start(a, True, True, 0)
            row.pack_end(b, False, False, 0)
            box.pack_start(row, False, False, 0)
        return box

    def section(self, text):
        label = Gtk.Label(label=text)
        label.set_name("section")
        label.set_xalign(0)
        return label

    def make_tile(self, label, icon, cmd, klass):
        box = Gtk.EventBox()
        box.get_style_context().add_class("tile")
        present = installed(cmd)
        if not present:
            box.get_style_context().add_class("missing")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(2))
        image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DND)
        image.set_pixel_size(self.s(30))
        if not present:
            image.set_opacity(0.45)
        text = Gtk.Label(label=label)
        text.set_max_width_chars(9)
        inner.pack_start(image, False, False, 0)
        inner.pack_start(text, False, False, 0)
        box.add(inner)
        if present:
            box.connect("button-release-event", lambda *_: self.activate_or_launch(cmd, klass))
        return box

    def recent_row(self, name, when):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(7))
        icon = Gtk.Image.new_from_icon_name("text-x-generic", Gtk.IconSize.MENU)
        row.pack_start(icon, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        n = Gtk.Label(label=name)
        n.set_name("recent-name")
        n.set_xalign(0)
        m = Gtk.Label(label=when)
        m.set_name("recent-meta")
        m.set_xalign(0)
        col.pack_start(n, False, False, 0)
        col.pack_start(m, False, False, 0)
        row.pack_start(col, True, True, 0)
        return row

    def footer(self):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(8))
        avatar = Gtk.Image.new_from_icon_name("avatar-default", Gtk.IconSize.DND)
        avatar.set_pixel_size(self.s(24))
        row.pack_start(avatar, False, False, 0)
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        name = Gtk.Label(label=os.environ.get("USER", "apex"))
        name.set_name("chip-name")
        name.set_xalign(0)
        host = Gtk.Label(label="apex-os")
        host.set_name("chip-host")
        host.set_xalign(0)
        col.pack_start(name, False, False, 0)
        col.pack_start(host, False, False, 0)
        row.pack_start(col, True, True, 0)
        power = Gtk.Label(label="\u23fb")
        power.set_name("power")
        row.pack_start(power, False, False, 0)
        return row

    # --- bottom bar: full width, 42 px tall, flush to the bottom ---
    def build_bar(self):
        h = self.s(42)
        win = self.window("bar", self.W, h, 0, self.H - h)
        # three equal columns: the grid button alone at the left, the dock icons
        # centred in the middle column, the status cluster at the right end
        box = Gtk.Grid()
        box.set_column_homogeneous(True)
        win.add(box)

        grid_button = Gtk.Image.new_from_icon_name("view-app-grid-symbolic", Gtk.IconSize.MENU)
        grid_button.set_pixel_size(self.s(16))
        grid_button.set_opacity(0.75)
        holder = Gtk.EventBox()
        holder.set_size_request(self.s(34), self.s(34))
        holder.set_halign(Gtk.Align.START)
        holder.set_valign(Gtk.Align.CENTER)
        holder.set_margin_start(self.s(5))
        holder.add(grid_button)
        holder.connect("button-release-event", lambda *_: self.toggle_launcher())
        box.attach(holder, 0, 0, 1, 1)

        centre = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(9))
        centre.set_halign(Gtk.Align.CENTER)
        centre.set_valign(Gtk.Align.CENTER)
        for icon, cmd, klass in DOCK:
            centre.pack_start(self.dock_icon(icon, cmd, klass), False, False, 0)
        box.attach(centre, 1, 0, 1, 1)

        # Windows-style status at the right end: language, keyboard, sound,
        # battery, then the clock with the date under it
        status = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(12))
        status.set_halign(Gtk.Align.END)
        status.set_valign(Gtk.Align.CENTER)
        status.set_margin_end(self.s(16))
        self.lang_chip = Gtk.Label(label="EN" if os.environ.get("LANG", "en").startswith("ar") else "عربي")
        self.lang_chip.set_name("indicator")
        chip_box = Gtk.EventBox()
        chip_box.add(self.lang_chip)
        chip_box.connect("button-release-event", self.toggle_language)
        status.pack_start(chip_box, False, False, 0)
        for text in ("US", "\U0001F50A", "100%"):
            label = Gtk.Label(label=text)
            label.set_name("indicator")
            status.pack_start(label, False, False, 0)
        stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.clock = Gtk.Label(label="")
        self.clock.set_name("clock")
        self.clock.set_xalign(1)
        self.date = Gtk.Label(label="")
        self.date.set_name("indicator-dim")
        self.date.set_xalign(1)
        stack.pack_start(self.clock, False, False, 0)
        stack.pack_start(self.date, False, False, 0)
        status.pack_start(stack, False, False, 0)
        box.attach(status, 2, 0, 1, 1)

    def dock_icon(self, icon, cmd, klass):
        image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DND)
        base = self.s(30)
        image.set_pixel_size(base)
        present = cmd is None or installed(cmd)
        if cmd is not None and not present:
            image.set_opacity(0.45)
        holder = Gtk.EventBox()
        holder.set_size_request(self.s(38), self.s(34))
        holder.add(image)
        if cmd is not None and present:
            holder.connect("button-release-event", lambda *_: self.activate_or_launch(cmd, klass))
        # a gentle hover: the tile lifts a few pixels over ~120 ms
        def enter(*_):
            self.animate(image, base, base + self.s(3))
        def leave(*_):
            self.animate(image, base + self.s(3), base)
        holder.connect("enter-notify-event", enter)
        holder.connect("leave-notify-event", leave)
        return holder

    def animate(self, image, start, end, step=0, steps=4):
        if step > steps:
            image.set_pixel_size(end)
            return False
        size = int(round(start + (end - start) * step / steps))
        image.set_pixel_size(max(1, size))
        GLib.timeout_add(30, self.animate, image, start, end, step + 1, steps)
        return False

    # --- status cluster: top right ---
    def build_status(self):
        win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        win.set_decorated(False)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_keep_above(True)
        win.set_type_hint(Gdk.WindowTypeHint.DOCK)
        win.set_resizable(False)
        win.stick()
        win.set_name("status")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(10))
        box.set_border_width(self.s(6))
        win.add(box)

        lang = Gtk.Label(label="عربي")
        lang.set_name("indicator")
        box.pack_start(lang, False, False, 0)
        layout = Gtk.Label(label="US")
        layout.set_name("indicator")
        box.pack_start(layout, False, False, 0)
        sound = Gtk.Label(label="\U0001F50A")
        sound.set_name("indicator")
        box.pack_start(sound, False, False, 0)
        battery = Gtk.Label(label="100%")
        battery.set_name("indicator")
        box.pack_start(battery, False, False, 0)
        self.clock = Gtk.Label(label="")
        self.clock.set_name("clock")
        box.pack_start(self.clock, False, False, 0)

        win.show_all()
        width = self.s(250)
        win.resize(width, self.s(28))
        win.move(self.W - width - self.s(10), self.s(10))
        self.windows.append(win)

    def on_search(self, entry):
        text = entry.get_text().strip().lower()
        for label, tile in self.tiles:
            tile.set_visible(not text or text in label.lower())

    def tick(self):
        now = time.localtime()
        self.clock.set_text(("%d:%02d" % (now.tm_hour, now.tm_min)).translate(ARABIC_DIGITS))
        date = "%s %d %s" % (ARABIC_DAYS[now.tm_wday], now.tm_mday, ARABIC_MONTHS[now.tm_mon - 1])
        self.date.set_text(date.translate(ARABIC_DIGITS))
        return True

    def toggle_language(self, *_):
        """Switch the session between Arabic and English.

        The choice is written where the next login reads it, then the session
        logs out; the live image logs straight back in, in the other language.
        """
        current = os.environ.get("LANG", "ar_EG.UTF-8")
        new = "en_US.UTF-8" if current.startswith("ar") else "ar_EG.UTF-8"
        conf = os.path.expanduser("~/.config/environment.d")
        try:
            os.makedirs(conf, exist_ok=True)
            with open(os.path.join(conf, "10-apex-locale.conf"), "w") as fh:
                fh.write("LANG=%s\nLANGUAGE=%s\n" % (new, new))
        except OSError as exc:
            print("could not write the locale file: %s" % exc, flush=True)
            return
        subprocess.Popen(["xfce4-session-logout", "--logout"])

    def toggle_launcher(self):
        win = self.windows[0]
        if win.get_visible():
            win.hide()
        else:
            win.show_all()

    def activate_or_launch(self, cmd, klass):
        """Bring the app's window back if it is running (including minimised),
        otherwise start it. Without this a minimised window has nowhere to
        come back from, because the bar is not a task list."""
        try:
            found = subprocess.run(["xdotool", "search", "--class", klass],
                                   capture_output=True, text=True, timeout=3).stdout.split()
        except Exception:
            found = []
        if found:
            for wid in found:
                subprocess.run(["xdotool", "windowmap", wid], timeout=3)
                subprocess.run(["xdotool", "windowactivate", wid], timeout=3)
            return
        self.launch(cmd)

    def launch(self, cmd):
        # the installer has to run as root; the live session allows that
        # without a password, and the installed system does not use this
        argv = ["sudo", "-n", "calamares"] if cmd == "calamares" else [cmd]
        subprocess.Popen(argv, start_new_session=True)

    def run(self):
        Gtk.main()


def main():
    try:
        Gtk.Window.set_default_icon_name("apex-apex")
        Shell().run()
    except Exception:
        with open("/var/log/apex-shell.log", "a") as fh:
            fh.write(time.strftime("%F %T ") + "shell crashed\n")
            traceback.print_exc(file=fh)
        raise


if __name__ == "__main__":
    main()
