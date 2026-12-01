"""
Download every model VoiceOrb needs on the Pi (setup.sh runs this):
  - the Piper voice (into models/)
  - the openWakeWord model for WAKE_WORD, plus its two feature models and voice detector
  - the Whisper model (into the usual Hugging Face cache)

    python scripts/download_models.py

Safe to run again: files that are already there are skipped. Each download is
retried and checked, so an error page (GitHub's download links sometimes expire
mid-download) is never saved as if it were a model.
"""

import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voice_orb import config  # noqa: E402

PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
OWW = "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/"
MIN_BYTES = 100_000  # every real model is bigger than this; error pages are tiny


def fetch(url, dest, min_bytes=MIN_BYTES):
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size >= min_bytes:
        print(f"  already have {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 4):
        try:
            tmp = dest.with_suffix(dest.suffix + ".part")
            urllib.request.urlretrieve(url, tmp)
            if tmp.stat().st_size < min_bytes:
                raise ValueError(f"got only {tmp.stat().st_size} bytes (an error page, not a model)")
            tmp.replace(dest)
            print(f"  downloaded {dest.name} ({dest.stat().st_size // 1024} KB)")
            return
        except Exception as e:
            print(f"  {dest.name}: attempt {attempt} failed: {e}")
            time.sleep(3)
    sys.exit(f"Could not download {url}")


if __name__ == "__main__":
    # The voice named by PIPER_VOICE, e.g. .../en_US-lessac-low.onnx -> en/en_US/lessac/low/
    voice = Path(config.PIPER_VOICE)
    lang_region, speaker, quality = voice.stem.split("-")
    url = f"{PIPER}{lang_region.split('_')[0]}/{lang_region}/{speaker}/{quality}/{voice.stem}"
    print(f"Piper voice ({voice.stem}):")
    fetch(url + ".onnx", voice, min_bytes=MIN_BYTES)
    fetch(url + ".onnx.json", voice.with_suffix(".onnx.json"), min_bytes=1000)

    if config.WAKE_WORD and not os.path.exists(config.WAKE_WORD):  # a built-in name, not your own file
        import openwakeword
        if not hasattr(openwakeword, "MODELS"):
            sys.exit("openWakeWord is too old (needs 0.6.0). Run: "
                     ".venv/bin/pip install --no-deps -r requirements-nodeps.txt")
        oww_dir = Path(openwakeword.__file__).parent / "resources" / "models"
        print(f"Wake word ({config.WAKE_WORD}):")
        names = ["melspectrogram.onnx", "embedding_model.onnx", "silero_vad.onnx"]
        names += [Path(m["download_url"]).name.replace(".tflite", ".onnx")
                  for key, m in openwakeword.MODELS.items() if key == config.WAKE_WORD]
        if len(names) == 3:
            sys.exit(f"'{config.WAKE_WORD}' isn't a built-in wake word. Built-in: {', '.join(openwakeword.MODELS)}")
        for name in names:
            fetch(OWW + name, oww_dir / name)

    print(f"Whisper ({config.WHISPER_MODEL}):")
    from faster_whisper import WhisperModel
    WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
    print("  ready")
    print("All models are in place.")
