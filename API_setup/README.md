# Hack Apertus Basel: team setup

The Apertus model runs on the CSCS servers, so you don't need a GPU. Your laptop only sends requests.

## 1. Install
You need **Python 3.10 or newer** (check with `python --version`). Download it from https://python.org if you don't have it.

Open a terminal **in this folder** and run:

**Windows (PowerShell)**
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

**macOS / Linux**
```bash
bash setup.sh
```

The script creates a `.venv`, installs the packages, registers the Jupyter kernel "Python (hackapertus)" and creates `.env`.

## 2. API key
Paste the API key (get it from your team, privately) as **one line** into `token.txt` and save.
Never commit it: `token.txt` and `.env` are already in `.gitignore`.

## 3. Test
**Windows**
```powershell
.\.venv\Scripts\Activate.ps1
python apertus.py --list-models
python apertus.py "Hello, who are you?"
python apertus.py -m 70b "Hello, who are you?"
```
**macOS / Linux**
```bash
source .venv/bin/activate
python apertus.py --list-models
python apertus.py "Hello, who are you?"
```
You should see 4 models and an answer. A `401` error means the key is wrong.

Notebook: open `quickstart.ipynb` in VS Code → **Select Kernel** → **Python (hackapertus)** → **Run All**.

## Models (Keera Gateway: `https://gateway.keera.ch/api/v1`)
| Name | Short | Tool calls | Use for |
|---|---|---|---|
| `apertus-v1-5-8b` (default) | `8b` | yes | fast iteration |
| `apertus-v1-5-70b` | `70b` | yes | best quality |
| `apertus-v1-5-8b-thinking` | `8b-thinking` | no | reasoning |
| `apertus-v1-5-70b-thinking` | `70b-thinking` | no | reasoning |

## Usage in code
```python
from apertus import Apertus

llm = Apertus()            # 8b by default; Apertus("70b"), Apertus("8b-thinking")
llm.chat("question", system="role and rules")
llm.chat("What is in the photo?", images=["photo.jpg"])
llm.extract_json(text, schema_hint='{"total": float, "date": str}')

msg = llm.complete([{"role": "user", "content": "Weather in Basel?"}], tools=[...])
msg.tool_calls             # tool calling (8b / 70b only)

llm.last_usage, llm.last_latency   # tokens and time, useful for cost evaluation
```

## Rules to remember
- At runtime only **Apertus** and open-weights models (embeddings, OCR, STT). **No** GPT, Claude or Gemini APIs.
- Deadline: **Fri 5.12, 14:30** on sprintd. Submit a public repo, a demo video (≤ 2 min), a pitch PDF (≤ 10 slides) and a tech report PDF (≤ 6 pages).

## Files
| File | What |
|---|---|
| `apertus.py` | Apertus client |
| `quickstart.ipynb` | connection test + starter code for the challenges |
| `requirements.txt` | packages (no PyTorch) |
| `requirements-local.txt` | only for running the model on your own GPU (Kaggle/Colab) |
| `.env.example` | settings template (copied to `.env` by the setup script) |
