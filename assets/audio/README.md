Pre-generated voice lines: `<lang>/<RESPONSE_ID>.mp3` (e.g. `en/REQUEST_PASSKEY.mp3`).
Generate with `python -m scripts.generate_audio --langs en,de` (needs `ELEVENLABS_API_KEY`). Only the static
texts in `app/messages.py` are sent to ElevenLabs. The frontend plays a file if it exists and is silent otherwise.
MP3 files are git-ignored.
