"""
Wake-on-LAN: turn on your PC by sending it a "magic packet".

Needs PC_MAC in .env (the PC's wired network card), and Wake-on-LAN enabled on
the PC (BIOS + network card settings; see the README).

- Raspberry Pi: runs `sudo etherwake -i eth0 <MAC>`, a raw Ethernet frame out the
  cable to the PC (works without an IP address or router, and never goes out Wi-Fi).
  setup.sh lets VoiceOrb run exactly that command without a password.
- Windows: a UDP broadcast on the local network.

Test without Claude:
    python -m voice_orb.tools wake_computer
"""

import re
import socket
import subprocess

from voice_orb import config
from voice_orb.tools import tool


def _mac_bytes(mac):
    digits = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(digits) != 12:
        raise ValueError(f"PC_MAC '{mac}' isn't a MAC address (like AA:BB:CC:DD:EE:FF)")
    return bytes.fromhex(digits)


def magic_packet(mac):
    """6 bytes of 0xFF, then the MAC address 16 times."""
    return b"\xff" * 6 + _mac_bytes(mac) * 16


def etherwake_command(mac, interface):
    """The exact command setup.sh allows: sudo -n /usr/sbin/etherwake -i <interface> AA:BB:..."""
    return ["sudo", "-n", "/usr/sbin/etherwake", "-i", interface, _mac_bytes(mac).hex(":").upper()]


assert magic_packet("00-11-22-33-44-55") == b"\xff" * 6 + bytes.fromhex("001122334455") * 16
assert etherwake_command("aa-bb-cc-dd-ee-ff", "eth0")[-1] == "AA:BB:CC:DD:EE:FF"


if config.PC_MAC:  # only offer this to Claude when a PC is set up
    @tool("Turn on (wake up) the user's PC using Wake-on-LAN.")
    def wake_computer():
        if config.WINDOWS:
            packet = magic_packet(config.PC_MAC)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for port in (9, 7):  # network cards listen on either; sending both costs nothing
                    s.sendto(packet, (config.WOL_BROADCAST, port))
        else:
            # -n: fail at once instead of waiting for a password if the sudo rule is missing
            done = subprocess.run(etherwake_command(config.PC_MAC, config.WOL_INTERFACE),
                                  capture_output=True, text=True, timeout=10)
            if done.returncode != 0:
                print(f"(etherwake failed: {done.stderr.strip()})")
                raise RuntimeError("I couldn't send the wake-up signal to your PC. "
                                   f"Check that the cable is in {config.WOL_INTERFACE} and setup.sh has run.")
        return "Sent the wake-up signal to your PC. It should turn on in a few seconds."


# ---------------------------------------------------------------------------
# "Shut down my PC": a tiny listener on the PC (scripts/windows/shutdown-listener.ps1)
# accepts "SHUTDOWN <secret>" only on the cable's address, only from the Pi.
# ---------------------------------------------------------------------------
_armed_turn = None  # the question in which shutting down was first asked for


def send_shutdown(ip, port, secret):
    """Ask the PC's listener to shut down. Returns its one-word answer (OK / DENIED)."""
    with socket.create_connection((ip, port), timeout=3) as s:
        s.sendall(f"SHUTDOWN {secret}\n".encode())
        return s.recv(64).decode(errors="replace").strip()


if config.PC_SHUTDOWN_SECRET:  # only offer this to Claude when the PC's listener is set up
    @tool(
        "Shut down the user's PC. Never shut down without asking first: call with confirmed=false, "
        "ask the user 'Are you sure you want to shut down your PC?', and only after they say yes "
        "in their next reply call again with confirmed=true.",
        {"confirmed": {"type": "boolean",
                       "description": "true only once the user has answered yes to 'are you sure?'"}},
    )
    def shutdown_computer(confirmed):
        global _armed_turn
        import voice_orb.tools as registry  # its question counter, read at call time

        # The yes must come in a later reply than the request (within 2), not in the same breath.
        if not (confirmed and _armed_turn is not None and _armed_turn < registry.turn <= _armed_turn + 2):
            _armed_turn = registry.turn
            return ("Not shut down yet. Ask the user: 'Are you sure you want to shut down your PC?' "
                    "and wait for their answer.")
        _armed_turn = None
        try:
            answer = send_shutdown(config.PC_IP, config.PC_SHUTDOWN_PORT, config.PC_SHUTDOWN_SECRET)
        except OSError:
            raise RuntimeError("I can't reach your PC. Is it turned on?")
        if answer != "OK":
            raise RuntimeError("Your PC refused the shutdown. Check PC_SHUTDOWN_SECRET in .env.")
        return "Your PC is shutting down in 10 seconds."
