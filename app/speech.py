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


def _decode(audio: bytes):
    """Browser audio (webm/ogg/mp4) -> 16 kHz mono float32, as Whisper expects. Done here with PyAV directly
    instead of faster_whisper.decode_audio, which passes an argument that PyAV 15 no longer accepts."""
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks = []
    with av.open(io.BytesIO(audio), mode="r") as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
    for out in resampler.resample(None):  # flush
        chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe(audio: bytes) -> dict:
    global _model
    from faster_whisper import WhisperModel

    if _model is None:
        _model = WhisperModel(os.getenv("WHISPER_MODEL", "base"), device="cpu", compute_type="int8")
    samples = _decode(audio)
    try:
        if samples.size < 1600:  # under 0.1 s: nothing to transcribe
            return {"text": "", "language": None}
        segments, info = _model.transcribe(samples, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments)
    finally:
        del samples  # discard audio right after transcription
    return {"text": text, "language": info.language}
