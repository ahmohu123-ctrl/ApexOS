#!/usr/bin/env python3
"""APEX desktop shell: the launcher card, the bottom bar and the status cluster.

Geometry is taken from the design target at 1344x756 and scaled by the screen
width, so the desktop matches the target at that resolution and keeps its
proportions everywhere else.

Only the browser is installed; every other tile is drawn dimmed and does nothing.
"""
import glob
import json
import os
import re
import shlex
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
    ("Install", "drive-harddisk", "apex-install", "[Aa]pex-install"),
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


def open_path(path):
    """Open a file, or start an application, with whatever handles it."""
    if os.path.isdir(path) or os.path.exists(path):
        subprocess.Popen(["xdg-open", path], start_new_session=True)
    else:
        subprocess.Popen(["gtk-launch", path], start_new_session=True)


def search_everything(text, limit):
    """Files in the user's folders and the applications that are installed."""
    hits = []
    for base in ("~/Desktop", "~/Documents", "~/Downloads", "~/Pictures", "~"):
        root = os.path.expanduser(base)
        if not os.path.isdir(root):
            continue
        try:
            for name in sorted(os.listdir(root))[:400]:
                if text in name.lower():
                    hits.append((name, os.path.join(root, name)))
                    if len(hits) >= limit:
                        return hits
        except OSError:
            continue
    for entry in sorted(glob.glob("/usr/share/applications/*.desktop")):
        try:
            with open(entry, encoding="utf-8", errors="replace") as fh:
                body = fh.read()
        except OSError:
            continue
        m = re.search(r"^Name=(.+)$", body, re.M)
        if m and text in m.group(1).lower():
            hits.append((m.group(1).strip(), os.path.basename(entry)))
            if len(hits) >= limit:
                break
    return hits


def battery_percent():
    for base in glob.glob("/sys/class/power_supply/BAT*"):
        try:
            with open(os.path.join(base, "capacity"), encoding="utf-8") as fh:
                return int(fh.read().strip())
        except (OSError, ValueError):
            continue
    return None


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
        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        used_mb = int(round((total_kb - avail_kb) / 1024.0))
        total = total_kb / 1048576.0
        # used, not free: this is the number the system is judged on, and it has
        # to read the same whether it is taken from here or from free -m
        facts.append(("Memory", "Used %d MB of %.1f GB" % (used_mb, total)))
    except OSError:
        pass
    try:
        st = os.statvfs("/")
        free = st.f_bavail * st.f_frsize / 1073741824.0
        size = st.f_blocks * st.f_frsize / 1073741824.0
        facts.append(("Storage", "%.1f GB used, %.1f GB free of %.1f GB"
                      % (size - free, free, size)))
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


def apply_direction():
    """The bar, the card and the settings lay out left to right in English and
    right to left in Arabic. Without this the direction follows whichever
    translation catalogue gettext happens to find, which is how an English
    desktop ended up mirrored with Arabic icon names."""
    arabic = os.environ.get("LANG", "").startswith("ar")
    Gtk.Widget.set_default_direction(
        Gtk.TextDirection.RTL if arabic else Gtk.TextDirection.LTR)


class Shell:
    def __init__(self):
        apply_direction()
        self.screen = Gdk.Screen.get_default()
        self.W = self.screen.get_width()
        self.H = self.screen.get_height()
        self.k = self.W / REF_W
        self.css()
        self.windows = []
        self.geom = []
        # the running-program marks are collected while the bar is built, so the
        # list has to exist before build_bar runs; without this the shell died
        # on startup with AttributeError and left a grey screen behind it
        self.running_watch = []
        self.pinned = self.load_pinned()
        self.build_wallpaper()
        self.build_launcher()
        self.build_bar()
        self.present()
        self.tick()
        GLib.timeout_add_seconds(15, self.tick)

    # scale a reference pixel value to this screen
    def s(self, v):
        return max(1, int(round(v * self.k)))

    # --- what he pinned to the taskbar, kept between sessions --------------
    def pinned_path(self):
        return os.path.expanduser("~/.config/apex/pinned.json")

    def load_pinned(self):
        try:
            with open(self.pinned_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, list):
                return [str(x) for x in data if x]
        except (OSError, ValueError):
            pass
        return []

    def save_pinned(self):
        try:
            os.makedirs(os.path.dirname(self.pinned_path()), exist_ok=True)
            with open(self.pinned_path(), "w", encoding="utf-8") as fh:
                json.dump(self.pinned, fh)
        except OSError as exc:
            print("pin: could not save: %s" % exc, flush=True)

    def toggle_pin(self, cmd):
        if cmd in self.pinned:
            self.pinned.remove(cmd)
        else:
            self.pinned.append(cmd)
        self.save_pinned()
        self.refresh_pins()

    def refresh_pins(self):
        centre = getattr(self, "bar_centre", None)
        if centre is None:
            return
        for child in list(centre.get_children()):
            child.destroy()
        self.running_watch = []
        for icon, cmd, klass in DOCK:
            centre.pack_start(self.dock_icon(icon, cmd, klass), False, False, 0)
        for cmd in self.pinned:
            if any(cmd == d[1] for d in DOCK):
                continue
            centre.pack_start(self.dock_icon(cmd, cmd, cmd), False, False, 0)
        centre.show_all()
        GLib.timeout_add(1500, self.poll_running)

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
        .running-mark {{ background-color: {ACCENT}; border-radius: 2px; }}
        .running {{ box-shadow: 0 0 {self.s(9)}px {self.s(2)}px rgba(47,191,113,0.55);
                    border-radius: {self.s(10)}px; }}
        #recent-name {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(10)}px; }}
        #recent-meta {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        #chip-name {{ color: {FG}; font-family: Carlito, Noto Sans; font-size: {self.s(10)}px; }}
        #chip-host {{ color: {FG_DIM}; font-family: Carlito, Noto Sans; font-size: {self.s(8)}px; }}
        #power {{ color: {FG_DIM}; font-size: {self.s(13)}px; }}
        #session {{
            background-color: rgba(13, 16, 24, 0.97);
            border: 1px solid rgba(255,255,255,0.12);
            border-radius: {self.s(12)}px;
        }}
        #session-head {{ color: {FG}; font-family: Carlito, Noto Sans Arabic, Noto Sans;
            font-size: {self.s(14)}px; font-weight: bold; }}
        #session-sub {{ color: {FG_DIM}; font-family: Carlito, Noto Sans Arabic, Noto Sans;
            font-size: {self.s(10)}px; }}
        #session-row {{ color: {FG}; font-family: Carlito, Noto Sans Arabic, Noto Sans;
            font-size: {self.s(12)}px; }}
        button.session-item {{ background-image: none; background-color: transparent;
            border: none; box-shadow: none; padding: {self.s(8)}px {self.s(10)}px;
            border-radius: {self.s(8)}px; }}
        button.session-item:hover {{ background-color: rgba(255,255,255,0.09); }}
        #desktop-label {{
            color: #ffffff;
            font-family: Carlito, Noto Sans Arabic, Noto Sans;
            font-size: {self.s(10)}px;
            text-shadow: 0 1px 2px rgba(0,0,0,0.85);
        }}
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

    def build_wallpaper(self):
        """The wallpaper is the shell's own window, not a desktop setting.

        xfdesktop's backdrop keys did not survive the install, and a missing
        wallpaper is the first thing anyone notices, so the shell draws it
        itself: a window at the bottom of the stack, no decoration, no focus,
        no input at all.
        """
        for path in ("/usr/share/backgrounds/apex/apex-default.jpg",
                     "/usr/share/backgrounds/apex/apex-wallpaper.png"):
            if not os.path.exists(path):
                continue
            try:
                from gi.repository import GdkPixbuf
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, self.W, self.H, False)
                win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
                win.set_decorated(False)
                win.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
                win.set_keep_below(True)
                win.set_accept_focus(False)
                win.set_skip_taskbar_hint(True)
                win.set_skip_pager_hint(True)
                win.set_default_size(self.W, self.H)
                win.move(0, 0)
                overlay = Gtk.Overlay()
                overlay.add(Gtk.Image.new_from_pixbuf(pix))
                overlay.add_overlay(self.build_desktop_icons())
                win.add(overlay)
                win.show_all()
                # the desktop takes clicks now: it carries the icons
                self.wallpaper = win
                return
            except Exception as exc:
                print("wallpaper failed for %s: %s" % (path, exc), flush=True)

    def build_desktop_icons(self):
        """Icons on the desktop itself: the shortcuts a person expects, plus
        whatever is in their Desktop folder. One column, top left."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(14))
        box.set_halign(Gtk.Align.START)
        box.set_valign(Gtk.Align.START)
        box.set_margin_start(self.s(22))
        box.set_margin_top(self.s(20))
        self.icon_box = box
        self.fill_desktop_icons()
        return box

    def desktop_entries(self):
        home = os.path.expanduser("~")
        entries = [
            ("Install ApexOS", "apex-apex", "install-apexos"),
            ("Home", "user-home", home),
            ("Downloads", "folder-download", os.path.join(home, "Downloads")),
            ("Games", "applications-games", os.path.join(home, "Desktop", "games")),
            ("Trash", "user-trash", "trash:///"),
        ]
        desktop = os.path.join(home, "Desktop")
        try:
            for name in sorted(os.listdir(desktop)):
                if name.startswith(".") or name == "games":
                    continue
                entries.append((name, "text-x-generic", os.path.join(desktop, name)))
        except OSError:
            pass
        return entries

    def fill_desktop_icons(self):
        for child in list(self.icon_box.get_children()):
            child.destroy()
        for label, icon, target in self.desktop_entries():
            holder = Gtk.EventBox()
            holder.set_size_request(self.s(84), self.s(72))
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(4))
            image = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.DIALOG)
            image.set_pixel_size(self.s(38))
            text = Gtk.Label(label=label)
            text.set_name("desktop-label")
            text.set_line_wrap(True)
            text.set_justify(Gtk.Justification.CENTER)
            text.set_max_width_chars(11)
            cell.pack_start(image, False, False, 0)
            cell.pack_start(text, False, False, 0)
            holder.add(cell)
            # GDK reports a double click on the PRESS, never on the release:
            # a handler on button-release-event can never see a 2BUTTON_PRESS,
            # which is why double-clicking an icon did nothing at all
            holder.connect("button-press-event",
                           lambda w, ev, t=target, c=cell: self.open_desktop(t, ev, c))
            holder.connect("button-release-event",
                           lambda w, ev, t=target, c=cell: self.open_desktop_release(t, ev, c))
            self.icon_box.pack_start(holder, False, False, 0)
        self.icon_box.show_all()

    def open_desktop_release(self, target, event=None, cell=None):
        """A single click answers at once, so the icon never feels dead."""
        if event is not None and event.button == 1 and cell is not None:
            cell.set_opacity(0.75)
            GLib.timeout_add(140, lambda: (cell.set_opacity(1.0), False)[1])
        return False

    def open_desktop(self, target, event=None, cell=None):
        """A double-click opens the item, as in Windows. The icon reacts at
        once: it dims, a small spinner appears beside it, and the spinner stays
        until the program's window is actually up."""
        if event is None:
            return False
        if event.button != 1:
            return False
        if event.type != Gdk.EventType._2BUTTON_PRESS:
            return False
        spinner = None
        if cell is not None:
            cell.set_opacity(0.55)
            try:
                spinner = Gtk.Spinner()
                spinner.set_size_request(self.s(16), self.s(16))
                cell.pack_start(spinner, False, False, 0)
                spinner.show()
                spinner.start()
            except Exception as exc:
                print("desktop spinner: %s" % exc, flush=True)
        before = self.window_count()
        try:
            if target == "install-apexos":
                # the windowed installer first; if it does not put a window up
                # within five seconds, the same install runs in a terminal so a
                # click on this icon always ends in an installed machine
                self.launch("apex-install")
                GLib.timeout_add(5000, self.installer_fallback)
            elif target.startswith("trash:"):
                self.launch("thunar trash:///")
            elif os.path.isdir(target):
                self.launch("thunar %s" % target)
            else:
                self.launch("xdg-open %s" % target)
        except Exception as exc:
            print("desktop icon failed: %s" % exc, flush=True)
        self.wait_for_window(before, cell, spinner, 0)
        return True

    def installer_fallback(self):
        try:
            out = subprocess.run(["xdotool", "search", "--name", "Install ApexOS"],
                                 capture_output=True, text=True, timeout=3).stdout
        except Exception:
            out = ""
        if not out.split():
            self.launch("xfce4-terminal --title Install-ApexOS -x "
                        "/usr/local/bin/apex-install-console")
        return False

    def window_count(self):
        try:
            out = subprocess.run(["xdotool", "search", "--name", "."],
                                 capture_output=True, text=True, timeout=5)
            return len([l for l in out.stdout.splitlines() if l.strip()])
        except Exception:
            return 0

    def wait_for_window(self, before, cell, spinner, step):
        """Poll a few times a second until something new is on screen, then put
        the icon back. Never more than twenty seconds."""
        if step > 50:
            self.finish_desktop_busy(cell, spinner)
            return False
        if self.window_count() > before:
            GLib.timeout_add(400, lambda: (self.finish_desktop_busy(cell, spinner), False)[1])
            return False
        GLib.timeout_add(400, self.wait_for_window, before, cell, spinner, step + 1)
        return False

    def finish_desktop_busy(self, cell, spinner):
        if spinner is not None:
            try:
                spinner.stop()
                spinner.destroy()
            except Exception:
                pass
        if cell is not None:
            cell.set_opacity(1.0)
        return False

    def present(self):
        for win in self.windows:
            if win is getattr(self, "launcher_win", None):
                continue
            win.show_all()

        def place():
            for win, (width, height, x, y) in zip(self.windows, self.geom):
                win.resize(width, height)
                win.move(x, y)
            return False

        GLib.idle_add(place)

    # --- the start menu: closed until the start button is pressed -----------
    def build_launcher(self):
        bar_h = self.s(42)
        card_h = self.s(381)
        # it opens upward from the start button, the way a Windows start menu
        # does, and it is not on screen until it is asked for
        win = self.window("launcher", self.s(373), card_h,
                          self.s(8), self.H - bar_h - card_h - self.s(6))
        self.launcher_win = win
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

        self.results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.results_box = self.results
        card.pack_start(self.results, False, False, 0)
        self.results.hide()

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

        def on_click(_w, event):
            if event.button == 3:
                menu = Gtk.Menu()
                label = "Unpin from taskbar" if cmd in self.pinned else "Pin to taskbar"
                item = Gtk.MenuItem(label=label)
                item.connect("activate", lambda *_: self.toggle_pin(cmd))
                menu.append(item)
                menu.show_all()
                menu.popup_at_pointer(event)
                return True
            if event.button == 1 and present:
                self.activate_or_launch(cmd, klass)
                return True
            return False

        box.connect("button-release-event", on_click)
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
        holder = Gtk.EventBox()
        holder.get_style_context().add_class("tile")
        holder.add(row)
        holder.connect("button-release-event", lambda _w, _e, pth=name: open_path(pth))
        return holder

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
        power_holder = Gtk.EventBox()
        power_holder.add(power)
        power_holder.connect("button-release-event", lambda *_: self.session_menu())
        row.pack_start(power_holder, False, False, 0)
        return row

    def session_menu(self):
        """Log out, restart or shut down, from the APEX mark. One menu at a
        time, and it closes itself when a row is picked or the focus moves
        away, so it can never sit on the screen by accident."""
        old = getattr(self, "session_win", None)
        if old is not None:
            try:
                old.destroy()
            except Exception:
                pass
            self.session_win = None
            return None
        win = Gtk.Window(type=Gtk.WindowType.POPUP)
        win.set_decorated(False)
        win.set_keep_above(True)
        win.set_name("session")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(2))
        box.set_border_width(self.s(10))
        win.add(box)
        head = Gtk.Label(label="ApexOS")
        head.set_name("session-head")
        head.set_xalign(0)
        box.pack_start(head, False, False, self.s(2))
        who = Gtk.Label(label="Signed in as %s" % (os.environ.get("USER") or "ahmed"))
        who.set_name("session-sub")
        who.set_xalign(0)
        box.pack_start(who, False, False, self.s(8))
        rows = (("Log out", "system-log-out", ["xfce4-session-logout", "--logout"]),
                ("Restart", "system-reboot", ["systemctl", "reboot"]),
                ("Shut down", "system-shutdown", ["systemctl", "poweroff"]))
        for text, icon, argv in rows:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(10))
            img = Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU)
            img.set_pixel_size(self.s(18))
            lab = Gtk.Label(label=text)
            lab.set_name("session-row")
            lab.set_xalign(0)
            row.pack_start(img, False, False, 0)
            row.pack_start(lab, True, True, 0)
            b = Gtk.Button()
            b.set_relief(Gtk.ReliefStyle.NONE)
            b.get_style_context().add_class("session-item")
            b.add(row)
            b.connect("clicked", lambda _b, a=argv: (win.destroy(), setattr(self, "session_win", None),
                                                     subprocess.Popen(a, start_new_session=True)))
            box.pack_start(b, False, False, 0)
        win.connect("focus-out-event", lambda *_: (win.destroy(), setattr(self, "session_win", None), False)[2])
        win.show_all()
        win.move(self.s(12), self.H - self.s(210))
        self.session_win = win
        return win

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
        self.bar_centre = centre
        for icon, cmd, klass in DOCK:
            centre.pack_start(self.dock_icon(icon, cmd, klass), False, False, 0)
        for cmd in self.pinned:
            if any(cmd == d[1] for d in DOCK):
                continue
            centre.pack_start(self.dock_icon(cmd, cmd, cmd), False, False, 0)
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
        self.layout_chip = Gtk.Label(label="US")
        self.layout_chip.set_name("indicator")
        layout_holder = Gtk.EventBox()
        layout_holder.add(self.layout_chip)
        layout_holder.connect("button-release-event", lambda *_: self.toggle_layout())
        status.pack_start(layout_holder, False, False, 0)

        self.sound_chip = Gtk.Label(label="\U0001F50A")
        self.sound_chip.set_name("indicator")
        sound_holder = Gtk.EventBox()
        sound_holder.add(self.sound_chip)
        sound_holder.connect("button-release-event", lambda *_: self.toggle_mute())
        status.pack_start(sound_holder, False, False, 0)

        self.battery = Gtk.Label(label="")
        self.battery.set_name("indicator")
        self.battery.set_no_show_all(True)
        status.pack_start(self.battery, False, False, 0)
        stack = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.clock = Gtk.Label(label="")
        self.clock.set_name("clock")
        self.clock.set_xalign(1)
        self.date = Gtk.Label(label="")
        self.date.set_name("indicator-dim")
        self.date.set_xalign(1)
        stack.pack_start(self.clock, False, False, 0)
        stack.pack_start(self.date, False, False, 0)
        clock_holder = Gtk.EventBox()
        clock_holder.add(stack)
        clock_holder.connect("button-release-event", lambda *_: self.launch("apex-settings"))
        status.pack_start(clock_holder, False, False, 0)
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
        else:
            # the APEX mark is not decoration: it is the session button
            holder.connect("button-release-event", lambda *_: self.session_menu())
        # a gentle hover: the tile lifts a few pixels over ~120 ms
        def enter(*_):
            self.animate(image, base, base + self.s(3))
        def leave(*_):
            self.animate(image, base + self.s(3), base)
        holder.connect("enter-notify-event", enter)
        holder.connect("leave-notify-event", leave)

        # Windows puts a mark under a running program's icon. The mark and the
        # glow come from a poll of the process itself, so they go away when the
        # program closes, whatever closed it.
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.s(2))
        column.pack_start(holder, False, False, 0)
        mark = Gtk.DrawingArea()
        mark.set_size_request(self.s(18), self.s(3))
        mark.get_style_context().add_class("running-mark")
        column.pack_start(mark, False, False, 0)
        column.show_all()
        mark.hide()
        if cmd is not None and present:
            self.running_watch.append((cmd, klass, holder, image, mark))
        return column

    def poll_running(self):
        """A small green bar under the icon, and a green glow around it, for
        every program that is actually running."""
        for cmd, klass, holder, image, mark in getattr(self, "running_watch", []):
            try:
                out = subprocess.run(["xdotool", "search", "--class", klass],
                                     capture_output=True, text=True, timeout=3).stdout
                live = bool(out.split())
            except Exception:
                live = False
            ctx = holder.get_style_context()
            showing = mark.get_visible()
            if live and not showing:
                mark.show()
                ctx.add_class("running")
            elif not live and showing:
                mark.hide()
                ctx.remove_class("running")
        return True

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
        for child in self.results.get_children():
            self.results.remove(child)
        if len(text) < 2:
            self.results_box.hide()
            return
        hits = search_everything(text, 6)
        for name, path in hits:
            row = Gtk.EventBox()
            row.get_style_context().add_class("tile")
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.s(6))
            icon = Gtk.Image.new_from_icon_name("text-x-generic", Gtk.IconSize.MENU)
            line.pack_start(icon, False, False, 0)
            line.pack_start(self.tiny(name), False, False, 0)
            row.add(line)
            row.connect("button-release-event", lambda _w, _e, pth=path: open_path(pth))
            self.results.pack_start(row, False, False, 0)
        self.results_box.set_visible(bool(hits))
        self.results.show_all()
        self.results_box.set_visible(bool(hits))

    def tiny(self, text):
        lb = Gtk.Label(label=text)
        lb.set_name("recent-name")
        lb.set_xalign(0)
        return lb

    def toggle_layout(self):
        """Switch the keyboard between English and Arabic, and say which is on."""
        target = "ara" if self.layout_chip.get_text() == "US" else "us"
        subprocess.Popen(["setxkbmap", target], start_new_session=True)
        self.layout_chip.set_text("AR" if target == "ara" else "US")

    def toggle_mute(self):
        subprocess.Popen(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
                         start_new_session=True)
        muted = subprocess.run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"],
                               capture_output=True, text=True).stdout
        self.sound_chip.set_text("\U0001F507" if "yes" in muted.lower() else "\U0001F50A")

    def tick(self):
        now = time.localtime()
        self.clock.set_text(("%d:%02d" % (now.tm_hour, now.tm_min)).translate(ARABIC_DIGITS))
        date = "%s %d %s" % (ARABIC_DAYS[now.tm_wday], now.tm_mday, ARABIC_MONTHS[now.tm_mon - 1])
        self.date.set_text(date.translate(ARABIC_DIGITS))
        capacity = battery_percent()
        if capacity is None:
            self.battery.hide()
        else:
            self.battery.set_text("%d%%" % capacity)
            self.battery.show()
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
        win = getattr(self, "launcher_win", None) or self.windows[0]
        if win.get_visible():
            win.hide()
        else:
            win.show_all()
            win.present()

    def busy(self, on=True):
        """A watch cursor on the shell while a launch is in flight: a click that
        takes a moment has to show that it was taken."""
        try:
            window = self.windows[1] if len(self.windows) > 1 else self.windows[0]
            gdk_window = window.get_window()
            if gdk_window is None:
                return
            from gi.repository import Gdk as _Gdk
            cursor = _Gdk.Cursor.new_from_name(
                _Gdk.Display.get_default(), "watch" if on else "default")
            gdk_window.set_cursor(cursor)
        except Exception as exc:
            print("busy cursor: %s" % exc, flush=True)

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
        # a single string was handed to exec as one argument, so every icon
        # whose command had a space in it ("thunar /home/ahmed") did nothing
        argv = shlex.split(cmd)
        self.busy(True)
        GLib.timeout_add(4000, lambda: (self.busy(False), False)[1])
        subprocess.Popen(argv, start_new_session=True)

    def run(self):
        Gtk.main()


def main():
    try:
        Gtk.Window.set_default_icon_name("apex-apex")
        Shell().run()
    except Exception:
        # /tmp, not /var/log: the shell runs as him, and /var/log refused the
        # write, so the crash was invisible
        for path in ("/tmp/apex-shell.log", os.path.expanduser("~/.xsession-errors")):
            try:
                with open(path, "a") as fh:
                    fh.write(time.strftime("%F %T ") + "shell crashed\n")
                    traceback.print_exc(file=fh)
            except Exception:
                pass
        raise


if __name__ == "__main__":
    main()
