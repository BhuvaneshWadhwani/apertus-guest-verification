"""Optional local speech-to-text (faster-whisper, Whisper base, INT8 on CPU).

Install with `pip install faster-whisper`. Audio never leaves the server, is held only in
memory for the duration of one transcription and is discarded afterwards.
The text pipeline works without this module.
"""

import io
import os

MAX_AUDIO_BYTES = 2_000_000  # roughly 1-2 minutes of compressed speech; clips should be ~10 s
_model = None


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def transcribe(audio: bytes) -> dict:
    global _model
    from faster_whisper import WhisperModel

    if _model is None:
        _model = WhisperModel(os.getenv("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
    buf = io.BytesIO(audio)
    try:
        segments, info = _model.transcribe(buf, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments)
    finally:
        buf.close()  # discard audio right after transcription
    return {"text": text, "language": info.language}
