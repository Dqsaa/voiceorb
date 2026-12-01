"""
Smart plugs (TP-Link Tapo / Kasa) on your local Wi-Fi, via python-kasa.

The plugs are listed in config.PLUGS (name -> IP address). To add one, e.g. a
fan: put FAN_IP=... in .env and add "fan": os.getenv("FAN_IP") to PLUGS.

Test without Claude:
    python -m voice_orb.tools light_status device="desk light"
    python -m voice_orb.tools light_on device="desk light"
"""

import asyncio
import threading

from voice_orb import config
from voice_orb.tools import tool

_loop = None    # one background asyncio loop for all plugs (it sleeps when idle)
_devices = {}   # ip -> connected device, kept so later commands reuse the login session


def _run(coro, timeout=12):
    """Run a python-kasa coroutine on the background loop and wait for the result."""
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_loop.run_forever, daemon=True, name="smart-plugs").start()
    return asyncio.run_coroutine_threadsafe(coro, _loop).result(timeout)


async def _switch(ip, on):
    """Turn the plug on/off (on=None: just read it). Returns True if it's on."""
    from kasa import AuthenticationError, Credentials, Discover  # loaded only when a plug is used

    for attempt in (1, 2):
        try:
            dev = _devices.get(ip)
            if dev is None:  # first use: connect and log in once
                dev = await Discover.discover_single(
                    ip, credentials=Credentials(config.TAPO_USERNAME, config.TAPO_PASSWORD), timeout=5)
                _devices[ip] = dev
            if on is not None:
                await (dev.turn_on() if on else dev.turn_off())
            await dev.update()
            return dev.is_on
        except AuthenticationError:
            raise
        except Exception:
            _devices.pop(ip, None)  # e.g. the plug restarted and the old session is gone: reconnect once
            if attempt == 2:
                raise


def _control(device, on):
    from kasa import AuthenticationError

    name = device.lower().strip()
    if name not in config.PLUGS:
        return f"I don't know a plug called '{device}'. Plugs: {', '.join(config.PLUGS)}"
    try:
        is_on = _run(_switch(config.PLUGS[name], on))
    except AuthenticationError:
        raise RuntimeError(f"The {name} rejected the login. Turn on Third-Party Compatibility in the Tapo app "
                           "(Me > Third-Party Services), and check TAPO_USERNAME and TAPO_PASSWORD in .env.")
    except Exception:
        raise RuntimeError(f"I can't reach the {name}.")
    return f"The {name} is {'on' if is_on else 'off'}."


if config.PLUGS:  # only offer these tools to Claude when at least one plug is set up
    _DEVICE = {"device": {"type": "string", "enum": list(config.PLUGS),
                          "description": "Which plug: " + ", ".join(config.PLUGS)}}

    @tool("Turn a smart plug on (e.g. the desk light).", _DEVICE)
    def light_on(device):
        return _control(device, True)

    @tool("Turn a smart plug off.", _DEVICE)
    def light_off(device):
        return _control(device, False)

    @tool("Check whether a smart plug is on or off.", _DEVICE)
    def light_status(device):
        return _control(device, None)
