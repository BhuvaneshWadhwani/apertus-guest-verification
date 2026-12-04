"""Pre-generate concierge voice lines with ElevenLabs (optional).

Only the static texts in app/messages.py are sent: never guest names, rooms, conversations,
recordings or authentication data. Files go to assets/audio/<lang>/<RESPONSE_ID>.mp3 and are
played by the frontend by response ID. The app works without them.

    ELEVENLABS_API_KEY=... python -m scripts.generate_audio            # en, de
    python -m scripts.generate_audio --langs en,de,fr,it --force
"""

import argparse
import os

import httpx

from app import config, messages

API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--langs", default="en,de")
    p.add_argument("--force", action="store_true", help="overwrite existing files")
    args = p.parse_args()

    key = os.getenv("ELEVENLABS_API_KEY")
    voice = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")  # default: a stock ElevenLabs voice
    if not key:
        raise SystemExit("Set ELEVENLABS_API_KEY (in .env or the environment).")
    model = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2")

    for lang in args.langs.split(","):
        out_dir = config.AUDIO_DIR / lang
        out_dir.mkdir(parents=True, exist_ok=True)
        for rid in messages.RESPONSES:
            path = out_dir / f"{rid}.mp3"
            if path.exists() and not args.force:
                continue
            r = httpx.post(API.format(voice=voice), headers={"xi-api-key": key},
                           json={"text": messages.text(rid, lang), "model_id": model}, timeout=60)
            r.raise_for_status()
            path.write_bytes(r.content)
            print(f"wrote {path.relative_to(config.ROOT)}")


if __name__ == "__main__":
    main()
