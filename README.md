# ApexOS

A lean Debian-based Linux distribution branded APEX, built to leave RAM for games.

- Base: Debian 12 (bookworm), live ISO, BIOS + UEFI bootable.
- Session: XFCE (minimal: session, window manager, panel, desktop) under LightDM.
- Applications on first boot: a web browser. Nothing else.
- Arabic and English installed from first boot.
- Built and boot-tested in GitHub Actions: every push builds the ISO, boots it in QEMU,
  screenshots the desktop and records the idle memory from inside the running system.

## Layout

| Path | What it is |
| --- | --- |
| `auto/config` | live-build configuration (one source of truth for the image) |
| `config/package-lists/apex.list.chroot` | the complete package list; nothing installs that is not named here |
| `config/hooks/live/0100-branding.hook.chroot` | branding, locales, keyboard, initramfs |
| `config/hooks/live/0200-services.hook.chroot` | turns off services the desktop and browser do not need |
| `config/includes.chroot/...` | files placed into the image (wallpaper, plymouth, xfconf, lightdm, report tool) |
| `.github/workflows/build-iso.yml` | build, boot, screenshot, measure |
| `ci/boot-test.py` | QEMU boot proof: waits for the running desktop, screenshots it, reads the memory report |
| `docs/RAM-BUDGET.md` | the memory measurements, run by run |

## Build locally

```sh
./auto/config && sudo lb build      # inside a debian:bookworm container with live-build installed
```

Output: `live-image-amd64.hybrid.iso`.

## Memory budget

Idle RAM after boot, measured inside the running image, must stay under 1000 MB.
The build fails the run when it does not. See `docs/RAM-BUDGET.md`.
