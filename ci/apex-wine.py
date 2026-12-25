#!/usr/bin/env python3
"""APEX Wine: run a Windows program without a terminal.

It lists the .exe files it can find in the places people keep them, lets you
pick one that is somewhere else, and runs it with Wine. The window is the whole
front-end: no configuration files to edit, and nothing here pretends to work
when Wine is not installed.
"""
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk

BG = "#0b1018"
CARD = "#151c2b"
FG = "#e9eef7"
DIM = "#8b93a6"
ACCENT = "#2fbf71"

CSS = """
window { background: %(bg)s; }
.h1 { font-size: 20px; font-weight: 700; color: %(fg)s; }
.k { color: %(dim)s; font-size: 12px; }
.card { background: %(card)s; border-radius: 10px; padding: 10px 14px; }
button.go { background-image: none; background-color: %(accent)s; color: #04140b;
            font-weight: 700; border-radius: 8px; padding: 7px 18px; border: none; }
button.flat2 { background-image: none; background-color: #1d2739; color: %(fg)s;
               border-radius: 8px; padding: 7px 16px; border: 1px solid #26334a; }
""" % {"bg": BG, "card": CARD, "fg": FG, "dim": DIM, "accent": ACCENT}

PLACES = ("~/Downloads", "~/Games", "~/Desktop", "~/Documents")


def wine_binary():
    for p in ("/usr/bin/wine", "/usr/bin/wine64", "/usr/bin/wine-stable"):
        if os.path.exists(p):
            return p
    return None


def find_programs(limit=40):
    found = []
    for place in PLACES:
        root = os.path.expanduser(place)
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if name.lower().endswith(".exe"):
                    path = os.path.join(dirpath, name)
                    found.append(path)
                    if len(found) >= limit:
                        return found
    return found


class WineFront:
    def __init__(self):
        self.win = Gtk.Window(title="APEX Wine")
        self.win.set_default_size(620, 460)
        self.win.set_position(Gtk.WindowPosition.CENTER)
        self.win.connect("destroy", Gtk.main_quit)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, "set_margin_" + side)(18)
        self.win.add(box)

        box.pack_start(self.label("Run a Windows program", "h1"), False, False, 0)
        self.wine = wine_binary()
        box.pack_start(self.label(
            "Wine is ready." if self.wine else "Wine is not installed on this machine.",
            "k"), False, False, 0)

        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.list)
        sw.get_style_context().add_class("card")
        box.pack_start(sw, True, True, 0)

        self.status = self.label("", "k")
        box.pack_start(self.status, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        choose = Gtk.Button(label="Choose a program...")
        choose.get_style_context().add_class("flat2")
        choose.connect("clicked", self.choose)
        row.pack_start(choose, False, False, 0)
        self.run_btn = Gtk.Button(label="Run")
        self.run_btn.get_style_context().add_class("go")
        self.run_btn.connect("clicked", self.run_selected)
        row.pack_end(self.run_btn, False, False, 0)
        box.pack_start(row, False, False, 0)

        self.refresh()
        self.win.show_all()
        if not self.wine:
            self.run_btn.set_sensitive(False)

    def label(self, text, cls, xalign=0.0):
        lb = Gtk.Label(label=text, xalign=xalign)
        lb.get_style_context().add_class(cls)
        lb.set_line_wrap(True)
        return lb

    def refresh(self):
        for child in self.list.get_children():
            child.destroy()
        programs = find_programs()
        if not programs:
            self.status.set_text("No .exe files in Downloads, Games, Desktop or Documents yet. "
                                 "Choose one from anywhere with the button below.")
            return
        for path in programs:
            row = Gtk.ListBoxRow()
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            line.pack_start(self.label(os.path.basename(path), "k"), False, False, 0)
            line.pack_start(self.label(path, "k"), True, True, 0)
            row.add(line)
            row.path = path
            self.list.add(row)
        self.list.show_all()
        self.status.set_text("%d program%s found." % (len(programs), "" if len(programs) == 1 else "s"))

    def choose(self, *_):
        dialog = Gtk.FileChooserDialog(title="Choose a Windows program",
                                       transient_for=self.win, action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        filt = Gtk.FileFilter()
        filt.set_name("Windows programs")
        filt.add_pattern("*.exe")
        dialog.add_filter(filt)
        if dialog.run() == Gtk.ResponseType.OK:
            self.run(dialog.get_filename())
        dialog.destroy()

    def run_selected(self, *_):
        row = self.list.get_selected_row()
        if row is None:
            self.status.set_text("Pick a program in the list first, or choose one.")
            return
        self.run(row.path)

    def run(self, path):
        if not self.wine:
            self.status.set_text("Wine is not installed, so nothing was started.")
            return
        try:
            subprocess.Popen([self.wine, path], start_new_session=True)
            self.status.set_text("Started %s with Wine." % os.path.basename(path))
        except Exception as exc:
            self.status.set_text("Wine could not start it: %s" % exc)


def main():
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    WineFront()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
