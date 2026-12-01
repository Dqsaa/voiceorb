"""
Speech-to-text with faster-whisper (free, runs locally on CPU).

The model (~150 MB for "base", ~500 MB for "small") is downloaded once into
your user cache folder (setup.sh does it on the Pi). After that it loads
offline. Switching WHISPER_MODEL in .env downloads the new one on the next start.

Test it on its own:
    python -m voice_orb.audio.transcriber
It records 5 seconds from the mic and prints what you said.
"""

from voice_orb import config, timing


class Transcriber:
    def __init__(self, model_name=config.WHISPER_MODEL):
        # Import here so other files can import this module quickly.
        from faster_whisper import WhisperModel

        # int8 = smaller numbers, much faster on CPU with little accuracy loss
        options = dict(device="cpu", compute_type="int8", cpu_threads=config.WHISPER_THREADS)
        print(f"Loading Whisper model '{model_name}'...")
        try:
            # Already downloaded: load it without contacting the internet (fast, works offline).
            self.model = WhisperModel(model_name, local_files_only=True, **options)
        except Exception:
            print(f"Whisper model '{model_name}' isn't downloaded yet; downloading it...")
            try:
                self.model = WhisperModel(model_name, **options)
            except Exception as e:
                raise RuntimeError(
                    f"Whisper model '{model_name}' isn't downloaded and couldn't be downloaded ({e}). "
                    "Check the internet connection and the WHISPER_MODEL name in .env "
                    "(e.g. base.en, tiny.en, small.en).") from e

    def transcribe(self, audio):
        """Turn a 16 kHz float32 numpy array into text. Returns "" for silence."""
        if audio is None or len(audio) < config.SAMPLE_RATE * 0.3:  # under 0.3 s: ignore
            return ""
        start = timing.now()
        peak = float(abs(audio).max())
        if 0.0 < peak < 0.5:  # quiet (e.g. talking from across the room): bring it up to a normal level
            audio = audio * (0.5 / peak)
        segments, _info = self.model.transcribe(
            audio,
            language="en",            # skip language detection (faster)
            beam_size=1,              # greedy decoding: fastest
            vad_filter=True,          # skip silent parts
            without_timestamps=True,  # we only need the words
        )
        # segments is a generator (lazy list); join all the pieces of text.
        text = " ".join(seg.text.strip() for seg in segments).strip()
        timing.log("whisper", start, f"({len(audio) / config.SAMPLE_RATE:.1f}s of audio, "
                                     f"{config.WHISPER_MODEL}, {config.WHISPER_THREADS or 'all'} threads)")
        return text


if __name__ == "__main__":
    from voice_orb.audio.recorder import MicError, check_microphone, record_seconds

    try:
        check_microphone()
        t = Transcriber()
        print("Recording for 5 seconds... say something!")
        audio = record_seconds(5)
        print("Transcribing...")
        text = t.transcribe(audio)
        print("You said:", repr(text) if text else "(nothing detected)")
    except MicError as e:
        print("Error:", e)
