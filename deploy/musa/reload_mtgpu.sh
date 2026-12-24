#!/bin/bash
# unload/reload the mtgpu driver to release leaked VRAM (all S80 users must be stopped)
# 需要 sudo：用 ${SUDO_PASS:-} 或交互输入（不要把密码写进仓库）
set -x
if [ -n "${SUDO_PASS:-}" ]; then
  echo "$SUDO_PASS" | sudo -S modprobe -r mtgpu
else
  sudo modprobe -r mtgpu
fi
sleep 2
if [ -n "${SUDO_PASS:-}" ]; then
  echo "$SUDO_PASS" | sudo -S modprobe mtgpu
else
  sudo modprobe mtgpu
fi
sleep 2
sg render -c 'mthreads-gmi -q' 2>&1 | grep -iE 'Used|Free|Total' | head -4