# RAM budget

Idle memory is measured, not estimated. After every build the ISO is booted in QEMU,
and the image itself writes `free -m` to the serial console once the desktop is up.
`ci/boot-test.py` reads that number and fails the run above 1000 MB.

| Run | Commit | Session | Idle used (MB) | Total (MB) | Desktop | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | - | XFCE + apex-shell + picom | - | - | - | first build |
