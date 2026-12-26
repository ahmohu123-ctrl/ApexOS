#!/usr/bin/env python3
"""Install ApexOS: the window that runs apex-install-to-disk.

It lists the disks, says plainly that the whole disk is erased, takes a name
and a password, and then shows the installer's own output as it works. The
install itself is the shell script; this window never pretends to do it.
"""
import os
import re
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

BG = "#0b1018"
CARD = "#151c2b"
FG = "#e9eef7"
DIM = "#8b93a6"
ACCENT = "#2fbf71"
DANGER = "#e05252"

CSS = """
window { background: %(bg)s; }
.h1 { font-size: 22px; font-weight: 700; color: %(fg)s; }
.h2 { font-size: 14px; font-weight: 700; color: %(fg)s; }
.k { color: %(dim)s; font-size: 12px; }
.warn { color: %(danger)s; font-size: 13px; font-weight: 700; }
.card { background: %(card)s; border-radius: 10px; padding: 14px; }
button.go { background-image: none; background-color: %(accent)s; color: #04140b; font-weight: 700;
             border-radius: 8px; padding: 8px 18px; border: none; }
button.plain { background-image: none; background-color: #1d2739; color: %(fg)s;
               border-radius: 8px; padding: 8px 16px; border: 1px solid #26334a; }
entry { background: #0f1520; color: %(fg)s; border-radius: 6px; }
textview { background: #0f1520; color: %(fg)s; font-family: monospace; font-size: 11px; }
""" % {"bg": BG, "card": CARD, "fg": FG, "dim": DIM, "accent": ACCENT, "danger": DANGER}


def live_medium():
    """The disk the live system is running from. It must never be offered as a
    place to install: that is the USB stick in his hand."""
    try:
        with open("/proc/mounts") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) > 1 and parts[1] == "/run/live/medium":
                    return re.sub(r"\d+$", "", parts[0])
    except Exception:
        pass
    return ""


def disks():
    out = []
    skip = live_medium()
    try:
        text = subprocess.run(["lsblk", "-dpno", "NAME,SIZE,MODEL,TRAN"],
                              capture_output=True, text=True, timeout=6).stdout
    except Exception:
        return out
    for line in text.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 2 and parts[0] != skip:
            out.append((parts[0], parts[1], parts[2] if len(parts) > 2 else ""))
    return out


def label(text, cls="k", xalign=0.0, wrap=False):
    lb = Gtk.Label(label=text, xalign=xalign)
    lb.get_style_context().add_class(cls)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_max_width_chars(70)
    return lb


class Installer:
    def __init__(self):
        self.win = Gtk.Window(title="Install ApexOS")
        self.win.set_default_size(760, 620)
        self.win.set_position(Gtk.WindowPosition.CENTER)
        self.win.connect("destroy", Gtk.main_quit)
        # the desktop is one big always-on-top window of our own; without this
        # the wizard opens underneath it and the screen looks untouched
        try:
            self.win.set_keep_above(True)
        except Exception:
            pass

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(20)
        outer.set_margin_bottom(20)
        outer.set_margin_start(24)
        outer.set_margin_end(24)
        self.win.add(outer)

        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        mark = Gtk.Image()
        if os.path.exists("/usr/share/icons/hicolor/256x256/apps/apex-apex.png"):
            mark.set_from_file("/usr/share/icons/hicolor/256x256/apps/apex-apex.png")
            mark.set_pixel_size(34)
            head.pack_start(mark, False, False, 0)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.pack_start(label("Install ApexOS", "h1"), False, False, 0)
        titles.pack_start(label("ApexOS 1.0 on this computer's disk", "k"), False, False, 0)
        head.pack_start(titles, False, False, 0)
        outer.pack_start(head, False, False, 0)

        warning = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        warning.get_style_context().add_class("card")
        warning.pack_start(label("This erases the whole disk", "warn"), False, False, 0)
        warning.pack_start(label("Everything on the selected disk is destroyed: Windows, "
                                 "files, pictures, games, other systems. There is no undo and "
                                 "no going back. Copy what you need to another drive first.",
                                 "k", 0.0, True), False, False, 0)
        warning.pack_start(label("التثبيت بيمسح الهارد بالكامل. انقل ملفاتك على هارد تاني الأول.",
                                 "k", 0.0, True), False, False, 0)
        outer.pack_start(warning, False, False, 0)

        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        form.get_style_context().add_class("card")

        self.disk_combo = Gtk.ComboBoxText()
        self.disk_list = disks()
        for dev, size, model in self.disk_list:
            self.disk_combo.append_text("%s  %s  %s" % (dev, size, model))
        if self.disk_list:
            self.disk_combo.set_active(0)
        row1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row1.pack_start(label("Disk", "h2"), False, False, 0)
        row1.pack_end(self.disk_combo, False, False, 0)
        form.pack_start(row1, False, False, 0)

        self.name = Gtk.Entry()
        self.name.set_text("ahmed")
        row2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row2.pack_start(label("Your name", "h2"), False, False, 0)
        row2.pack_end(self.name, False, False, 0)
        form.pack_start(row2, False, False, 0)

        self.pass1 = Gtk.Entry()
        self.pass1.set_visibility(False)
        self.pass1.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        self.pass2 = Gtk.Entry()
        self.pass2.set_visibility(False)
        self.pass2.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        row3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row3.pack_start(label("Password", "h2"), False, False, 0)
        row3.pack_end(self.pass1, False, False, 0)
        form.pack_start(row3, False, False, 0)
        row4 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row4.pack_start(label("Repeat it", "h2"), False, False, 0)
        row4.pack_end(self.pass2, False, False, 0)
        form.pack_start(row4, False, False, 0)

        self.status = label("", "k", 0.0, True)
        form.pack_start(self.status, False, False, 0)
        outer.pack_start(form, False, False, 0)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        quit_btn = Gtk.Button(label="Cancel")
        quit_btn.get_style_context().add_class("plain")
        quit_btn.connect("clicked", lambda *_: Gtk.main_quit())
        self.go = Gtk.Button(label="Erase the disk and install")
        self.go.get_style_context().add_class("go")
        self.go.connect("clicked", self.start)
        buttons.pack_end(self.go, False, False, 0)
        buttons.pack_end(quit_btn, False, False, 0)
        outer.pack_start(buttons, False, False, 0)

        self.log = Gtk.TextView()
        self.log.set_editable(False)
        self.log.set_monospace(True)
        sw = Gtk.ScrolledWindow()
        sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        sw.add(self.log)
        outer.pack_start(sw, True, True, 0)

    def append(self, text):
        buf = self.log.get_buffer()
        buf.insert(buf.get_end_iter(), text)
        self.log.scroll_to_iter(buf.get_end_iter(), 0.0, False, 0.0, 0.0)

    def start(self, *_):
        if not self.disk_list:
            self.status.set_text("No disk was found.")
            return
        if not self.pass1.get_text() or self.pass1.get_text() != self.pass2.get_text():
            self.status.set_text("The two passwords do not match.")
            return
        idx = self.disk_combo.get_active()
        dev = self.disk_list[idx][0]
        user = self.name.get_text().strip() or "ahmed"
        self.go.set_sensitive(False)
        self.status.set_text("Installing. Do not switch the machine off.")
        argv = ["sudo", "-n", "/usr/local/bin/apex-install-to-disk",
                "--disk", dev, "--user", user,
                "--password", self.pass1.get_text(), "--yes"]
        threading.Thread(target=self.run_install, args=(argv,), daemon=True).start()

    def run_install(self, argv):
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, bufsize=1)
            for line in proc.stdout:
                GLib.idle_add(self.append, line)
            proc.wait()
            ok = proc.returncode == 0
        except Exception as exc:
            GLib.idle_add(self.append, "the installer could not run: %s\n" % exc)
            ok = False
        GLib.idle_add(self.finished, ok)

    def finished(self, ok):
        if ok:
            self.status.set_text("Done. Restart the machine, remove the USB stick, "
                                 "and it will start from the disk.")
            self.append("\nInstalled. You can restart now.\n")
        else:
            self.status.set_text("The install did not finish. The log above says where it stopped.")
        return False


def main():
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(),
        provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    inst = Installer()
    # nothing was ever shown: the window was built and Gtk.main() ran with an
    # invisible window, which is why the screen never changed
    inst.win.show_all()
    inst.win.present()
    inst.pass1.grab_focus()
    print("apex-install: window shown", flush=True)
    Gtk.main()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        text = traceback.format_exc()
        for path in ("/tmp/apex-install-gui.log", "/dev/ttyS0"):
            try:
                with open(path, "a") as fh:
                    fh.write(text)
            except Exception:
                pass
        raise
