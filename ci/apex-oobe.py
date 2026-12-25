#!/usr/bin/env python3
"""APEX welcome: the first-run experience of an installed ApexOS.

It runs from the session autostart on the first login after an install, and
never again once it has been through: the last step writes the marker file it
checks at the top. Nothing here is decoration. The language step writes the
locale the next login reads, the network step really connects through
NetworkManager, and the finish step is the only thing that sets the marker.
"""
import os
import re
import subprocess
import sys
import threading

MARK_DONE = os.path.expanduser("~/.config/apex-oobe.done")
MARK_PNG = "/usr/share/plymouth/themes/apex/mark.png"
WALL = "/usr/share/backgrounds/apex/apex-default.jpg"
CHIME = "/usr/share/sounds/apex/chime.wav"
LOG = "/tmp/apex-oobe.log"

FG = "#e9eef7"
FG_DIM = "#8b93a6"
ACCENT = "#2fbf71"

GREETING = "Hi. Let's get ApexOS ready."

CSS = """
#root { background-color: #05070c; }
#shade { background-color: rgba(5, 7, 12, 0.62); }
#card {
  background-color: rgba(13, 16, 24, 0.90);
  border: 1px solid rgba(255,255,255,0.10);
  border-radius: 14px;
  padding: 30px 40px 24px 40px;
}
#typed {
  color: %(fg)s;
  font-family: Carlito, Noto Sans Arabic, Noto Sans;
  font-size: 30px;
  font-weight: bold;
}
#caret { color: %(accent)s; font-size: 30px; font-weight: bold; }
#title { color: %(fg)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 25px; font-weight: bold; }
#sub { color: %(dim)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 13px; }
#status { color: %(dim)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 12px; }
#status.ok { color: %(accent)s; }
button.card, button.card:hover, button.card:focus, button.card:active, button.card:backdrop {
  background-image: none;
  background-color: rgba(255,255,255,0.08);
  border: 1px solid rgba(255,255,255,0.16);
  border-radius: 10px;
  padding: 12px 16px;
  box-shadow: none;
  outline: none;
  text-shadow: none;
}
button.card:hover { background-color: rgba(255,255,255,0.13); }
button.card.on, button.card.on:hover, button.card.on:focus {
  background-color: rgba(47,191,113,0.18);
  border: 1px solid %(accent)s;
}
button.card label.big { color: %(fg)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 17px; font-weight: bold; }
button.card label.small { color: %(dim)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 11px; }
button.net, button.net:hover, button.net:focus, button.net:active {
  background-image: none;
  background-color: rgba(255,255,255,0.06);
  border: 1px solid rgba(255,255,255,0.10);
  border-radius: 8px;
  padding: 8px 12px;
  box-shadow: none;
  outline: none;
  text-shadow: none;
}
button.net:hover { background-color: rgba(255,255,255,0.12); }
button.net.on { background-color: rgba(47,191,113,0.18); }
button.net label.ssid { color: %(fg)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 13px; }
button.net label.meta { color: %(dim)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 10px; }
button.pill, button.pill:hover, button.pill:focus, button.pill:active {
  background-image: none;
  background-color: %(accent)s;
  border: 1px solid %(accent)s;
  border-radius: 8px;
  padding: 7px 20px;
  box-shadow: none;
  outline: none;
  text-shadow: none;
}
button.pill:hover { background-color: #3ad482; }
button.pill label { color: #05100a; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 13px; font-weight: bold; }
button.ghost, button.ghost:hover, button.ghost:focus, button.ghost:active {
  background-image: none;
  background-color: transparent;
  border: none;
  box-shadow: none;
  outline: none;
  padding: 7px 12px;
}
button.ghost:hover { background-color: rgba(255,255,255,0.08); }
button.ghost label { color: %(dim)s; font-family: Carlito, Noto Sans Arabic, Noto Sans; font-size: 12px; }
button.ghost:hover label { color: %(fg)s; }
#dots { color: %(dim)s; font-size: 13px; }
""" % {"fg": FG, "dim": FG_DIM, "accent": ACCENT}


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(msg + "\n")
    except OSError:
        pass


def sh(cmd, timeout=20):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (out.stdout or "") + (out.stderr or "")
    except Exception as exc:
        log("command failed %s: %s" % (cmd, exc))
        return ""


def play_chime():
    for player in (["paplay"], ["aplay", "-q"]):
        if os.path.exists(CHIME) and subprocess.run(["sh", "-c", "command -v " + player[0]],
                                                    capture_output=True).returncode == 0:
            try:
                subprocess.Popen(player + [CHIME],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except Exception:
                pass


class Oobe:
    def __init__(self):
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gtk, Gdk, GLib
        self.Gtk, self.Gdk, self.GLib = Gtk, Gdk, GLib
        # English lays out left to right, Arabic right to left, and the choice
        # is the language itself rather than whatever catalogue gettext finds
        arabic = os.environ.get("LANG", "").startswith("ar")
        Gtk.Widget.set_default_direction(
            Gtk.TextDirection.RTL if arabic else Gtk.TextDirection.LTR)

        self.lang = "en"
        self.language_applied = False
        self.ssid = ""
        self.typed = ""
        self.char = 0

        self.win = Gtk.Window()
        self.win.set_decorated(False)
        self.win.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
        self.win.fullscreen()
        self.win.set_name("root")
        self.win.connect("key-press-event", self.on_key)

        provider = Gtk.CssProvider()
        provider.connect("parsing-error", lambda _p, sec, err: log("css: %s" % err.message))
        provider.load_from_data(CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # the wallpaper he picked, dimmed, with the card floating over it
        overlay = Gtk.Overlay()
        self.win.add(overlay)
        bg = Gtk.Image()
        if os.path.exists(WALL):
            pix = GdkPixbuf_from_file(WALL, self.win)
            if pix is not None:
                bg.set_from_pixbuf(pix)
        bg.set_hexpand(True)
        bg.set_vexpand(True)
        overlay.add(bg)
        shade = Gtk.EventBox()
        shade.set_name("shade")
        shade.set_hexpand(True)
        shade.set_vexpand(True)
        overlay.add_overlay(shade)
        shade.set_can_focus(False)

        # the spark field sits under the card, so the card keeps every click
        self.spark_area = self.build_sparks()
        overlay.add_overlay(self.spark_area)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_transition_duration(420)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card.set_name("card")
        self.card = card
        self.mark_pix = None
        if os.path.exists(MARK_PNG):
            try:
                from gi.repository import GdkPixbuf
                self.mark_pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(MARK_PNG, 44, 44, True)
            except Exception as exc:
                log("mark failed: %s" % exc)
        card.pack_start(self.build_mark(), False, False, 0)
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        card.set_size_request(560, -1)
        card.add(self.stack)

        self.footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.dots = Gtk.Label(label="")
        self.dots.set_name("dots")
        self.footer.pack_start(self.dots, False, False, 0)
        spacer = Gtk.Box()
        self.footer.pack_start(spacer, True, True, 0)
        self.back = self.button("Back", "flat", self.go_back)
        self.next = self.button("Next", "go", self.go_next)
        self.footer.pack_end(self.next, False, False, 0)
        self.footer.pack_end(self.back, False, False, 0)
        card.pack_end(self.footer, False, False, 0)

        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        holder.set_halign(Gtk.Align.CENTER)
        holder.set_valign(Gtk.Align.CENTER)
        holder.pack_start(card, False, False, 0)
        overlay.add_overlay(holder)

        self.pages = [self.page_welcome(), self.page_language(), self.page_network(), self.page_done()]
        for page in self.pages:
            self.stack.add(page)

        self.stack.connect("notify::visible-child", self.transition_vfx)

        self.win.show_all()
        self.win.connect("destroy", Gtk.main_quit)
        self.update_chrome()
        play_chime()
        self.GLib.timeout_add(55, self.tick_typing)

    # ---- small helpers -----------------------------------------------------
    def button(self, label, cls, cb):
        """A pill, a ghost, or a card: a real button, styled for every state so
        the desktop theme cannot repaint it into something else."""
        Gtk = self.Gtk
        b = Gtk.Button(label=label)
        b.get_style_context().add_class({"go": "pill", "flat": "ghost"}.get(cls, cls))
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.connect("clicked", lambda *_: cb())
        return b

    def label(self, text, name=None, cls=None):
        Gtk = self.Gtk
        lab = Gtk.Label(label=text)
        if name:
            lab.set_name(name)
        if cls:
            lab.get_style_context().add_class(cls)
        lab.set_xalign(0.0)
        lab.set_line_wrap(True)
        return lab

    def heading(self, title, sub):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(self.label(title, "title"), False, False, 0)
        box.pack_start(self.label(sub, "sub"), False, False, 0)
        return box

    # ---- page 1: the greeting types itself out -----------------------------
    def page_welcome(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        page.set_valign(Gtk.Align.CENTER)
        self.typed_label = self.label("", "typed")
        self.caret = self.label("\u258c", "caret")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        row.set_halign(Gtk.Align.START)
        row.pack_start(self.typed_label, False, False, 0)
        row.pack_start(self.caret, False, False, 0)
        page.pack_start(row, False, False, 6)
        self.welcome_sub = self.label("", "sub")
        page.pack_start(self.welcome_sub, False, False, 0)
        self.caret_on = True
        self.GLib.timeout_add(520, self.blink)
        return page

    # ---- light VFX: cheap, drawn in Cairo, and it stops when the welcome is --
    def build_mark(self):
        """The mark with a slow glow behind it: three translucent discs whose
        alpha follows a sine at 20fps. No blur, no offscreen buffer, nothing
        scaled per frame, so an Intel HD 4000 does not notice it."""
        Gtk = self.Gtk
        self.glow_phase = 0.0
        area = Gtk.DrawingArea()
        area.set_size_request(44 + 26, 44 + 26)
        area.set_halign(Gtk.Align.START)
        area.connect("draw", self.draw_mark)
        self.mark_area = area
        self.GLib.timeout_add(50, self.tick_glow)
        return area

    def tick_glow(self):
        area = getattr(self, "mark_area", None)
        if area is None or not area.get_realized():
            return False
        self.glow_phase += 0.085
        area.queue_draw()
        return True

    def draw_mark(self, widget, cr):
        import math
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        cx, cy = w / 2.0, h / 2.0
        pulse = 0.5 + 0.5 * math.sin(self.glow_phase)
        for base, alpha in ((17.0, 0.22), (22.0, 0.14), (28.0, 0.08)):
            cr.set_source_rgba(0.184, 0.749, 0.443, alpha * (0.40 + 0.60 * pulse))
            cr.arc(cx, cy, base + 3.0 * pulse, 0.0, 2.0 * math.pi)
            cr.fill()
        if self.mark_pix is not None:
            self.Gdk.cairo_set_source_pixbuf(cr, self.mark_pix, cx - 22.0, cy - 22.0)
            cr.paint()
        return False

    def build_sparks(self):
        Gtk = self.Gtk
        self.sparks = []
        self.spark_running = False
        area = Gtk.DrawingArea()
        area.set_hexpand(True)
        area.set_vexpand(True)
        area.set_can_focus(False)
        area.connect("draw", self.draw_sparks)
        return area

    def draw_sparks(self, widget, cr):
        import math
        if not self.sparks:
            return False
        for s in self.sparks:
            fade = 1.0 - (s["age"] / s["life"])
            if fade <= 0.0:
                continue
            cr.set_source_rgba(0.26, 0.88, 0.58, 0.72 * fade)
            cr.arc(s["x"], s["y"], s["r"] * (0.6 + 0.4 * fade), 0.0, 2.0 * math.pi)
            cr.fill()
        return False

    def burst(self):
        """A short spark field across the card, thrown out on a step change and
        gone in under a second."""
        import math
        import random
        w = self.win.get_allocated_width() or 1344
        h = self.win.get_allocated_height() or 756
        self.sparks = []
        for _ in range(34):
            angle = random.uniform(0.0, 2.0 * math.pi)
            speed = random.uniform(70.0, 230.0)
            self.sparks.append({
                "x": w / 2.0 + random.uniform(-150.0, 150.0),
                "y": h / 2.0 + random.uniform(-110.0, 110.0),
                "vx": math.cos(angle) * speed,
                "vy": math.sin(angle) * speed,
                "life": random.uniform(0.40, 0.85),
                "age": 0.0,
                "r": random.uniform(1.1, 2.6)})
        if not self.spark_running:
            self.spark_running = True
            self.GLib.timeout_add(33, self.tick_sparks)

    def tick_sparks(self):
        dt = 0.033
        alive = []
        for s in self.sparks:
            s["age"] += dt
            if s["age"] >= s["life"]:
                continue
            s["x"] += s["vx"] * dt
            s["y"] += s["vy"] * dt
            s["vy"] += 130.0 * dt
            alive.append(s)
        self.sparks = alive
        if self.spark_area.get_realized():
            self.spark_area.queue_draw()
        if not self.sparks:
            self.spark_running = False
            return False
        return True

    def transition_vfx(self, *_):
        """The spark field and one soft fade on the card, on the same step
        change; the stack itself slides."""
        self.burst()
        self.fade_step = 0
        if not getattr(self, "fade_running", False):
            self.fade_running = True
            self.GLib.timeout_add(28, self.tick_fade)

    def tick_fade(self):
        self.fade_step += 1
        self.card.set_opacity(min(1.0, 0.55 + 0.45 * (self.fade_step / 8.0)))
        if self.fade_step >= 8:
            self.fade_running = False
            return False
        return True

    def blink(self):
        self.caret_on = not self.caret_on
        self.caret.set_opacity(1.0 if self.caret_on else 0.0)
        return True

    def tick_typing(self):
        if self.stack.get_visible_child() is not self.pages[0]:
            return False
        if self.char < len(GREETING):
            self.char += 1
            self.typed_label.set_text(GREETING[:self.char])
            return True
        self.welcome_sub.set_text("A minute of setup, then it is yours.")
        self.next.grab_focus()
        self.GLib.timeout_add(1400, self.auto_advance)
        return False

    def auto_advance(self):
        if self.stack.get_visible_child() is self.pages[0]:
            self.go_next()
        return False

    # ---- page 2: language --------------------------------------------------
    def page_language(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        page.pack_start(self.heading("Choose your language",
                                     "The desktop and the browser open in it. The language chip on the bar switches it later."),
                        False, False, 0)
        self.lang_buttons = {}
        for code, big, small in (("en", "English", "United States"),
                                 ("ar", "\u0627\u0644\u0639\u0631\u0628\u064a\u0629", "\u0645\u0635\u0631")):
            b = Gtk.Button()
            b.get_style_context().add_class("card")
            b.set_relief(Gtk.ReliefStyle.NONE)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            inner.pack_start(self.label(big, None, "big"), False, False, 0)
            inner.pack_start(self.label(small, None, "small"), False, False, 0)
            b.add(inner)
            b.connect("clicked", lambda _w, c=code: self.pick_language(c))
            self.lang_buttons[code] = b
            page.pack_start(b, False, False, 0)
        self.lang_note = self.label("", "status")
        page.pack_start(self.lang_note, False, False, 4)
        self.pick_language("en", apply=False)
        return page

    def pick_language(self, code, apply=True):
        self.lang = code
        for c, b in self.lang_buttons.items():
            ctx = b.get_style_context()
            if c == code:
                ctx.add_class("on")
            else:
                ctx.remove_class("on")
        if apply:
            out = sh(["/usr/local/bin/apex-lang", "ar" if code == "ar" else "en"])
            self.language_applied = True
            self.lang_note.set_text("Language set to %s for the next login."
                                    % ("Arabic" if code == "ar" else "English"))
            log("apex-lang: " + out.strip()[:200])

    # ---- page 3: network ---------------------------------------------------
    def page_network(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.pack_start(self.heading("Connect to a network",
                                     "Pick a Wi-Fi network and it connects now, not after a reboot."),
                        False, False, 0)
        self.net_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.pack_start(self.net_list, False, False, 0)
        self.net_status = self.label("Looking for networks\u2026", "status")
        page.pack_start(self.net_status, False, False, 0)
        self.pw_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pw_entry = Gtk.Entry()
        self.pw_entry.set_visibility(False)
        self.pw_entry.set_placeholder_text("Password")
        self.pw_entry.set_hexpand(True)
        self.pw_entry.connect("activate", lambda *_: self.connect_selected())
        self.pw_row.pack_start(self.pw_entry, True, True, 0)
        self.pw_row.pack_start(self.button("Connect", "go", self.connect_selected), False, False, 0)
        self.pw_row.hide()
        page.pack_start(self.pw_row, False, False, 0)
        self.skip = self.button("Skip for now", "flat", self.go_next)
        page.pack_start(self.skip, False, False, 0)
        self.GLib.timeout_add(400, self.scan_wifi)
        return page

    def scan_wifi(self):
        threading.Thread(target=self._scan, daemon=True).start()
        return False

    def _scan(self):
        self.GLib.idle_add(self.pw_row.hide)
        out = sh(["nmcli", "-t", "--escape", "no", "-f", "DEVICE,TYPE", "device"])
        has_wifi = any(line.strip().endswith(":wifi") for line in out.splitlines())
        if not has_wifi:
            self.GLib.idle_add(self.net_status.set_text, "No Wi-Fi hardware on this machine.")
            return
        listing = sh(["nmcli", "-t", "--escape", "no", "-f", "SSID,SIGNAL,SECURITY",
                      "device", "wifi", "list", "--rescan", "yes"], timeout=40)
        seen = {}
        for line in listing.splitlines():
            if not line.strip():
                continue
            parts = line.rsplit(":", 2)
            if len(parts) < 3:
                continue
            ssid, signal, security = parts[0].strip(), parts[1].strip(), parts[2].strip()
            if not ssid or ssid in seen:
                continue
            try:
                seen[ssid] = (int(signal), security)
            except ValueError:
                continue
        self.GLib.idle_add(self.fill_networks, seen)

    def fill_networks(self, seen):
        Gtk = self.Gtk
        for child in self.net_list.get_children():
            child.destroy()
        if not seen:
            self.net_status.set_text("No Wi-Fi networks in range. Plug in a cable, or skip this.")
            return
        self.net_status.set_text("%d network%s in range." % (len(seen), "" if len(seen) == 1 else "s"))
        for ssid, (signal, security) in sorted(seen.items(), key=lambda kv: -kv[1][0])[:6]:
            row = Gtk.Button()
            row.get_style_context().add_class("net")
            row.set_relief(Gtk.ReliefStyle.NONE)
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            bars = "\u2582\u2584\u2586\u2588"[:max(1, min(4, signal // 25 + 1))]
            inner.pack_start(self.label(bars, None, "meta"), False, False, 0)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            col.pack_start(self.label(ssid, None, "ssid"), False, False, 0)
            col.pack_start(self.label(("Secured" if security and security != "--" else "Open"),
                                      None, "meta"), False, False, 0)
            inner.pack_start(col, True, True, 0)
            row.add(inner)
            row.connect("clicked", lambda _w, s=ssid, sec=security: self.choose_network(s, sec))
            self.net_list.pack_start(row, False, False, 0)
        self.net_list.show_all()
        self.pw_row.hide()

    def choose_network(self, ssid, security):
        self.ssid = ssid
        secured = bool(security) and security != "--"
        if secured:
            self.pw_row.show_all()
            self.pw_entry.set_text("")
            self.pw_entry.grab_focus()
            self.net_status.set_text("Enter the password for %s." % ssid)
        else:
            self.connect_selected()

    def connect_selected(self):
        ssid = self.ssid
        if not ssid:
            return
        self.net_status.set_text("Connecting to %s\u2026" % ssid)
        password = self.pw_entry.get_text()
        threading.Thread(target=self._connect, args=(ssid, password), daemon=True).start()

    def _connect(self, ssid, password):
        cmd = ["nmcli", "device", "wifi", "connect", ssid]
        if password:
            cmd += ["password", password]
        out = sh(cmd, timeout=60)
        ok = "successfully activated" in out.lower()
        self.GLib.idle_add(self.net_result, ok, ssid, out)

    def net_result(self, ok, ssid, out):
        log("nmcli connect %s: %s" % (ssid, out.strip()[:300]))
        if ok:
            self.net_status.get_style_context().add_class("ok")
            self.net_status.set_text("Connected to %s." % ssid)
            self.pw_row.hide()
            self.next.grab_focus()
        else:
            self.net_status.get_style_context().remove_class("ok")
            self.net_status.set_text("Could not connect to %s. Try again, or skip." % ssid)

    # ---- page 4: done ------------------------------------------------------
    def page_done(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        page.pack_start(self.heading("You're all set", "ApexOS is ready. This is the last screen of setup."),
                        False, False, 0)
        self.done_summary = self.label("", "status")
        page.pack_start(self.done_summary, False, False, 0)
        page.pack_start(self.button("Get started", "go", self.finish), False, False, 6)
        return page

    def finish(self):
        try:
            os.makedirs(os.path.dirname(MARK_DONE), exist_ok=True)
            with open(MARK_DONE, "w", encoding="utf-8") as fh:
                fh.write("done %s\n" % subprocess.run(["date", "-u"], capture_output=True,
                                                       text=True).stdout.strip())
        except OSError as exc:
            log("could not write the marker: %s" % exc)
        log("welcome finished, language=%s network=%s" % (self.lang, self.ssid or "none"))
        self.win.hide()
        current = os.environ.get("LANG", "en_US.UTF-8")
        wants_restart = (self.lang == "ar" and not current.startswith("ar")) or \
                        (self.lang == "en" and current.startswith("ar"))
        if wants_restart:
            # the session has to start again for the new language to take hold;
            # autologin brings it straight back, this time in Arabic or English
            self.GLib.timeout_add(400, lambda: (sh(["xfce4-session-logout", "--logout", "--fast"]), False)[1])
            self.GLib.timeout_add(1200, lambda: (self.Gtk.main_quit(), False)[1])
        else:
            self.Gtk.main_quit()

    # ---- chrome ------------------------------------------------------------
    def on_key(self, _w, event):
        # nothing closes this by accident: no Escape, no titlebar
        if event.keyval == self.Gdk.KEY_Escape:
            return True
        if event.keyval in (self.Gdk.KEY_Return, self.Gdk.KEY_KP_Enter):
            if self.stack.get_visible_child() is self.pages[-1]:
                self.finish()
            else:
                self.go_next()
            return True
        return False

    def update_chrome(self):
        idx = self.pages.index(self.stack.get_visible_child())
        marks = []
        for i in range(len(self.pages)):
            marks.append("\u25cf" if i == idx else "\u25cb")
        self.dots.set_text("  ".join(marks))
        self.back.set_sensitive(idx > 0)
        self.back.set_opacity(1.0 if idx > 0 else 0.35)
        last = idx == len(self.pages) - 1
        self.next.set_visible(not last)
        self.next.set_label("Next")
        if idx == 2:
            self.next.set_label("Continue")
        if last:
            self.done_summary.set_text("Language: %s    Network: %s"
                                       % ("Arabic" if self.lang == "ar" else "English",
                                          self.ssid or "not connected"))

    def go_next(self):
        idx = self.pages.index(self.stack.get_visible_child())
        if idx == 1 and not self.language_applied:
            self.pick_language(self.lang)
        if idx >= len(self.pages) - 1:
            return
        self.stack.set_visible_child(self.pages[idx + 1])
        self.update_chrome()

    def go_back(self):
        idx = self.pages.index(self.stack.get_visible_child())
        if idx == 0:
            return
        self.stack.set_visible_child(self.pages[idx - 1])
        self.update_chrome()


def GdkPixbuf_from_file(path, win):
    """Scale the wallpaper to the screen and hand back a pixbuf."""
    try:
        from gi.repository import GdkPixbuf
        screen = win.get_screen()
        w = screen.get_width()
        h = screen.get_height()
        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, w, h, False)
        return pix
    except Exception as exc:
        log("wallpaper failed: %s" % exc)
        return None


def main():
    if os.path.exists(MARK_DONE):
        log("already done, nothing to do")
        return 0
    if os.path.exists("/run/live"):
        # the live medium is not an installed system: the welcome belongs to
        # the first boot after install, not to the stick
        log("live session, welcome stays quiet")
        return 0
    if not os.environ.get("DISPLAY"):
        log("no display, welcome stays quiet")
        return 0
    log("starting welcome")
    try:
        app = Oobe()
    except Exception as exc:
        import traceback
        log("could not start: %s\n%s" % (exc, traceback.format_exc()))
        return 0
    app.Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
