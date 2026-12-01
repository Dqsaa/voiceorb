#!/usr/bin/env bash
# VoiceOrb on a Raspberry Pi (Raspberry Pi OS 64-bit, Bookworm or later): one-command setup.
#
#   git clone <your repo> voiceorb && cd voiceorb && ./setup.sh
#
# Then put your .env in this folder and reboot. Safe to run again (e.g. after a git pull).
# Copied from Windows with scp? Strip Windows (CRLF) line endings from the shell/service files
# and start over. The "#" at the end keeps this one line working even with CRLF endings.
d="$(dirname "$0")"; f="$0 $d/scripts/pi/run.sh $d/scripts/pi/voiceorb.service"; if grep -qsU $'\r' $f; then sed -i 's/\r$//' $f; echo "Fixed Windows line endings; restarting setup."; exec bash "$0"; fi #
set -euo pipefail
cd "$(dirname "$0")"
APP_DIR="$(pwd)"

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user (it asks for sudo when it needs it), not with sudo."
  exit 1
fi

echo "== 1/8 System packages"
sudo apt-get update
sudo apt-get install -y \
  python3-venv python3-dev \
  libportaudio2 alsa-utils wireplumber pipewire-alsa etherwake \
  libegl1 libgl1 libgles2 libxkbcommon0 libwayland-client0 libwayland-egl1 \
  libfontconfig1 libdbus-1-3 libxcb-cursor0

echo "== 2/8 Python environment (.venv)"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
# openWakeWord without its tflite-runtime dependency (see requirements-nodeps.txt).
# Also replaces a wrong version left over from an earlier run.
.venv/bin/pip install --no-deps -r requirements-nodeps.txt
want=$(sed -n 's/^openwakeword==//p' requirements-nodeps.txt)
if ! .venv/bin/python -c "
import importlib.metadata as m, sys
v = m.version('openwakeword')
if v != '$want':
    sys.exit(f'openwakeword {v} is installed, but VoiceOrb needs $want.')
import openwakeword
openwakeword.MODELS  # missing in old versions; also proves its dependencies import
"; then
  echo
  echo "ERROR: openWakeWord $want didn't install correctly (see the message above)."
  echo "Fix: .venv/bin/pip install --force-reinstall --no-deps openwakeword==$want  then run setup.sh again."
  exit 1
fi
echo "   openWakeWord $want OK"

echo "== 3/8 Models: Piper voice, wake word, Whisper"
.venv/bin/python scripts/download_models.py

echo "== 4/8 Logs: kept in RAM and capped, so they can't fill or wear out the SD card"
sudo mkdir -p /etc/systemd/journald.conf.d
sudo tee /etc/systemd/journald.conf.d/90-voiceorb.conf >/dev/null <<'EOF'
# Added by VoiceOrb's setup.sh. Logs live in RAM (lost on reboot), at most 30 MB.
# To keep logs across reboots instead, delete this file and run: sudo systemctl restart systemd-journald
[Journal]
Storage=volatile
RuntimeMaxUse=30M
RuntimeMaxFileSize=5M
EOF
sudo systemctl restart systemd-journald

echo "== 5/8 Permission to dim the screen's backlight"
sudo tee /etc/udev/rules.d/90-voiceorb-backlight.rules >/dev/null <<'EOF'
SUBSYSTEM=="backlight", RUN+="/bin/chgrp video /sys%p/brightness", RUN+="/bin/chmod g+w /sys%p/brightness"
EOF
# video: screen backlight; audio: sound; systemd-journal: read VoiceOrb's logs without sudo
sudo usermod -aG video,audio,systemd-journal "$USER"
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=backlight || true

echo "== 6/8 The cable to the PC (${WOL_INTERFACE:-eth0}): Wake-on-LAN + shutdown, never internet"
IFACE="${WOL_INTERFACE:-eth0}"   # override: WOL_INTERFACE=eth1 bash setup.sh
# 1. VoiceOrb may run exactly "etherwake -i $IFACE ..." as root without a password, nothing else.
echo "$USER ALL=(root) NOPASSWD: /usr/sbin/etherwake -i $IFACE *" | sudo tee /etc/sudoers.d/90-voiceorb-etherwake >/dev/null
sudo chmod 440 /etc/sudoers.d/90-voiceorb-etherwake
sudo visudo -cf /etc/sudoers.d/90-voiceorb-etherwake >/dev/null
# 2. Every wired profile: the fixed address 192.168.77.1 (the PC gets .2 from its installer;
#    there's no router on that cable) and never the default route, so internet stays on Wi-Fi.
if command -v nmcli >/dev/null; then
  wired=$(nmcli -t -f UUID,TYPE connection show | awk -F: '$2=="802-3-ethernet"{print $1}')
  if [ -z "$wired" ]; then
    sudo nmcli connection add type ethernet ifname "$IFACE" con-name pc-link >/dev/null
    wired=$(nmcli -t -f UUID,NAME connection show | awk -F: '$2=="pc-link"{print $1}')
  fi
  for uuid in $wired; do
    sudo nmcli connection modify "$uuid" ipv4.method manual ipv4.addresses 192.168.77.1/24 ipv4.never-default yes \
      ipv6.method link-local ipv6.never-default yes connection.autoconnect yes
  done
  sudo nmcli device reapply "$IFACE" 2>/dev/null || true   # fine if the cable/PC is off right now
else
  echo "   NetworkManager not found: make sure $IFACE gets no default gateway (e.g. 'nogateway' in /etc/dhcpcd.conf)"
fi

echo "== 7/8 Start at boot: desktop autologin + VoiceOrb service"
sudo raspi-config nonint do_boot_behaviour B4 || echo "   (couldn't set autologin: choose 'Desktop Autologin' in sudo raspi-config)"
sudo loginctl enable-linger "$USER"   # start your user services at boot
chmod +x scripts/pi/run.sh
mkdir -p ~/.config/systemd/user
sed "s|@APP_DIR@|$APP_DIR|g" scripts/pi/voiceorb.service > ~/.config/systemd/user/voiceorb.service
systemctl --user daemon-reload
systemctl --user enable voiceorb.service

echo "== 8/8 Settings"
if [ -f .env ]; then
  echo "   .env is here. Restarting VoiceOrb..."
  systemctl --user restart voiceorb.service
else
  cp .env.example .env
  chmod 600 .env
  echo "   Created .env from the example. Put your settings in it (nano .env), then reboot."
fi

echo
echo "Done. Reboot to start everything: sudo reboot"
echo "Logs: journalctl --user-unit voiceorb -f      (timing only: journalctl --user-unit voiceorb -g timing -n 40)"
