#!/bin/bash
# Fills config/includes.chroot before live-build runs.
# Runs from the repo root on the build host, inside the build container.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INC="$ROOT/config/includes.chroot"
ASSET_BASE="https://raw.githubusercontent.com/ahmohu123-ctrl/ApexClient/main/assets"

say() { printf '  [provision] %s\n' "$*"; }

XF="$INC/etc/xdg/xfce4/xfconf/xfce-perchannel-xml"
PLY="$INC/usr/share/plymouth/themes/apex"

mkdir -p "$INC/usr/share/backgrounds/apex" "$PLY" \
         "$INC/usr/share/fonts/truetype/inter" \
         "$INC/usr/share/icons/hicolor" \
         "$XF" "$INC/etc/xdg/autostart" "$INC/etc/xdg/picom" \
         "$INC/etc/lightdm/lightdm.conf.d" \
         "$INC/etc/systemd/system/graphical.target.wants" \
         "$INC/etc/default" "$INC/usr/local/bin" "$INC/usr/share/applications" \
         "$INC/etc/apt/apt.conf.d" "$INC/etc/sudoers.d" "$INC/opt/apex"

# --- brand assets, taken from the launcher's own repository ---
say "fetching brand assets"
curl -fsSL "$ASSET_BASE/logo-mark.png" -o "$PLY/mark.png"
for w in 400 500 600 700; do
  curl -fsSL "$ASSET_BASE/fonts/inter-$w.ttf" -o "$INC/usr/share/fonts/truetype/inter/inter-$w.ttf"
done

# --- every image in the image: wallpaper, app tiles, boot splash ---
say "drawing assets"
python3 "$ROOT/ci/make-assets.py" \
  "$INC/usr/share/backgrounds/apex/apex-wallpaper.png" \
  "$PLY/mark.png" \
  "$PLY" \
  "$INC/usr/share/themes/APEX"

cat > "$PLY/apex.plymouth" <<'EOF'
[Plymouth Theme]
Name=APEX
Description=APEX OS boot splash
ModuleName=script

[script]
ImageDir=/usr/share/plymouth/themes/apex
ScriptFile=/usr/share/plymouth/themes/apex/apex.script
EOF

cat > "$PLY/apex.script" <<'EOF'
# APEX boot splash: the mark, a thin line that fills as the boot proceeds.
# Every frame is a file, so nothing is drawn at runtime and nothing can stall.

bg = Image("bg.png");
logo = Image("logo.png");
track = Image("track.png");

screen_w = Window.GetWidth();
screen_h = Window.GetHeight();

bg_sprite = Sprite(bg, -10000);

logo_x = screen_w / 2 - logo.GetWidth() / 2;
logo_y = screen_h / 2 - logo.GetHeight() / 2 - 30;
logo_sprite = Sprite(logo);
logo_sprite.SetX(logo_x);
logo_sprite.SetY(logo_y);

bar_x = screen_w / 2 - track.GetWidth() / 2;
bar_y = logo_y + logo.GetHeight() + 42;

track_sprite = Sprite(track);
track_sprite.SetX(bar_x);
track_sprite.SetY(bar_y);

bar_sprite = Sprite(Image("bar_00.png"));
bar_sprite.SetX(bar_x);
bar_sprite.SetY(bar_y);

refresh = fun () {
  p = Plymouth.GetProgress();
  if (p < 0) p = 0;
  if (p > 0.95) { bar_sprite.SetImage(Image("bar_19.png")); }
  else if (p > 0.90) { bar_sprite.SetImage(Image("bar_18.png")); }
  else if (p > 0.85) { bar_sprite.SetImage(Image("bar_17.png")); }
  else if (p > 0.80) { bar_sprite.SetImage(Image("bar_16.png")); }
  else if (p > 0.75) { bar_sprite.SetImage(Image("bar_15.png")); }
  else if (p > 0.70) { bar_sprite.SetImage(Image("bar_14.png")); }
  else if (p > 0.65) { bar_sprite.SetImage(Image("bar_13.png")); }
  else if (p > 0.60) { bar_sprite.SetImage(Image("bar_12.png")); }
  else if (p > 0.55) { bar_sprite.SetImage(Image("bar_11.png")); }
  else if (p > 0.50) { bar_sprite.SetImage(Image("bar_10.png")); }
  else if (p > 0.45) { bar_sprite.SetImage(Image("bar_09.png")); }
  else if (p > 0.40) { bar_sprite.SetImage(Image("bar_08.png")); }
  else if (p > 0.35) { bar_sprite.SetImage(Image("bar_07.png")); }
  else if (p > 0.30) { bar_sprite.SetImage(Image("bar_06.png")); }
  else if (p > 0.25) { bar_sprite.SetImage(Image("bar_05.png")); }
  else if (p > 0.20) { bar_sprite.SetImage(Image("bar_04.png")); }
  else if (p > 0.15) { bar_sprite.SetImage(Image("bar_03.png")); }
  else if (p > 0.10) { bar_sprite.SetImage(Image("bar_02.png")); }
  else if (p > 0.05) { bar_sprite.SetImage(Image("bar_01.png")); }
  else { bar_sprite.SetImage(Image("bar_00.png")); }
};

Plymouth.SetRefreshFunction(refresh);
EOF

# --- desktop look ---
say "writing the desktop look"

cat > "$XF/xsettings.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xsettings" version="1.0">
  <property name="Net" type="empty">
    <property name="ThemeName" type="string" value="Arc-Dark"/>
    <property name="IconThemeName" type="string" value="Papirus-Dark"/>
  </property>
  <property name="Gtk" type="empty">
    <property name="FontName" type="string" value="Carlito 10"/>
    <property name="MonospaceFontName" type="string" value="DejaVu Sans Mono 10"/>
    <property name="CursorThemeName" type="string" value="Adwaita"/>
  </property>
  <property name="Xft" type="empty">
    <property name="Antialias" type="int" value="1"/>
    <property name="HintStyle" type="string" value="hintslight"/>
    <property name="RGBA" type="int" value="1"/>
  </property>
</channel>
EOF

cat > "$XF/xfwm4.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfwm4" version="1.0">
  <property name="general" type="empty">
    <property name="theme" type="string" value="APEX"/>
    <property name="title_font" type="string" value="Carlito Bold 9"/>
    <property name="title_alignment" type="string" value="center"/>
    <property name="use_compositing" type="bool" value="false"/>
    <property name="button_layout" type="string" value="|HMC"/>
    <property name="double_click_action" type="string" value="maximize"/>
    <property name="snap_to_border" type="bool" value="true"/>
    <property name="workspace_count" type="int" value="1"/>
  </property>
</channel>
EOF

cat > "$XF/xfdesktop.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfdesktop" version="1.0">
  <property name="backdrop" type="empty">
    <property name="screen0" type="empty">
      <property name="monitor0" type="empty">
        <property name="image-path" type="string" value="/usr/share/backgrounds/apex/apex-default.jpg"/>
        <property name="image-style" type="int" value="5"/>
        <property name="image-show" type="bool" value="true"/>
        <property name="workspace0" type="empty">
          <property name="last-image" type="string" value="/usr/share/backgrounds/apex/apex-default.jpg"/>
          <property name="image-style" type="int" value="5"/>
          <property name="color-style" type="int" value="0"/>
        </property>
      </property>
      <property name="monitorVirtual-1" type="empty">
        <property name="image-path" type="string" value="/usr/share/backgrounds/apex/apex-default.jpg"/>
        <property name="image-style" type="int" value="5"/>
        <property name="image-show" type="bool" value="true"/>
        <property name="workspace0" type="empty">
          <property name="last-image" type="string" value="/usr/share/backgrounds/apex/apex-default.jpg"/>
          <property name="image-style" type="int" value="5"/>
          <property name="color-style" type="int" value="0"/>
        </property>
      </property>
    </property>
  </property>
  <property name="menu" type="empty">
    <property name="show-applications" type="bool" value="true"/>
    <property name="show-icons" type="bool" value="false"/>
  </property>
  <property name="desktop-icons" type="empty">
    <property name="show-home" type="bool" value="false"/>
    <property name="show-filesystem" type="bool" value="false"/>
    <property name="show-removable" type="bool" value="false"/>
    <property name="show-trash" type="bool" value="false"/>
    <property name="file-icon-size" type="uint" value="48"/>
  </property>
</channel>
EOF

# --- compositor: rounded corners, soft fades, a few tens of megabytes ---
say "writing the compositor"
cat > "$INC/etc/xdg/picom/picom.conf" <<'EOF'
backend = "xrender";
vsync = false;
shadow = true;
shadow-radius = 14;
shadow-opacity = 0.32;
shadow-offset-x = -9;
shadow-offset-y = -9;
corner-radius = 10;
fading = true;
fade-in-step = 0.06;
fade-out-step = 0.06;
fade-delta = 8;
inactive-opacity = 1.0;
frame-opacity = 1.0;
blur-background = false;
detect-rounded-corners = true;
EOF


# --- the same settings in the live user's own profile ---
mkdir -p "$INC/etc/skel/.config/xfce4"
cp -r "$INC/etc/xdg/xfce4/xfconf" "$INC/etc/skel/.config/xfce4/xfconf"

# --- login screen: straight into the session on a live image ---
say "writing the login screen"
cat > "$INC/etc/lightdm/lightdm.conf" <<'EOF'
[Seat:*]
autologin-user=apex
autologin-user-timeout=0
autologin-session=xfce
user-session=xfce
greeter-session=lightdm-gtk-greeter
greeter-hide-users=false
EOF

cat > "$INC/etc/lightdm/lightdm.conf.d/50-apex.conf" <<'EOF'
[Seat:*]
autologin-user=apex
autologin-user-timeout=0
autologin-session=xfce
user-session=xfce
greeter-session=lightdm-gtk-greeter
EOF

cat > "$INC/etc/lightdm/lightdm-gtk-greeter.conf" <<'EOF'
[greeter]
background=/usr/share/backgrounds/apex/apex-default.jpg
theme-name=Arc-Dark
icon-theme-name=Papirus-Dark
font-name=Carlito 11
xft-antialias=true
xft-hintstyle=hintslight
indicators=~host;~clock
EOF

# --- the one application: Brave, from its own .deb ---
say "fetching Brave"
mkdir -p "$INC/opt/apex"
PKGS_URL="https://brave-browser-apt-release.s3.brave.com/dists/stable/main/binary-amd64/Packages"
curl -fsSL "$PKGS_URL" -o /tmp/brave-packages.txt
deb_url() { # package name -> Filename of its newest version
  awk -v want="Package: $1" '
    $0 == want {found=1; next}
    found && /^Filename:/ {print $2; exit}
  ' /tmp/brave-packages.txt
}
BRAVE_DEB=$(deb_url brave-browser)
KEYRING_DEB=$(deb_url brave-keyring)
[ -n "$BRAVE_DEB" ] || { echo "brave-browser not found in the index" >&2; exit 1; }
[ -n "$KEYRING_DEB" ] || { echo "brave-keyring not found in the index" >&2; exit 1; }
say "brave: $BRAVE_DEB"
curl -fsSL "https://brave-browser-apt-release.s3.brave.com/$BRAVE_DEB" -o "$INC/opt/apex/brave-browser.deb"
curl -fsSL "https://brave-browser-apt-release.s3.brave.com/$KEYRING_DEB" -o "$INC/opt/apex/brave-keyring.deb"
echo "$BRAVE_DEB" > "$INC/etc/apex-brave-source"

# --- the shell: launcher card, bottom bar, status cluster ---
say "installing the shell"
cat > "$INC/usr/share/applications/apex-shell.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=APEX OS
Comment=Launcher, dock and status
Exec=apex-shell
Icon=apex-apex
Terminal=false
Categories=System;
EOF

# one autostart entry, no OnlyShowIn filter: the shell, the wallpaper and the
# compositor are started by our own script so nothing can filter them out
cat > "$INC/etc/xdg/autostart/apex-session.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=APEX session
Exec=/usr/local/bin/apex-session-start
X-GNOME-Autostart-Phase=Desktop
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

cat > "$INC/usr/local/bin/apex-session-start" <<'EOF'
#!/bin/sh
# Starts the APEX desktop. Order matters: the shell first, so a later step that
# fails cannot leave the desktop without it. Everything it does is traced into
# /tmp/apex-session.log, and the boot report reads that file.
exec >/tmp/apex-session.log 2>&1
set -x
WP=/usr/share/backgrounds/apex/apex-default.jpg

pgrep -f '[a]pex-shell' >/dev/null 2>&1 || setsid apex-shell >/tmp/apex-shell.log 2>&1 &
sleep 1
pgrep -x picom >/dev/null 2>&1 || setsid picom --config /etc/xdg/picom/picom.conf >/tmp/apex-picom.log 2>&1 &
sleep 1

# the monitors this machine actually has, so the wallpaper lands on the right
# property: xfdesktop reads last-image per monitor per workspace
MONS=$(xrandr --listmonitors 2>/dev/null | awk 'NR>1 {print $4}' | sed 's/[*+]$//' | tr '\n' ' ')
[ -n "$MONS" ] || MONS="monitor0 monitorVirtual-1 monitorVirtual0 monitorLVDS-1"
echo "monitors: $MONS"
for mon in $MONS monitor0 monitorVirtual-1 monitorVirtual0 monitorLVDS-1; do
  for ws in workspace0 workspace1 workspace2 workspace3; do
    xfconf-query -c xfdesktop -p "/backdrop/screen0/$mon/$ws/last-image" -s "$WP" --create -t string 2>/dev/null || true
    xfconf-query -c xfdesktop -p "/backdrop/screen0/$mon/$ws/image-style" -s 5 --create -t int 2>/dev/null || true
  done
  xfconf-query -c xfdesktop -p "/backdrop/screen0/$mon/image-path" -s "$WP" --create -t string 2>/dev/null || true
  xfconf-query -c xfdesktop -p "/backdrop/screen0/$mon/image-style" -s 5 --create -t int 2>/dev/null || true
  xfconf-query -c xfdesktop -p "/backdrop/screen0/$mon/image-show" -s true --create -t bool 2>/dev/null || true
done
for p in $(xfconf-query -c xfdesktop -p /backdrop/screen0 -l 2>/dev/null | grep -E 'image-path$|last-image$'); do
  xfconf-query -c xfdesktop -p "$p" -s "$WP" 2>/dev/null || true
done
for k in show-home show-filesystem show-removable show-trash; do
  xfconf-query -c xfdesktop -p "/desktop-icons/$k" -s false --create -t bool 2>/dev/null || true
done
xfdesktop --reload 2>/dev/null || true
pgrep -a -f '[a]pex-shell|[p]icom' || true
EOF
chmod 0755 "$INC/usr/local/bin/apex-session-start"

install -m 0755 "$ROOT/ci/apex-shell.py" "$INC/usr/local/bin/apex-shell"

# --- his wallpaper is the default background: desktop and greeter alike ---
base64 -d "$ROOT/assets/apex-default.b64" > "$INC/usr/share/backgrounds/apex/apex-default.jpg"
chmod 0644 "$INC/usr/share/backgrounds/apex/apex-default.jpg"

# --- Settings: our own app, Windows-shaped, every value read from the machine ---
say "installing Settings"
install -m 0755 "$ROOT/ci/apex-settings.py" "$INC/usr/local/bin/apex-settings"
cat > "$INC/usr/share/applications/apex-settings.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Settings
Comment=System, storage, display, sound, network, language
Exec=apex-settings
Icon=preferences-system
Terminal=false
Categories=System;Settings;
Keywords=settings;control;panel;
EOF

cat > "$INC/etc/apex-release" <<'EOF'
ApexOS 1.0 (Apex)
EOF

# --- updates: the security archive is configured, and security patches
#     install themselves. Nothing here needs a terminal.
say "configuring updates"
mkdir -p "$INC/etc/apt/apt.conf.d"
cat > "$INC/etc/apt/sources.list" <<'EOF'
deb http://deb.debian.org/debian bookworm main contrib non-free non-free-firmware
deb http://deb.debian.org/debian bookworm-updates main contrib non-free non-free-firmware
deb http://security.debian.org/debian-security bookworm-security main contrib non-free non-free-firmware
EOF

cat > "$INC/etc/apt/apt.conf.d/51apex-unattended" <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::Download-Upgradeable-Packages "1";
APT::Periodic::AutocleanInterval "7";
EOF

cat > "$INC/etc/apt/apt.conf.d/50unattended-upgrades-apex" <<'EOF'
Unattended-Upgrade::Origins-Pattern {
        "origin=Debian,codename=${distro_codename},label=Debian-Security";
        "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
};
Unattended-Upgrade::AutoFixInterruptedDpkg "true";
Unattended-Upgrade::MinimalSteps "true";
Unattended-Upgrade::Remove-Unused-Dependencies "false";
EOF

# --- the update window: the same commands the system runs by itself ---
install -m 0755 "$ROOT/ci/apex-update.py" "$INC/usr/local/bin/apex-update"
install -m 0755 "$ROOT/ci/apex-update-run.sh" "$INC/usr/local/bin/apex-update-run"
# --- games: Steam and Wine arrive from the update window, not from a new ISO --
install -m 0755 "$ROOT/ci/apex-games-install.sh" "$INC/usr/local/bin/apex-games-install"
install -m 0755 "$ROOT/ci/apex-wine.py" "$INC/usr/local/bin/apex-wine"
install -m 0755 "$ROOT/ci/apex-autologin.sh" "$INC/usr/local/bin/apex-autologin"

# --- the welcome on the first boot of an installed system -------------------
say "installing the first-run welcome"
install -m 0755 "$ROOT/ci/apex-oobe.py" "$INC/usr/local/bin/apex-oobe"
install -m 0755 "$ROOT/ci/apex-lang.sh" "$INC/usr/local/bin/apex-lang"
mkdir -p "$INC/usr/share/sounds/apex" "$INC/etc/xdg/autostart"
# the chime the welcome opens with, written from maths so no sound is licensed
python3 - "$INC/usr/share/sounds/apex/chime.wav" <<'PYCHIME'
import math, struct, sys, wave
rate = 44100
notes = [(784.0, 0.55, 0.42), (1046.5, 0.9, 0.36), (1318.5, 1.25, 0.20)]
total = int(rate * 1.5)
buf = [0.0] * total
for freq, start, gain in notes:
    begin = int(rate * start * 0.35)
    length = int(rate * 0.85)
    for i in range(length):
        if begin + i >= total:
            break
        env = math.exp(-4.2 * i / length)
        # a sine plus its octave, so it reads as a soft chime and not a beep
        buf[begin + i] += gain * env * (math.sin(2 * math.pi * freq * i / rate)
                                        + 0.32 * math.sin(4 * math.pi * freq * i / rate))
peak = max(1e-9, max(abs(v) for v in buf))
data = b"".join(struct.pack("<h", int(30000 * v / peak)) for v in buf)
with wave.open(sys.argv[1], "wb") as fh:
    fh.setnchannels(1)
    fh.setsampwidth(2)
    fh.setframerate(rate)
    fh.writeframes(data)
PYCHIME
chmod 0644 "$INC/usr/share/sounds/apex/chime.wav"
cat > "$INC/etc/xdg/autostart/apex-oobe.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=APEX Welcome
Comment=First-run setup: the greeting, the language, the network
Exec=/usr/local/bin/apex-oobe
OnlyShowIn=XFCE;
X-GNOME-Autostart-Phase=Application
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
cat > "$INC/usr/share/applications/apex-update.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Update ApexOS
Comment=Install available updates
Exec=apex-update
Icon=system-software-update
Terminal=false
Categories=System;
EOF

# --- the serial console drops straight into a shell as the live user: that is
#     how the boot report and the install proof drive the machine
mkdir -p "$INC/etc/systemd/system/serial-getty@ttyS0.service.d"
cat > "$INC/etc/systemd/system/serial-getty@ttyS0.service.d/autologin.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin apex --noclear %I $TERM
EOF

# --- the installer: our own script and its window, whole disk, offline ---
say "installing the installer"
install -m 0755 "$ROOT/ci/apex-installer.sh" "$INC/usr/local/bin/apex-install-to-disk"
install -m 0755 "$ROOT/ci/apex-install-gui.py" "$INC/usr/local/bin/apex-install"

cat > "$INC/usr/share/applications/apex-install.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Install ApexOS
Comment=Install ApexOS on this computer. Erases the whole disk.
Exec=apex-install
Icon=drive-harddisk
Terminal=false
Categories=System;
EOF

# a live session may run the installer without a password; the installed
# system gets its own account and its own password
cat > "$INC/etc/sudoers.d/10-apex-live" <<'EOF'
%sudo ALL=(ALL) NOPASSWD: /usr/local/bin/apex-install-to-disk, /usr/sbin/apex-install-to-disk, /usr/local/bin/apex-update-run, /usr/local/bin/apex-autologin, /usr/local/bin/apex-games-install
EOF
chmod 0440 "$INC/etc/sudoers.d/10-apex-live"

# the APEX mark, used by the launcher and the dock: the user's own artwork
install -d "$INC/usr/share/icons/hicolor/256x256/apps"
cp "$PLY/mark.png" "$INC/usr/share/icons/hicolor/256x256/apps/apex-apex.png"

# --- media and brightness keys do what they look like they do ---
cat > "$XF/xfce4-keyboard-shortcuts.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-keyboard-shortcuts" version="1.0">
  <property name="commands" type="empty">
    <property name="custom" type="empty">
      <property name="XF86AudioRaiseVolume" type="string" value="pactl set-sink-volume @DEFAULT_SINK@ +5%"/>
      <property name="XF86AudioLowerVolume" type="string" value="pactl set-sink-volume @DEFAULT_SINK@ -5%"/>
      <property name="XF86AudioMute" type="string" value="pactl set-sink-mute @DEFAULT_SINK@ toggle"/>
      <property name="XF86AudioMicMute" type="string" value="pactl set-source-mute @DEFAULT_SOURCE@ toggle"/>
      <property name="XF86MonBrightnessUp" type="string" value="brightnessctl set 5%+"/>
      <property name="XF86MonBrightnessDown" type="string" value="brightnessctl set 5%-"/>
      <property name="&lt;Super&gt;s" type="string" value="apex-settings"/>
      <property name="&lt;Super&gt;i" type="string" value="apex-install"/>
      <property name="&lt;Super&gt;Return" type="string" value="xfce4-terminal"/>
      <property name="&lt;Super&gt;u" type="string" value="apex-update"/>
      <property name="&lt;Super&gt;w" type="string" value="apex-wine"/>
    </property>
  </property>
</channel>
EOF

# --- English by default, Arabic one click away in the tray ---
cat > "$INC/etc/default/locale" <<'EOF'
LANG=en_US.UTF-8
LANGUAGE=en_US
LC_MESSAGES=en_US.UTF-8
LC_TIME=en_US.UTF-8
LC_NUMERIC=en_US.UTF-8
LC_MONETARY=en_US.UTF-8
LC_MEASUREMENT=en_US.UTF-8
LC_PAPER=en_US.UTF-8
EOF

cat > "$INC/etc/environment" <<'EOF'
LANG=en_US.UTF-8
LANGUAGE=en_US
EOF

# --- keyboard: US + Arabic on Alt+Shift ---
cat > "$INC/etc/default/keyboard" <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="us,ara"
XKBVARIANT=","
XKBOPTIONS="grp:alt_shift_toggle"
BACKSPACE="guess"
EOF

# --- a downloaded .exe runs with Wine, with no setup ----------------------
# He downloads a game and double-clicks it: that has to work. The handler below
# is registered as the default for Windows executables, so the file manager,
# the browser's "open" and xdg-open all land in the same place.
say "wiring .exe files to Wine"
cat > "$INC/usr/local/bin/apex-wine-run" <<'WINERUN'
#!/bin/sh
# Run a Windows program with Wine. This is what a double-click on an .exe does,
# for a single-file game and for an installer alike: an installer is just a
# program that writes its files and exits.
FILE="$1"
LOG=/tmp/apex-wine-run.log
[ -n "$FILE" ] || { echo "no file given" >&2; exit 2; }
[ -e "$FILE" ] || { echo "no such file: $FILE" >&2; exit 2; }
export WINEDEBUG="${WINEDEBUG:--all}"
if ! command -v wine >/dev/null 2>&1; then
  {
    echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') wine is missing, opening the Games card"
  } >> "$LOG"
  DISPLAY=:0 setsid /usr/local/bin/apex-update >/dev/null 2>&1 &
  exit 0
fi
{
  echo "=== $(date -u '+%Y-%m-%dT%H:%M:%SZ') $FILE"
} >> "$LOG"
exec wine "$FILE" >> "$LOG" 2>&1
WINERUN
chmod 0755 "$INC/usr/local/bin/apex-wine-run"

cat > "$INC/usr/share/applications/apex-wine-run.desktop" <<'WINEDESK'
[Desktop Entry]
Type=Application
Name=Windows program
Comment=Run a Windows program with Wine
Exec=/usr/local/bin/apex-wine-run %f
Icon=wine
Terminal=false
NoDisplay=true
MimeType=application/x-ms-dos-executable;application/x-msdownload;application/vnd.microsoft.portable-executable;
Categories=System;
WINEDESK
chmod 0644 "$INC/usr/share/applications/apex-wine-run.desktop"

# the default handler, system-wide, so a new account inherits it
mkdir -p "$INC/etc/xdg"
if [ -f "$INC/etc/xdg/mimeapps.list" ]; then
  grep -q 'x-ms-dos-executable' "$INC/etc/xdg/mimeapps.list" || cat >> "$INC/etc/xdg/mimeapps.list" <<'MIME'
[Default Applications]
application/x-ms-dos-executable=apex-wine-run.desktop
application/x-msdownload=apex-wine-run.desktop
application/vnd.microsoft.portable-executable=apex-wine-run.desktop
application/zip=org.gnome.FileRoller.desktop
application/x-7z-compressed=org.gnome.FileRoller.desktop
application/vnd.rar=org.gnome.FileRoller.desktop
application/x-rar=org.gnome.FileRoller.desktop
application/x-rar-compressed=org.gnome.FileRoller.desktop
application/x-tar=org.gnome.FileRoller.desktop
application/gzip=org.gnome.FileRoller.desktop
application/x-compressed-tar=org.gnome.FileRoller.desktop
application/x-bzip2=org.gnome.FileRoller.desktop
application/x-xz=org.gnome.FileRoller.desktop
application/zstd=org.gnome.FileRoller.desktop
MIME
else
  cat > "$INC/etc/xdg/mimeapps.list" <<'MIME'
[Default Applications]
application/x-ms-dos-executable=apex-wine-run.desktop
application/x-msdownload=apex-wine-run.desktop
application/vnd.microsoft.portable-executable=apex-wine-run.desktop
application/zip=org.gnome.FileRoller.desktop
application/x-7z-compressed=org.gnome.FileRoller.desktop
application/vnd.rar=org.gnome.FileRoller.desktop
application/x-rar=org.gnome.FileRoller.desktop
application/x-rar-compressed=org.gnome.FileRoller.desktop
application/x-tar=org.gnome.FileRoller.desktop
application/gzip=org.gnome.FileRoller.desktop
application/x-compressed-tar=org.gnome.FileRoller.desktop
application/x-bzip2=org.gnome.FileRoller.desktop
application/x-xz=org.gnome.FileRoller.desktop
application/zstd=org.gnome.FileRoller.desktop
MIME
fi

# --- archives: a free extractor that opens on a double-click --------------
# zip, rar and 7z all have to open in the archive manager, and the right-click
# menu has to carry the actions he is used to from Windows.
say "wiring the archive manager and the file menu"
cat > "$INC/usr/local/bin/apex-archive-extract" <<'EXTRACT'
#!/bin/sh
# Extract an archive: "here", or into a folder the user picks.
# Free tools only: p7zip reads zip, 7z and rar; unar covers RAR5; tar covers
# the tarballs.
set -u
mode="${1:---here}"
file="${2:-}"
[ -n "$file" ] || { echo "usage: apex-archive-extract [--here|--to] <archive>" >&2; exit 2; }
[ -e "$file" ] || { echo "no such archive: $file" >&2; exit 2; }
file="$(readlink -f "$file")"
case "$mode" in
  --here) out="$(dirname "$file")" ;;
  --to)
    out="$(zenity --file-selection --directory --title='Extract to folder' 2>/dev/null)" || exit 0
    [ -n "$out" ] || exit 0
    ;;
  *) out="$mode" ;;
esac
name="$(basename "$file")"
# into a folder named after the archive, the way Windows tools do it
target="$out/${name%.*}"
mkdir -p "$target" 2>/dev/null || true
lower="$(printf '%s' "$name" | tr 'A-Z' 'a-z')"
log=/tmp/apex-extract.log
ok=0
case "$lower" in
  *.tar.gz|*.tgz|*.tar.bz2|*.tar.xz|*.tar.zst|*.tar)
    tar -xf "$file" -C "$target" >>"$log" 2>&1 && ok=1 ;;
esac
if [ "$ok" -eq 0 ] && command -v 7z >/dev/null 2>&1; then
  7z x -y -o"$target" "$file" >>"$log" 2>&1 && ok=1
fi
if [ "$ok" -eq 0 ] && command -v unar >/dev/null 2>&1; then
  unar -q -o "$target" "$file" >>"$log" 2>&1 && ok=1
fi
if [ "$ok" -eq 0 ] && command -v unrar >/dev/null 2>&1; then
  unrar x -o+ "$file" "$target/" >>"$log" 2>&1 && ok=1
fi
count=$(find "$target" -mindepth 1 2>/dev/null | wc -l)
if [ "$ok" -eq 1 ] && [ "$count" -gt 0 ]; then
  notify-send "Extracted" "$name -> $target ($count items)" 2>/dev/null || true
  echo "extracted $count items to $target"
  exit 0
fi
zenity --error --text="Could not extract $name. The log is $log." 2>/dev/null || true
echo "extract failed, see $log" >&2
exit 1
EXTRACT
chmod 0755 "$INC/usr/local/bin/apex-archive-extract"

cat > "$INC/usr/local/bin/apex-archive-compress" <<'COMPRESS'
#!/bin/sh
# Make an archive out of the selected files, with a name the user types.
set -u
[ "$#" -gt 0 ] || { echo "usage: apex-archive-compress <files...>" >&2; exit 2; }
base="$(dirname "$(readlink -f "$1")")"
name="$(zenity --entry --title='Compress' --text='Archive name (without extension):' \
        --entry-text="archive-$(date +%Y%m%d-%H%M)")" || exit 0
[ -n "$name" ] || exit 0
out="$base/$name.7z"
command -v 7z >/dev/null 2>&1 || { zenity --error --text='7z is not installed.'; exit 1; }
7z a -y "$out" "$@" >>/tmp/apex-compress.log 2>&1 && \
  notify-send "Compressed" "$out" 2>/dev/null || \
  zenity --error --text="Could not create $out"
COMPRESS
chmod 0755 "$INC/usr/local/bin/apex-archive-compress"

cat > "$INC/usr/local/bin/apex-copy-path" <<'COPYPATH'
#!/bin/sh
# Put the path of what is selected on the clipboard.
set -u
[ "$#" -gt 0 ] || exit 2
text=$(printf '%s\n' "$@")
if command -v xclip >/dev/null 2>&1; then
  printf '%s' "$text" | xclip -selection clipboard
elif command -v xsel >/dev/null 2>&1; then
  printf '%s' "$text" | xsel --clipboard --input
fi
notify-send "Copied path" "$text" 2>/dev/null || true
COPYPATH
chmod 0755 "$INC/usr/local/bin/apex-copy-path"

cat > "$INC/usr/local/bin/apex-file-transfer" <<'TRANSFER'
#!/bin/sh
# Copy or move what is selected into a folder the user picks.
set -u
mode="${1:-copy}"; shift || true
[ "$#" -gt 0 ] || exit 2
dest="$(zenity --file-selection --directory --title="$([ "$mode" = move ] && echo 'Move to folder' || echo 'Copy to folder')" 2>/dev/null)" || exit 0
[ -n "$dest" ] || exit 0
rc=0
for f in "$@"; do
  if [ "$mode" = move ]; then
    mv -f -- "$f" "$dest/" || rc=1
  else
    cp -a -- "$f" "$dest/" || rc=1
  fi
done
[ "$rc" -eq 0 ] && notify-send "Done" "$([ "$mode" = move ] && echo Moved || echo Copied) to $dest" 2>/dev/null || \
  zenity --error --text="Some files could not be $mode" 2>/dev/null || true
exit "$rc"
TRANSFER
chmod 0755 "$INC/usr/local/bin/apex-file-transfer"

# --- the right-click menu he expects --------------------------------------
# Thunar reads uca.xml per user; the copy in /etc/xdg is the one Thunar falls
# back to, and the copy in skel is what a new account gets.
mkdir -p "$INC/etc/xdg/Thunar" "$INC/etc/skel/.config/Thunar"
cat > "$INC/etc/xdg/Thunar/uca.xml" <<'UCA'
<?xml version="1.0" encoding="UTF-8"?>
<actions>
<action>
	<icon>package-x-generic</icon>
	<name>Extract here</name>
	<unique-id>apex-extract-here</unique-id>
	<command>apex-archive-extract --here %f</command>
	<description>Extract this archive into this folder</description>
	<patterns>*.zip;*.rar;*.7z;*.tar;*.tar.gz;*.tgz;*.tar.bz2;*.tbz2;*.tar.xz;*.txz;*.gz;*.bz2;*.xz;*.zst</patterns>
	<other-files/>
</action>
<action>
	<icon>folder-new</icon>
	<name>Extract to...</name>
	<unique-id>apex-extract-to</unique-id>
	<command>apex-archive-extract --to %f</command>
	<description>Extract this archive into a folder you pick</description>
	<patterns>*.zip;*.rar;*.7z;*.tar;*.tar.gz;*.tgz;*.tar.bz2;*.tbz2;*.tar.xz;*.txz;*.gz;*.bz2;*.xz;*.zst</patterns>
	<other-files/>
</action>
<action>
	<icon>package-x-generic</icon>
	<name>Compress...</name>
	<unique-id>apex-compress</unique-id>
	<command>apex-archive-compress %F</command>
	<description>Make a 7z archive out of the selection</description>
	<patterns>*</patterns>
	<directories/>
	<other-files/>
</action>
<action>
	<icon>wine</icon>
	<name>Run with Wine</name>
	<unique-id>apex-run-wine</unique-id>
	<command>apex-wine-run %f</command>
	<description>Run this Windows program with Wine</description>
	<patterns>*.exe;*.msi</patterns>
	<other-files/>
</action>
<action>
	<icon>wine</icon>
	<name>Open with Wine</name>
	<unique-id>apex-open-wine</unique-id>
	<command>apex-wine-run %f</command>
	<description>Open this Windows program with Wine</description>
	<patterns>*.exe;*.msi;*.bat;*.cmd</patterns>
	<other-files/>
</action>
<action>
	<icon>utilities-terminal</icon>
	<name>Open in Terminal</name>
	<unique-id>apex-open-terminal</unique-id>
	<command>exo-open --working-directory %f --launch TerminalEmulator</command>
	<description>Open a terminal in this folder</description>
	<patterns>*</patterns>
	<directories/>
</action>
<action>
	<icon>edit-copy</icon>
	<name>Copy path</name>
	<unique-id>apex-copy-path</unique-id>
	<command>apex-copy-path %F</command>
	<description>Put the full path on the clipboard</description>
	<patterns>*</patterns>
	<directories/>
	<other-files/>
</action>
<action>
	<icon>edit-copy</icon>
	<name>Copy to...</name>
	<unique-id>apex-copy-to</unique-id>
	<command>apex-file-transfer copy %F</command>
	<description>Copy the selection into a folder you pick</description>
	<patterns>*</patterns>
	<directories/>
	<other-files/>
</action>
<action>
	<icon>edit-cut</icon>
	<name>Move to...</name>
	<unique-id>apex-move-to</unique-id>
	<command>apex-file-transfer move %F</command>
	<description>Move the selection into a folder you pick</description>
	<patterns>*</patterns>
	<directories/>
	<other-files/>
</action>
</actions>
UCA
cp "$INC/etc/xdg/Thunar/uca.xml" "$INC/etc/skel/.config/Thunar/uca.xml"

# --- the APEX package: what makes an installed system updatable -----------
# (the feed push needs contents: write in build-iso.yml, or the build ends with a 403)
# The scripts above are installed twice on purpose: once as plain files, so the
# live medium works even if packaging fails, and once inside apex-desktop, so
# an installed machine owns them as a package and the update window can upgrade
# them. The local repo below is what the image ships; the remote feed line is
# added when it exists.
say "building the apex-desktop package"
mkdir -p "$INC/opt/apex/repo"
if bash "$ROOT/ci/make-apex-deb.sh" "$INC" "$INC/opt/apex/repo"; then
  ( cd "$INC/opt/apex/repo"
    : > Packages
    for d in apex-desktop_*.deb; do
      [ -e "$d" ] || continue
      dpkg-deb --field "$d" > /tmp/ctl.$$ 2>/dev/null || continue
      echo "Filename: $d"
      echo "Size: $(stat -c%s "$d")"
      echo "SHA256: $(sha256sum "$d" | cut -d' ' -f1)"
      cat /tmp/ctl.$$
      echo
    done >> Packages
    rm -f /tmp/ctl.$$
  )
  mkdir -p "$INC/etc/apt/sources.list.d"
  cat > "$INC/etc/apt/sources.list.d/apex.list" <<'APEXREPO'
# ApexOS's own pieces, so an installed system can update them like anything
# else. The local copy is what the image ships; the remote feed is what lets a
# fix reach a machine that is already installed.
deb [trusted=yes] file:/opt/apex/repo ./
APEXREPO
  # The remote feed only goes in once it actually exists: an apt source that
  # 404s makes every apt-get update in the build fail, and it took a build down
  # once already. The build that publishes the feed arms the next build.
  FEED_URL="https://raw.githubusercontent.com/ahmohu123-ctrl/apexos-feed/main"
  if curl -fsS --max-time 20 -o /dev/null "$FEED_URL/Packages" 2>/dev/null; then
    echo "deb [trusted=yes] $FEED_URL ./" >> "$INC/etc/apt/sources.list.d/apex.list"
    say "the APEX feed is live: the image carries it"
  else
    say "the APEX feed is not published yet: this image ships the local source only"
  fi
else
  say "the apex package could not be built; the image still carries the files"
fi

# --- the report the build reads back from the running system ---
say "installing the report tool"
cat > "$INC/usr/local/bin/apex-report.sh" <<'EOF'
#!/bin/sh
# Writes a short system report to the serial console and to /var/log.
# The build reads it to record idle memory from inside the running system.
out=/var/log/apex-report.txt
mkdir -p /var/log
sleep 25
{
  echo "APEX-REPORT-BEGIN"
  # every boot leaves a line here; after a reboot with persistence this file
  # still holds the earlier boots, which is the proof that it worked
  echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') boot on $(uname -r) $(hostname)" >> /var/log/apex-boots.log 2>/dev/null || true
  if [ ! -f /root/apex-install-proof ]; then
    echo "written on the first boot at $(date -u '+%Y-%m-%dT%H:%M:%SZ')" > /root/apex-install-proof 2>/dev/null || true
  fi
  # push it to the disk now: a machine that is powered off moments later must
  # still find this file on the next boot
  sync
  echo "--- proof file ---"
  cat /root/apex-install-proof 2>/dev/null || echo "no proof file"
  echo "--- installed pieces ---"
  for p in /usr/local/bin/apex-shell /usr/local/bin/apex-settings /usr/local/bin/apex-session-start \
           /usr/share/applications/apex-settings.desktop /usr/share/applications/apex-install.desktop \
           /usr/share/backgrounds/apex/apex-default.jpg /usr/local/bin/apex-install-to-disk \
           /opt/brave.com/brave/brave /usr/share/themes/APEX/xfwm4/themerc; do
    [ -e "$p" ] && echo "ok   $p" || echo "MISS $p"
  done
  echo "--- disk ---"
  df -h / 2>/dev/null | tail -1
  echo "--- boots seen ---"
  cat /var/log/apex-boots.log 2>/dev/null || echo "no boot record"
  date -u
  echo "--- display ---"
  DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority xrandr --current 2>/dev/null | head -3 || true
  echo "--- free -m ---"
  free -m
  echo "--- meminfo ---"
  grep -E '^(MemTotal|MemFree|MemAvailable|Buffers|Cached|SReclaimable)' /proc/meminfo
  echo "--- brave ---"
  brave-browser --version 2>/dev/null || /opt/brave.com/brave/brave-browser --version 2>/dev/null || echo "brave: not found"
  ls -l /opt/brave.com/brave/locales/ar.pak 2>/dev/null || echo "ar.pak: missing"
  echo "--- theme ---"
  ls /usr/share/themes/APEX/xfwm4/themerc 2>/dev/null || echo "APEX theme: missing"
  echo "--- session ---"
  pgrep -a -f 'xfwm4|xfdesktop|picom|apex-shell|xfce4-session|Xorg' || true
  echo "--- running services ---"
  systemctl list-units --type=service --state=running --no-pager --no-legend | awk '{print $1}'
  echo "--- wallpaper ---"
  ls -l /usr/share/backgrounds/apex/ 2>&1 | head -5
  DISPLAY=:0 xfconf-query -c xfdesktop -p /backdrop -l -v 2>&1 | head -20
  echo "--- windows ---"
  DISPLAY=:0 xdotool search --class apex-shell 2>/dev/null | head -3 || echo "no apex-shell window"
  DISPLAY=:0 xdotool search --class xfdesktop 2>/dev/null | head -2 || true
  echo "--- welcome ---"
  ls -l /usr/local/bin/apex-oobe 2>/dev/null || echo "welcome: missing"
  if ls /home/*/.config/apex-oobe.done >/dev/null 2>&1; then
    echo "welcome: already done"
  else
    echo "welcome: will run on this login"
  fi
  ls -l /tmp/apex-oobe.log 2>/dev/null && tail -5 /tmp/apex-oobe.log 2>/dev/null || true
  echo "--- shell ---"
  ls -l /usr/local/bin/apex-shell /usr/local/bin/apex-session-start 2>&1 | head -4
  echo "--- session trace ---"
  tail -40 /tmp/apex-session.log 2>&1 || echo "no session trace"
  echo "--- /tmp apex logs ---"
  ls -l /tmp/apex-*.log 2>&1 || true
  echo "--- shell log ---"
  tail -20 /tmp/apex-shell.log 2>&1 || echo "no shell log"
  echo "--- picom log ---"
  tail -10 /tmp/apex-picom.log 2>&1 || echo "no picom log"
  echo "--- top rss (KiB) ---"
  ps -eo rss=,comm= --sort=-rss | head -15
  echo "APEX-REPORT-END"
} > "$out" 2>&1
sync
cat "$out" > /dev/ttyS0 2>/dev/null || true
exit 0
EOF
chmod 0755 "$INC/usr/local/bin/apex-report.sh"

cat > "$INC/etc/systemd/system/apex-report.service" <<'EOF'
[Unit]
Description=APEX system report (idle memory, running services)
After=graphical.target lightdm.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/apex-report.sh
RemainAfterExit=yes

[Install]
WantedBy=graphical.target
EOF

ln -sf /etc/systemd/system/apex-report.service \
  "$INC/etc/systemd/system/graphical.target.wants/apex-report.service"

say "done"

# end of provision.sh

# the installer script the image installs is part of the image too: a change
# to ci/apex-installer.sh is a change to what this build ships
