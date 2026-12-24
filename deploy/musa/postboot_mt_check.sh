#!/bin/bash
# Post-reboot verification for MTT S80 (mtgpu 3.3.0 driver).
# Writes plain-text evidence to ~/postboot_mt_check.txt
OUT=/home/ubuntu/postboot_mt_check.txt
exec > "$OUT" 2>&1
echo "=== postboot mt check @ $(date -Is) ==="
echo "--- uname -r"
uname -r
echo "--- lsmod | grep -i mtgpu"
lsmod | grep -i -E 'mtgpu|mt_snd' || echo "(no mtgpu module loaded)"
echo "--- /dev nodes"
ls -l /dev/mtgpu* /dev/mt* 2>/dev/null || echo "(no /dev/mtgpu*)"
echo "--- dmesg (mtgpu related)"
dmesg 2>/dev/null | grep -i -E 'mtgpu|mthreads|musa' | tail -40 || echo "(dmesg unreadable / empty)"
echo "--- mthreads-gmi"
mthreads-gmi 2>&1
echo "--- mthreads-gmi rc=$?"
echo "--- dpkg musa"
dpkg-query -W -f='${db:Status-Abbrev} ${Package} ${Version}\n' musa 2>&1
echo "--- lspci"
lspci -nn | grep -i 1ed5 || echo "(no 1ed5 device)"
echo "=== end ==="
chmod 644 "$OUT" 2>/dev/null