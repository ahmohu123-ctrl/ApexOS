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
         "$INC/etc/default" "$INC/usr/local/bin" "$INC/usr/share/applications"

# --- brand assets, taken from the launcher's own repository ---
say "fetching brand assets"
curl -fsSL "$ASSET_BASE/logo-mark.png" -o "$PLY/mark.png"
for w in 400 500 600 700; do
  curl -fsSL "$ASSET_BASE/fonts/inter-$w.ttf" -o "$INC/usr/share/fonts/truetype/inter/inter-$w.ttf"
done

# --- every image in the image: wallpaper, app tiles, boot splash ---
say "drawing assets"
python3 "$ROOT/ci/make-assets.py" \
  "$INC/usr/share/icons/hicolor" \
  "$INC/usr/share/backgrounds/apex/apex-wallpaper.png" \
  "$PLY/mark.png" \
  "$PLY"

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
# APEX boot splash: the mark on the dark field. Static, so nothing can stall the boot.
bg = Image("bg.png");
logo = Image("logo.png");

bg_sprite = Sprite(bg, -10000);
logo_sprite = Sprite(logo);
logo_sprite.SetX(Window.GetWidth() / 2 - logo.GetWidth() / 2);
logo_sprite.SetY(Window.GetHeight() / 2 - logo.GetHeight() / 2);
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
    <property name="theme" type="string" value="Arc-Dark"/>
    <property name="title_font" type="string" value="Carlito Bold 9"/>
    <property name="title_alignment" type="string" value="center"/>
    <property name="use_compositing" type="bool" value="false"/>
    <property name="button_layout" type="string" value="CHM|"/>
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
        <property name="image-path" type="string" value="/usr/share/backgrounds/apex/apex-wallpaper.png"/>
        <property name="image-style" type="int" value="5"/>
        <property name="image-show" type="bool" value="true"/>
      </property>
    </property>
  </property>
  <property name="menu" type="empty">
    <property name="show-applications" type="bool" value="true"/>
    <property name="show-icons" type="bool" value="false"/>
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

cat > "$INC/etc/xdg/autostart/picom.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=picom
Exec=picom --config /etc/xdg/picom/picom.conf
OnlyShowIn=XFCE;
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

# --- login screen: straight into the session on a live image ---
say "writing the login screen"
cat > "$INC/etc/lightdm/lightdm.conf.d/50-apex.conf" <<'EOF'
[Seat:*]
autologin-user=apex
autologin-user-timeout=0
user-session=xfce
greeter-session=lightdm-gtk-greeter
EOF

cat > "$INC/etc/lightdm/lightdm-gtk-greeter.conf" <<'EOF'
[greeter]
background=/usr/share/backgrounds/apex/apex-wallpaper.png
theme-name=Arc-Dark
icon-theme-name=Papirus-Dark
font-name=Carlito 11
xft-antialias=true
xft-hintstyle=hintslight
indicators=~host;~clock
EOF

# --- app entries: one per pinned tile, all pointing at the APEX tile icons ---
say "writing app entries"
mkdesktop() { # name, label, exec, categories
  cat > "$INC/usr/share/applications/apex-$1.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$2
Exec=$3
Icon=apex-$1
Terminal=false
Categories=$4
EOF
}
mkdesktop terminal "Terminal" "xfce4-terminal" "System;TerminalEmulator;"
mkdesktop browser  "Browser"  "firefox-esr"    "Network;WebBrowser;"
mkdesktop files    "Files"    "thunar"         "System;FileManager;"
mkdesktop settings "Settings" "xfce4-settings-manager" "Settings;"
mkdesktop code     "Code"     "code"           "Development;"
mkdesktop notes    "Notes"    "mousepad"       "Utility;TextEditor;"
mkdesktop mail     "Mail"     "thunderbird"    "Network;Email;"
mkdesktop monitor  "Monitor"  "xfce4-taskmanager" "System;"
mkdesktop photos   "Photos"   "ristretto"      "Graphics;"
mkdesktop music    "Music"    "parole"         "AudioVideo;"
mkdesktop calc     "Calc"     "galculator"     "Utility;Calculator;"
mkdesktop minecraft "Minecraft" "minecraft-launcher" "Game;"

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

cat > "$INC/etc/xdg/autostart/apex-shell.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=APEX OS
Exec=apex-shell
OnlyShowIn=XFCE;
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

install -m 0755 "$ROOT/ci/apex-shell.py" "$INC/usr/local/bin/apex-shell"

# --- keyboard: US + Arabic on Alt+Shift ---
cat > "$INC/etc/default/keyboard" <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="us,ara"
XKBVARIANT=","
XKBOPTIONS="grp:alt_shift_toggle"
BACKSPACE="guess"
EOF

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
  date -u
  echo "--- display ---"
  DISPLAY=:0 XAUTHORITY=/home/apex/.Xauthority xrandr --current 2>/dev/null | head -3 || true
  echo "--- free -m ---"
  free -m
  echo "--- meminfo ---"
  grep -E '^(MemTotal|MemFree|MemAvailable|Buffers|Cached|SReclaimable)' /proc/meminfo
  echo "--- session ---"
  pgrep -a -f 'xfwm4|xfdesktop|picom|apex-shell|Xorg' || true
  echo "--- running services ---"
  systemctl list-units --type=service --state=running --no-pager --no-legend | awk '{print $1}'
  echo "--- top rss (KiB) ---"
  ps -eo rss=,comm= --sort=-rss | head -15
  echo "APEX-REPORT-END"
} > "$out" 2>&1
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
