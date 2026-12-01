#!/usr/bin/env bash
# Started by voiceorb.service. Waits for the Pi's desktop (Wayland) to be up,
# then runs VoiceOrb on it. If the desktop never appears, tries X11 instead.
cd "$(dirname "$0")/../.."
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

sock=""
for _ in $(seq 1 120); do  # up to 2 minutes after boot
  sock=$(ls "$XDG_RUNTIME_DIR"/wayland-[0-9] 2>/dev/null | head -n 1)
  [ -n "$sock" ] && break
  sleep 1
done

if [ -n "$sock" ]; then
  export WAYLAND_DISPLAY="$(basename "$sock")" QT_QPA_PLATFORM=wayland
else
  export DISPLAY="${DISPLAY:-:0}"
fi
exec .venv/bin/python -m voice_orb.main
