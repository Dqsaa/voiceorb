# VoiceOrb

**A personal voice assistant powered by Claude, with a GPU-rendered energy orb as its face.** It runs as a small desktop widget on Windows, or as a fullscreen kiosk on a Raspberry Pi 5 with a touchscreen: the same Python codebase, in two modes.

<!-- DEMO: record a short clip, save it as docs/demo.gif (or link a YouTube video), then delete
     this comment's start and end markers so the image below shows:
<p align="center">
  <img src="docs/demo.gif" alt="VoiceOrb demo: asking it to turn on the desk light" width="480">
</p>
-->

<!-- Screenshot: e.g. docs/orb.png (assets/orb.png is the app icon, rendered from the same shader) -->
<p align="center">
  <img src="assets/orb.png" alt="The VoiceOrb energy orb" width="180">
</p>

Say **"hey jarvis"** (on the Pi), hold **F9** (on Windows), or tap the orb, then speak. VoiceOrb transcribes you locally, asks Claude, runs whatever tools Claude picks (lights, volume, waking or shutting down a PC), and answers out loud. The orb's colors and motion show what it's doing: listening, thinking, or speaking. Speech-to-text and text-to-speech both run on the device; only the text of what you say is sent to Claude.

## Features

- **Voice in, voice out:** local speech recognition (faster-whisper), Claude for understanding and answers, a local voice for replies (Windows SAPI, or Piper neural TTS on the Pi).
- **Fast replies:** Claude's answer is streamed, and the first sentence starts playing while the rest is still being written. Silence detection adapts to the room's background noise.
- **Tool use:** Claude can call Python functions. Built in: smart plug on/off (TP-Link Tapo), volume, time, Wake-on-LAN, a confirmed PC shutdown, and on Windows, opening apps, locking the screen and media keys. Adding a tool is one decorated function.
- **Short memory:** follow-up questions like "make it louder" work.
- **GPU energy orb:** a GLSL fragment shader (domain-warped noise on a sphere) rendered in a `QOpenGLWidget`. Python sends just ~8 numbers per frame, so the animation costs about 1-4% of one CPU core. A painted fallback is used if OpenGL is missing.
- **Raspberry Pi kiosk:** fullscreen on a 3.5" touchscreen, wake word (openWakeWord), screen dimming at night, a systemd service that restarts on failure, logs kept in RAM to spare the SD card, and one-command setup.
- **Windows desktop widget:** a frameless, always-on-top orb you can drag, with a tray menu, start-with-Windows, and a packaged `.exe`.
- **Timing logs** for every stage (recording, Whisper, each Claude call and tool, speech synthesis) to find what's slow.

## How it works

```mermaid
flowchart LR
    A["Wake word / F9 / tap"] --> B["Recorder<br/>(mic, adaptive silence)"]
    B --> C["Whisper<br/>(local speech-to-text)"]
    C --> D["Claude API<br/>(streamed, tool use)"]
    D <--> E["Tools<br/>(plug, volume, PC on/off...)"]
    D -- "sentence by sentence" --> F["Voice<br/>(SAPI / Piper)"]
    F --> G["Speaker"]
    B & D & F -. "state + audio level" .-> H["Orb<br/>(GLSL shader)"]
```

A background thread runs the voice pipeline and reports its state to the Qt UI thread through signals, so the orb never freezes. More detail is in [For developers](#for-developers).

## Hardware

| | Windows | Raspberry Pi |
|---|---|---|
| Computer | Any Windows 10/11 PC | Raspberry Pi 5 (8 GB), Raspberry Pi OS 64-bit |
| Screen | Your desktop | 3.5" SPI touchscreen, 480x320 (e.g. 52Pi KZ-0060) |
| Audio | Any mic + speakers/headset | USB mic + speaker |
| Optional | | TP-Link Tapo smart plug; an Ethernet cable to a PC for Wake-on-LAN and shutdown |

You also need a Claude API key from the [Claude Console](https://console.anthropic.com).

---

# Windows

Speech-to-text runs locally on your PC (free). Only the text of what you say is sent to Claude.

## 1. One-time setup (PowerShell)

You need Python 3.10+ (`python --version`) and an API key from https://console.anthropic.com → **API Keys**.

```powershell
cd path\to\voiceorb

# Create a virtual environment (an isolated folder of packages, like a per-project classpath)
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # your prompt now starts with (.venv)
pip install -r requirements.txt

# Create your .env file, then paste your API key into it
Copy-Item .env.example .env
notepad .env
```

> **"running scripts is disabled on this system"?** Run this once:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then activate again.

## 2. Build the app

```powershell
.\scripts\build.ps1
```

This takes a few minutes. It:
- creates the icon
- builds `dist\VoiceOrb\VoiceOrb.exe`
- copies your `.env` next to the .exe
- puts a **VoiceOrb** shortcut on your desktop

**Double-click the desktop shortcut to start it.** No terminal window opens.

The first launch downloads the speech model (~150 MB), so it needs internet and takes a little longer. While it loads, the orb swirls faster and its bubble says *"Warming up..."*. When it's done, the bubble says *"Ready!"*.

> Don't want to build? `.\scripts\shortcut.ps1 -Dev` makes a desktop shortcut that runs the code directly from this folder.

## 3. Using VoiceOrb

**Talk:**
- **Push-to-talk:** hold **F9**, speak, and let go.
- **Click-to-talk:** click the orb and speak. It stops by itself when you go quiet (or click again to stop).

What you said and Claude's reply appear in a speech bubble next to the orb, then fade out. Click the bubble to dismiss it early.

Things to try: *"open Chrome"*, *"set the volume to 20"*, *"pause the music"*, *"next song"*, *"what's the date?"*, then a follow-up like *"make it a bit louder"*.

**What the orb is doing:**

| Orb | Meaning |
|---|---|
| Soft blue sheets drift slowly, the sphere turns, the glow gently breathes | Idle, waiting for you |
| Leans cyan; the sheets twist, flow faster and brighten, and the rim glows stronger the louder you talk | Listening |
| Flows and turns faster in one direction | Thinking (transcribing + asking Claude) |
| Leans purple/pink; the sheets twist and brighten with its voice, word by word | Speaking |
| Brief red tint | Something went wrong (the bubble says what) |
| Gray | Mic is muted |

If your PC has no working OpenGL graphics driver, VoiceOrb uses a simpler painted orb instead.

**Move it:** drag the orb anywhere. It remembers the spot.

**Menu:** right-click the orb, or use the tray icon (left-click the tray icon to show or hide the orb):

| Menu item | What it does |
|---|---|
| Hide orb / Show orb | Hides the orb. VoiceOrb keeps running in the tray, and F9 still works |
| Mute mic | Ignores F9 and clicks until you unmute |
| Start with Windows | Starts VoiceOrb automatically when you sign in. Untick to stop |
| Quit | Closes VoiceOrb |

Only one VoiceOrb runs at a time. Double-clicking the shortcut again does nothing while it's running.

## Settings

Settings you'll change often live in a `.env` file. The packaged app reads **`dist\VoiceOrb\.env`**. Running from source reads `.env` in the project root. Restart VoiceOrb after a change; you don't need to rebuild.

| Setting | Default | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | (required) | Your key. Never commit or share `.env` |
| `CLAUDE_MODEL` | `claude-haiku-5-5` | Cheapest and fastest. `claude-opus-5-5` gives smarter answers but costs much more |
| `WHISPER_MODEL` | `base` | `tiny` is faster and uses ~25 MB less memory; `small` is more accurate but slower and bigger |
| `PTT_KEY` | `f9` | Any [pynput key name](https://pynput.readthedocs.io/en/latest/keyboard.html#pynput.keyboard.Key): `f8`, `ctrl_r`, ... Avoid `space`, because it still types into the window you're in |

All other settings are in [voice_orb/config.py](voice_orb/config.py), in one place: the system prompt, `max_tokens`, effort, history length, voice speed, and the click-to-talk silence timing. Changing those needs a rebuild.

> **Don't share the `dist\VoiceOrb` folder as-is.** It contains your `.env` with your API key. Delete that file from the copy first.

## Updating after you change the code

The .exe contains a copy of the code from when you built it. After you edit any `.py` file:

1. Quit VoiceOrb from the tray. Windows locks the files of a running app.
2. Run `.\scripts\build.ps1` again.

The `.env` file is copied again on each build. The desktop shortcut keeps pointing at the new .exe.

## Troubleshooting

First steps for any problem:
- **Read the log:** `notepad $env:LOCALAPPDATA\VoiceOrb\voiceorb.log`. It records what you said, the replies, and errors.
- **Run the self-test:** `dist\VoiceOrb\VoiceOrb.exe --selftest`, then open the log. It checks the speech engine, the GPU orb, volume control, mic, speech model, tools, and API key, and marks each `[OK]` or `[FAIL]`.
- **Check CPU and memory:** quit VoiceOrb, then run `python scripts\measure.py`. It starts the app, measures it idle, then while you talk. (Task Manager's CPU column under-reports short bursts like animation frames; this counts CPU cycles instead.)

| Problem | Fix |
|---|---|
| Orb glows but never responds | The assistant failed to start (e.g. no internet on the very first launch, so the speech model couldn't download). Check the log, then quit and start VoiceOrb again |
| "No microphone found" | Windows Settings → Privacy & security → Microphone → allow desktop apps |
| Listening, but it never hears you | Set the right default mic in Sound settings. `python -m voice_orb.audio.recorder` shows which mic is used and plays back a test |
| Click-to-talk never stops | Background noise is louder than the silence threshold. Click the orb again to stop, or use F9 |
| "API key was rejected" | Check the right `.env` (see Settings): no quotes and no spaces around `=` |
| F9 does nothing | Some laptops need **Fn+F9**. Or set `PTT_KEY=f8` in `.env`. Also check the mic isn't muted (gray orb) |
| An app won't open | Make sure it's installed. Add or adjust its entry in `APPS` in `voice_orb/tools/system.py`, then rebuild |
| "pause the music" does nothing | The media keys go to whichever app Windows thinks is playing. Start playback once by hand, then try again |
| `build.ps1` fails with "access denied" | VoiceOrb is still running. Quit it from the tray and build again |
| Double-clicking the shortcut does nothing | It's already running. Look for the orb icon in the tray (it may be under the **^** arrow) |

# Raspberry Pi

## Running on the Raspberry Pi

The same code runs on a Raspberry Pi 5 with a small touchscreen, as a kiosk: the orb fills the screen, you say **"hey jarvis"** (or tap the screen) to talk, and it starts by itself at boot.

On the Pi, VoiceOrb uses:
- **Piper** for its voice (local and free), with the orb following the real loudness of the speech
- **openWakeWord** for the wake word, and Whisper **base.en** with 2 CPU threads, so it shares the Pi nicely with other programs
- `wpctl`/`amixer` for volume. Opening apps, locking the screen and media keys are Windows-only, so they're turned off.

**Setup** (Raspberry Pi OS 64-bit, with the screen's driver already working):

```bash
git clone <your repo URL> voiceorb
cd voiceorb
bash setup.sh
```

`setup.sh` does everything once:
- installs system packages
- creates `.venv` and installs the Python packages
- downloads the Piper voice, the wake word model and the Whisper model
- keeps logs in RAM and caps them at 30 MB, so they can't fill or wear out the SD card
- allows screen dimming, and turns on desktop autologin
- installs the VoiceOrb service

Then copy your `.env` into the folder (it makes one from the example if there's none) and reboot. It's safe to run `setup.sh` again after a `git pull`, or after a failed run.

**Copy the project with git, not scp.** Git keeps the Linux line endings the `.sh` and `.service` files need (`.gitattributes` makes sure of it). If you do copy files over from Windows with `scp`, `setup.sh` converts its scripts back to Linux line endings and restarts itself. Other files you copy by hand may still carry Windows line endings.

**openWakeWord** is installed separately with `--no-deps`, pinned in `requirements-nodeps.txt`. Its package lists `tflite-runtime`, which doesn't exist for Python 3.13 on the Pi, and without `--no-deps` pip silently falls back to an old version that doesn't work. VoiceOrb runs it with onnxruntime instead; its real dependencies are in `requirements.txt`. `setup.sh` stops with a clear message if the wrong version ends up installed.

**The service** (`scripts/pi/voiceorb.service`) starts at boot, restarts within 5 seconds if VoiceOrb ever stops, and is capped at 1.5 GB of memory:

| What | Command |
|---|---|
| Status | `systemctl --user status voiceorb` |
| Live logs | `journalctl --user-unit voiceorb -f` |
| Restart (e.g. after editing `.env`) | `systemctl --user restart voiceorb` |
| Stop / don't start at boot | `systemctl --user stop voiceorb` / `systemctl --user disable voiceorb` |
| Self-test | `.venv/bin/python -m voice_orb.main --selftest` |
| Test just the wake word | `.venv/bin/python -m voice_orb.audio.wakeword` |

**Screen:** it dims to 12% after 3 minutes with nothing happening, and after just 20 seconds at night (22:00-07:00). The wake word or a tap brings it back; the first tap on a dimmed screen only wakes it. All of this can be changed in `.env` (see `.env.example`).

**Where the time goes:** every command logs one `[timing]` line per stage: when it decided you'd stopped talking, Whisper, each Claude call (and when its first words arrived), each tool, Piper's synthesis, and the total from the end of your speech to the first audio:

```bash
journalctl --user-unit voiceorb -g timing -n 40      # the last few commands
journalctl --user-unit voiceorb -f -g timing         # live, while you talk to it
```

(On Windows: `findstr timing %LOCALAPPDATA%\VoiceOrb\voiceorb.log`.) Replies are streamed, and the first sentence starts playing while Claude is still writing the rest. If a stage is slow:
- **recording** says it hit the length limit: background noise kept it going; raise `SPEECH_LEVEL`
- **whisper** is slow: try `WHISPER_MODEL=tiny.en`; `WHISPER_THREADS` is 4 (set 2 once the Minecraft server runs)
- **piper synthesis** is slow: try the lighter voice `PIPER_VOICE=/home/<you>/voiceorb/models/en_US-lessac-low.onnx`, then run `.venv/bin/python scripts/download_models.py`
- it stops listening while you're still talking: raise `SILENCE_SECONDS` (default 0.8)

**Talking from across the room:** if it stops listening before you're done, raise `MIC_GAIN` (default 3). If the wake word misses you, lower `WAKE_THRESHOLD` (e.g. 0.4); if it wakes by itself, raise it (e.g. 0.65).

### "Shut down my PC"

A tiny listener on the PC accepts a shutdown command from the Pi, over the Ethernet cable only. The cable gets fixed addresses: Pi `192.168.77.1`, PC `192.168.77.2`. The listener answers only the Pi, only on that address, and only with the shared secret. VoiceOrb always asks "are you sure?" first and needs your yes in your next reply. The PC shuts down 10 seconds later; `shutdown /a` on the PC cancels it.

1. **On the PC**, in PowerShell **as Administrator**, from the project folder:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install-shutdown-listener.ps1 -Mac <your-pc-mac>
   ```
   Pass the MAC of the PC's port cabled to the Pi (from `getmac /v`), e.g. `-Mac AA-BB-CC-DD-EE-FF`. It gives that port the address `192.168.77.2`, makes a secret, allows only the Pi through the firewall, and starts the listener now and at every startup (a scheduled task running as SYSTEM). It prints a line `PC_SHUTDOWN_SECRET=...`.
2. **On the Pi**, put that line in `.env`, run `bash setup.sh` again (it gives `eth0` the address `192.168.77.1`), then `systemctl --user restart voiceorb`.

Listener log: `C:\ProgramData\VoiceOrb\shutdown-listener.log`. To remove it, in an Administrator PowerShell: `Unregister-ScheduledTask "VoiceOrb shutdown listener" -Confirm:$false; Remove-NetFirewallRule -DisplayName "VoiceOrb shutdown listener"`.

### Your own wake word ("yo claude")

openWakeWord can train a custom wake word from synthetic speech only, so you don't need to record yourself:
1. Open the training notebook linked from the openWakeWord project on GitHub ("training custom models", runs in Google Colab, free, about an hour).
2. Enter your phrase (e.g. `yo claude`) and run it. It makes thousands of spoken examples with a text-to-speech voice and trains a small model.
3. Download the `.onnx` file, copy it to the Pi (e.g. `models/yo_claude.onnx`), and set `WAKE_WORD=/home/<you>/voiceorb/models/yo_claude.onnx` in `.env`. Then restart VoiceOrb.

Two-syllable-plus phrases with distinct sounds work best ("yo claude" is short, so expect to tune `WAKE_THRESHOLD`).

### Wake-on-LAN ("turn on my PC")

Put the PC's wired MAC address in `.env` as `PC_MAC=...`. On the Pi, VoiceOrb runs `sudo etherwake -i eth0 <MAC>`: a raw packet out the Ethernet port cabled to the PC, so it works with a direct cable (no router, no IP address) and never goes out Wi-Fi. `setup.sh` allows only that command without a password, and sets every wired connection to link-local and never-default, so the Pi's internet always stays on Wi-Fi. If the PC is on a different port, set `WOL_INTERFACE` in `.env` and run `WOL_INTERFACE=<port> bash setup.sh`.

The PC also has to allow being woken:
- **BIOS/UEFI:** turn on "Wake on LAN" / "Power On by PCI-E", and turn off "ErP" / deep-sleep power saving (it cuts power to the network card).
- **Windows:** Device Manager → your wired adapter → **Power Management**: tick "Allow this device to wake the computer" and "Only allow a magic packet". In **Advanced**, set "Wake on Magic Packet" to Enabled.
- Turn off **Fast Startup**: Control Panel → Power Options → "Choose what the power buttons do".
- The PC must be plugged in by **cable**; Wi-Fi can't receive the packet while the PC is off.

---

## For developers

### Project layout

```
VA/
├── voice_orb/               the Python package
│   ├── main.py              entry point: desktop app, --text mode, --selftest
│   ├── config.py            every setting in one place (reads .env)
│   ├── core/
│   │   ├── assistant.py     the pipeline: hotkey/click → record → transcribe → Claude → speak
│   │   └── brain.py         talks to Claude, runs tools, keeps short history
│   ├── audio/
│   │   ├── recorder.py      mic recording + live mic volume
│   │   ├── transcriber.py   local speech-to-text (faster-whisper)
│   │   ├── speaker.py       text-to-speech: Windows SAPI voice, or Piper on the Pi (loaded once)
│   │   └── wakeword.py      wake word (openWakeWord), Pi by default
│   ├── ui/
│   │   └── orb.py           the energy orb (GLSL shader), its fallback, and the speech bubble
│   └── tools/
│       ├── __init__.py      the tool registry (@tool decorator, run_tool)
│       ├── __main__.py      test tools without Claude
│       ├── system.py        volume, time; open apps and lock screen (Windows)
│       ├── media.py         media keys: play/pause, next, previous, stop (Windows)
│       ├── home.py          smart plugs (TP-Link Tapo)
│       └── pc.py            Wake-on-LAN: turn on your PC
├── assets/                  orb.ico, orb.png (generated from orb.py)
├── scripts/
│   ├── build.ps1            builds the .exe and the desktop shortcut
│   ├── shortcut.ps1         just the desktop shortcut (-Dev to skip building)
│   ├── pi/                  the Pi's systemd service and its start script
│   ├── windows/             the PC's shutdown listener and its installer
│   ├── download_models.py   downloads the Pi's models (setup.sh runs it)
│   ├── make_icon.py         regenerates assets/ from a still frame of the orb
│   └── measure.py           measures the built app's CPU and memory
├── setup.sh                 one-command Raspberry Pi setup
├── VoiceOrb.spec            PyInstaller settings (used by build.ps1)
├── requirements.txt
├── requirements-nodeps.txt  openWakeWord, installed without its tflite dependency (Pi)
├── LICENSE                  MIT
└── .env / .env.example
```

### How it works

```
F9 / click ─► recorder ─► transcriber ─► brain ◄──► tools
              (mic audio)  (faster-whisper) (Claude API) (your PC)
                                             │
                                             ▼
                                          speaker ─► your speakers
                                          (Windows SAPI)

core/assistant.py runs that pipeline on a background thread that sleeps until
F9 or a click. main.py turns its events (state, mic level, words, text) into
Qt signals for ui/orb.py.

The orb is one GLSL fragment shader (in ui/orb.py) running on the GPU. Each
frame Python only eases ~8 numbers (time, swirl, audio level, state weights)
and passes them in as uniforms. Each frame starts on a display refresh
(DwmFlush), as close to 60 FPS as divides evenly (60 Hz screen -> 60 FPS,
144 Hz -> 72, 165 Hz -> 55), and motion uses real elapsed time. Nothing is
drawn while the orb is hidden, minimized or the screen is locked. The mic is
only open while you talk.
```

### Running from source

Run these from the project root with the venv activated (`.\.venv\Scripts\Activate.ps1`):

| What | Command |
|---|---|
| The app, with logs in the terminal | `python -m voice_orb.main` (Ctrl+C or tray → Quit to stop) |
| The app, no console window | `.\.venv\Scripts\pythonw.exe voice_orb\main.py` |
| Chat by typing (no mic needed) | `python -m voice_orb.main --text` (add `--mute` to skip speech) |
| Self-test | `python -m voice_orb.main --selftest` |
| Regenerate the icon after changing the orb | `python scripts\make_icon.py` |

### Testing one piece at a time

| Piece | Command | What should happen |
|---|---|---|
| Mic | `python -m voice_orb.audio.recorder` | Records 3 s, then plays it back |
| Speech-to-text | `python -m voice_orb.audio.transcriber` | Prints what you said |
| Claude | `python -m voice_orb.main --text --mute` | Text chat. Try "what time is it?" |
| Speech | `python -m voice_orb.audio.speaker "Hello there"` | Your PC says it (`--voices` lists voices) |
| Tools | `python -m voice_orb.tools` | Lists the tools and runs `get_time` |
|  | `python -m voice_orb.tools open_app name=notepad` | Notepad opens |
|  | `python -m voice_orb.tools media_control action=play_pause` | Music pauses or plays |

### Adding a new tool

Add a function with the `@tool` decorator to `voice_orb/tools/system.py` or `media.py`:

```python
@tool(
    "Say hello to someone.",
    {"name": {"type": "string", "description": "Who to greet"}},
)
def greet(name):
    return f"Hello, {name}!"
```

Whatever the function returns is sent back to Claude. If it raises an exception, Claude is told the tool failed. For a new group of tools, create a new file in `voice_orb/tools/` and add it to the import line at the bottom of `tools/__init__.py`. Rebuild afterwards so the .exe gets the new tool.

---

## What I learned

<!-- Your own words go here. Some starting points, edit freely: -->

- **Tool use with an LLM:** how a model decides to call a function, and how to keep the request/response loop (and its history) correct.
- **Latency is a pipeline problem:** timing every stage showed the slow part was silence detection, not the AI. Streaming the reply sentence by sentence made it feel much faster.
- **GPU shaders:** writing a GLSL fragment shader, faking 3D on a sphere, and keeping it compatible with both desktop OpenGL and OpenGL ES.
- **Running on small hardware:** systemd services, wake words, SD-card-friendly logging, and packaging that works on Python 3.13 / ARM.
- **Networking basics:** Wake-on-LAN, a direct Ethernet link with fixed addresses, and keeping it off the default route.
- **Security habits:** secrets in `.env` only, a shared secret and firewall rule for the shutdown listener, least privilege (a single sudo rule).

## License

[MIT](LICENSE)
