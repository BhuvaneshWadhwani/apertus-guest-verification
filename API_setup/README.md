# Apertus API client

Minimal Python client for Apertus v1.5 via the OpenAI-compatible gateway `https://gateway.keera.ch/api/v1`.

## Setup (run in this folder)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
# paste the API key into token.txt (one line), then:
python apertus.py --list-models
python apertus.py "Hello, who are you?"
```

## Models
| Name | Short name | Tool calls |
|---|---|---|
| `apertus-v1-5-8b` (default) | `8b` | yes |
| `apertus-v1-5-70b` | `70b` | yes |
| `apertus-v1-5-8b-thinking` | `8b-thinking` | no |
| `apertus-v1-5-70b-thinking` | `70b-thinking` | no |

## Usage
```python
from apertus import Apertus
print(Apertus().chat("Hi!", system="Answer briefly."))
print(Apertus("70b").chat("Explain RAG in one sentence."))
print(Apertus().chat("What is in this image?", images=["photo.jpg"]))
data = Apertus().extract_json("Invoice #42, total CHF 1250", schema_hint='{"invoice_no": str, "total": float}')
msg = Apertus().complete([{"role": "user", "content": "Weather in Basel?"}], tools=[...]); print(msg.tool_calls)
```

Never commit `token.txt`.
