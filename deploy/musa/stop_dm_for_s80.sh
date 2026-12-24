#!/bin/bash
# Stop gdm (which drives the S80 via Xorg/gnome-shell/mutter, eating ~5.4GB VRAM)
# and disable it permanently so the S80 is free for compute.
# Usage: SUDO_PASS=xxx bash stop_dm_for_s80.sh [--now-only]
set -x

if [ -n "${SUDO_PASS:-}" ]; then
  echo "$SUDO_PASS" | sudo -S systemctl stop gdm gnome-remote-desktop
  if [ "$1" != "--now-only" ]; then
    echo "$SUDO_PASS" | sudo -S systemctl disable gdm gnome-remote-desktop
    echo "$SUDO_PASS" | sudo -S systemctl set-default multi-user.target
  fi
else
  sudo systemctl stop gdm gnome-remote-desktop
  if [ "$1" != "--now-only" ]; then
    sudo systemctl disable gdm gnome-remote-desktop
    sudo systemctl set-default multi-user.target
  fi
fi
sleep 3
sg render -c 'mthreads-gmi -q' 2>&1 | grep -iE 'Used|Free' | head -4
ps -eo pid,user,args | grep -E 'Xorg|gnome-shell|mutter' | grep -v grep