#!/bin/bash
# Permanently disable gdm so the S80 stays free for compute (desktop comes via TigerVNC :1,
# which is a virtual X server and never touches the S80).
# Revert with: sudo systemctl enable gdm && sudo systemctl set-default graphical.target
# Usage: SUDO_PASS=xxx bash persist_no_gdm.sh
set -x
if [ -n "${SUDO_PASS:-}" ]; then
  echo "$SUDO_PASS" | sudo -S systemctl disable gdm gnome-remote-desktop
  echo "$SUDO_PASS" | sudo -S systemctl set-default multi-user.target
  echo "$SUDO_PASS" | sudo -S systemctl is-enabled gdm gnome-remote-desktop
else
  sudo systemctl disable gdm gnome-remote-desktop
  sudo systemctl set-default multi-user.target
  sudo systemctl is-enabled gdm gnome-remote-desktop
fi
systemctl get-default