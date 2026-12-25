#!/usr/bin/env python3
"""APEX UPDATE: the update window.

Sidebar on the left with the mark and the product name, the work on the right:
a big percentage, a progress bar, one line saying what is happening, a Details
button that opens the real output, and a footer that says what to do with the
machine. It runs the same commands the system runs by itself; it just shows
them.
"""
import os
import re
import shutil
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

BG = "#0b1018"
SIDE = "#0d1220"
CARD = "#151c2b"
FG = "#e9eef7"
DIM = "#8b93a6"
ACCENT = "#2fbf71"

CSS = """
window { background: %(bg)s; }
.side { background: %(side)s; border-right: 1px solid #1c2537; }
.h1 { font-size: 23px; font-weight: 700; color: %(fg)s; }
.h2 { font-size: 15px; font-weight: 700; color: %(fg)s; }
.k { color: %(dim)s; font-size: 12px; }
.pct { font-size: 34px; font-weight: 700; color: %(fg)s; }
.bar trough { min-height: 10px; border-radius: 5px; background: #202b3d; }
.bar progress { min-height: 10px; border-radius: 5px; background: %(accent)s; }
button.card2 { background-image: none; background-color: %(card)s; border-radius: 10px;
               border: 1px solid #26334a; padding: 12px 16px; }
button.card2:hover { background-color: #1b2333; }
button.card2 label { color: %(fg)s; }
button.flat2 { background-image: none; background-color: #1d2739; color: %(fg)s;
               border-radius: 8px; padding: 7px 16px; border: 1px solid #26334a; }
button.go { background-image: none; background-color: %(accent)s; color: #04140b;
            font-weight: 700; border-radius: 8px; padding: 7px 18px; border: none; }
textview { background: #0f1520; color: %(fg)s; font-family: monospace; font-size: 11px; }
""" % {"bg": BG, "side": SIDE, "card": CARD, "fg": FG, "dim": DIM, "accent": ACCENT}

RUNNER = "/usr/local/bin/apex-update-run"


def label(text, cls="k", xalign=0.0, wrap=False):
    lb = Gtk.Label(label=text, xalign=xalign)
    lb.get_style_context().add_class(cls)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_max_width_chars(56)
    return lb


class Updater:
    def __init__(self):
        self.win = Gtk.Window(title="ApexOS Update")
        self.win.set_default_size(820, 560)
        self.win.set_position(Gtk.WindowPosition.CENTER)
        self.win.connect("destroy", Gtk.main_quit)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.win.add(root)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        side.get_style_context().add_class("side")
        side.set_size_request(210, -1)
        side.set_margin_top(24)
        side.set_margin_start(18)
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        mark = Gtk.Image()
        for p in ("/usr/share/icons/hicolor/256x256/apps/apex-apex.png",):
            if os.path.exists(p):
                mark.set_from_file(p)
                mark.set_pixel_size(34)
                break
        head.pack_start(mark, False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        titles.pack_start(label("Apex", "h1"), False, False, 0)
        titles.pack_start(label("Linux system", "k"), False, False, 0)
        head.pack_start(titles, False, False, 0)
        side.pack_start(head, False, False, 0)
        root.pack_start(side, False, False, 0)

        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        pane.set_margin_top(24)
        pane.set_margin_bottom(20)
        pane.set_margin_start(28)
        pane.set_margin_end(28)
        root.pack_start(pane, True, True, 0)

        pane.pack_start(label("Updating ApexOS", "h1"), False, False, 0)
        self.sub = label("Checking for updates...", "k", 0.0, True)
        pane.pack_start(self.sub, False, False, 0)

        mid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        self.pct = label("0%", "pct")
        mid.pack_start(self.pct, False, False, 0)
        self.detail = label("", "k", 0.0, True)
        mid.pack_start(self.detail, True, True, 0)
        pane.pack_start(mid, False, False, 0)

        self.bar = Gtk.ProgressBar()
        self.bar.get_style_context().add_class("bar")
        pane.pack_start(self.bar, False, False, 0)

        self.note = label("Your computer will restart if a kernel or graphics update needs it. "
                          "You can keep working while the rest installs.", "k", 0.0, True)
        pane.pack_start(self.note, False, False, 0)

        # --- Games: Steam and Wine, installed from here, on first use ---------
        games = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        games.set_margin_top(4)
        games.pack_start(label("Games", "h2"), False, False, 0)
        games.pack_start(label("Steam with Steam Play for Windows games, and Wine to run a "
                               "Windows program directly. Installed now, from this window.", "k", 0.0, True),
                         False, False, 0)
        self.games_state = label("", "k")
        games.pack_start(self.games_state, False, False, 0)
        grow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.games_btn = Gtk.Button(label="Install games")
        self.games_btn.get_style_context().add_class("go")
        self.games_btn.connect("clicked", self.install_games)
        grow.pack_start(self.games_btn, False, False, 0)
        self.open_steam = Gtk.Button(label="Open Steam")
        self.open_steam.get_style_context().add_class("flat2")
        self.open_steam.connect("clicked", lambda *_: self.launch("steam"))
        grow.pack_start(self.open_steam, False, False, 0)
        self.open_wine = Gtk.Button(label="Open Wine")
        self.open_wine.get_style_context().add_class("flat2")
        self.open_wine.connect("clicked", lambda *_: self.launch("apex-wine"))
        grow.pack_start(self.open_wine, False, False, 0)
        games.pack_start(grow, False, False, 0)
        pane.pack_start(games, False, False, 0)

        self.log = Gtk.TextView()
        self.log.set_editable(False)
        self.log.set_monospace(True)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.log)
        sw.set_no_show_all(True)
        self.sw = sw
        pane.pack_start(sw, True, True, 0)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.foot_label = label("Do not turn off your computer", "k")
        foot.pack_start(self.foot_label, False, False, 0)
        self.details = Gtk.Button(label="Details")
        self.details.get_style_context().add_class("flat2")
        self.details.connect("clicked", self.toggle_details)
        foot.pack_end(self.details, False, False, 0)
        self.restart = Gtk.Button(label="Restart")
        self.restart.get_style_context().add_class("go")
        self.restart.set_no_show_all(True)
        self.restart.connect("clicked", lambda *_: subprocess.Popen(["systemctl", "reboot"], start_new_session=True))
        foot.pack_end(self.restart, False, False, 0)
        self.close_btn = Gtk.Button(label="Close")
        self.close_btn.get_style_context().add_class("flat2")
        self.close_btn.connect("clicked", lambda *_: Gtk.main_quit())
        foot.pack_end(self.close_btn, False, False, 0)
        pane.pack_start(foot, False, False, 0)

        self.pending_games = False
        # without this the window is built and never shown: the whole update
        # window would be a button that does nothing visible
        self.win.show_all()
        self.refresh_games()
        self.sw.set_visible(False)
        self.restart.set_visible(False)
        self.close_btn.set_visible(False)
        threading.Thread(target=self.run_update, daemon=True).start()
        GLib.idle_add(self.focus_games)

    def focus_games(self):
        """The Games button is the first thing the keyboard reaches, so the
        window can be driven without a mouse."""
        if self.games_btn.get_visible():
            self.games_btn.grab_focus()
        return False

    def games_installed(self):
        return os.path.exists("/var/lib/apex/games-installed")

    def refresh_games(self):
        if self.games_installed():
            self.games_state.set_text("Installed. Steam and Wine are in the launcher.")
            self.games_btn.hide()
            self.open_steam.show()
            self.open_wine.show()
        else:
            self.games_state.set_text("Not installed yet. About 600 MB, once.")
            self.games_btn.show()
            self.open_steam.hide()
            self.open_wine.hide()

    def install_games(self, *_):
        if self.games_installed():
            self.refresh_games()
            return
        if getattr(self, "update_running", False):
            # one apt at a time: this waits for the update already on screen
            self.pending_games = True
            self.games_state.set_text("Waiting for the update above to finish, then installing.")
            return
        self.games_btn.set_sensitive(False)
        self.games_state.set_text("Installing Steam and Wine. This takes a few minutes.")
        threading.Thread(target=self.run_games, daemon=True).start()

    def run_games(self):
        argv = ["sudo", "-n", "/usr/local/bin/apex-games-install"]
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
        except Exception as exc:
            GLib.idle_add(self.games_failed, "The games installer could not start: %s" % exc)
            return
        for line in proc.stdout:
            GLib.idle_add(self.append, line)
            GLib.idle_add(self.set_progress, -1, line.strip()[:90])
        proc.wait()
        GLib.idle_add(self.games_done, proc.returncode)

    def games_done(self, code):
        self.games_btn.set_sensitive(True)
        if code == 0 and self.games_installed():
            self.refresh_games()
            self.games_state.set_text("Installed. Steam and Wine are in the launcher.")
            self.open_steam.grab_focus()
        else:
            self.games_state.set_text("The games install did not finish. The details show where it stopped.")
        return False

    def games_failed(self, text):
        self.games_btn.set_sensitive(True)
        self.games_state.set_text(text)
        return False

    def launch(self, what):
        """Start the program for real, with the settings a machine without a GPU
        needs: on a VM Steam's GPU compositing is what leaves the window black
        or never up at all."""
        out = None
        env = None
        if what == "steam":
            cmd = shutil.which("steam") or "/usr/games/steam"
            argv = [cmd]
            env = dict(os.environ)
            if not os.path.exists("/dev/dri/renderD128"):
                argv += ["-cef-disable-gpu", "-cef-disable-gpu-compositing"]
                env["LIBGL_ALWAYS_SOFTWARE"] = "1"
            try:
                out = open("/tmp/apex-steam.log", "ab")
            except OSError:
                out = None
        else:
            argv = ["apex-wine"]
        try:
            subprocess.Popen(argv, start_new_session=True, env=env,
                             stdout=out if out is not None else subprocess.DEVNULL,
                             stderr=subprocess.STDOUT if out is not None else subprocess.DEVNULL)
            self.games_state.set_text("Started %s." % ("Steam" if what == "steam" else "Wine"))
        except Exception as exc:
            self.games_state.set_text("%s could not start: %s" % (what, exc))

    def toggle_details(self, *_):
        visible = self.sw.get_visible()
        self.sw.set_visible(not visible)
        self.details.set_label("Hide details" if not visible else "Details")

    def append(self, text):
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), text)
        self.log.scroll_to_iter(buf.get_end_iter(), 0.0, False, 0.0, 0.0)

    def set_progress(self, pct, detail):
        if pct < 0:
            if detail:
                self.detail.set_text(detail)
            return
        self.pct.set_text("%d%%" % pct)
        self.bar.set_fraction(max(0.0, min(1.0, pct / 100.0)))
        if detail:
            self.detail.set_text(detail)

    def run_update(self):
        self.update_running = True
        argv = ["sudo", "-n", RUNNER] if os.path.exists("/usr/bin/sudo") else [RUNNER]
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
        except Exception as exc:
            GLib.idle_add(self.failed, "The updater could not start: %s" % exc)
            return
        total, done = 0, 0
        for line in proc.stdout:
            GLib.idle_add(self.append, line)
            low = line.lower()
            m = re.search(r"(\d+) to upgrade", low)
            if m:
                total = int(m.group(1))
                GLib.idle_add(self.set_progress, 2, "Preparing %d packages" % total)
            if low.startswith("unpacking ") or low.startswith("setting up "):
                done += 1
                pct = int(100 * done / max(total * 2, 1)) if total else min(95, done * 2)
                GLib.idle_add(self.set_progress, min(97, pct), line.strip()[:90])
        proc.wait()
        GLib.idle_add(self.finished, proc.returncode)

    def failed(self, text):
        self.sub.set_text(text)
        self.note.set_text("Nothing was changed.")
        return False

    def finished(self, code):
        self.update_running = False
        if self.pending_games:
            self.pending_games = False
            self.install_games()
        if code == 0:
            self.set_progress(100, "Everything is up to date.")
            self.sub.set_text("Your system is up to date.")
            self.foot_label.set_text("You can close this window, or restart now.")
            self.restart.show()
        else:
            self.sub.set_text("The update did not finish.")
            self.note.set_text("Nothing was replaced. The system is still the one you had; "
                               "the details show where it stopped.")
        self.close_btn.show()
        return False


def main():
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Updater()
    Gtk.main()


if __name__ == "__main__":
    main()
