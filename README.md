# Hack Apertus Basel — Challenge Partner: Helbling

**Team CatLovers** — Bhuvanesh Dinesh Wadhwani, Anastasiia Khitrova, Artur Zavistovskyi, Dmytro Murza, Yitian Zhou

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions.
Every project keeps the same layout, so organizers and judges find the same
things in the same place.

Submissions must use the v1.5 Apertus model family.
The submission must comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the [model and challenge requirements](https://hackapertus.notion.site/basel-challenges-model-requirements)

## 🎯 The Challenge

Apertus Identity Check - Can A Robot Verify Its Guest?

### Our project: a night concierge for room access

A guest's key card stops working at night and nobody is at the desk. Apertus talks with the guest in their language,
works out what happened (key broken, phone forgotten, no smartphone at all, someone after another guest's room) and
chooses how they confirm: a **passkey** enrolled at check-in, or a printed **recovery card + PIN** for guests without a
usable phone, with staff as the last resort. The guest never gives a name, room number or document. A deterministic
backend enforces the rules and takes every access decision; no model output can grant access. We fine-tuned
Apertus-8B with LoRA on synthetic conversations: on 90 held-out scenarios outcome accuracy rose from 76% (base) to
83%, and the right verification pathway from 22 to 34 of 40.

- Write-up, evaluation and how to run it: [technical_report.md](technical_report.md) (PDF: [CatLovers_Report.pdf](CatLovers_Report.pdf))
- Design and security details: [docs/implementation_notes.md](docs/implementation_notes.md)

**Quick start** (details and options in Section 8 of the technical report):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1                # macOS/Linux: source .venv/bin/activate
pip install -r src/requirements.txt
copy .env.example .env                       # set LLM_NAME, LLM_BASE_URL, LLM_API_KEY
cd src
uvicorn app.main:app --port 8000             # front desk: http://localhost:8000/checkin, guest: http://localhost:8000
```

## 🔧 Resources & Tools

Check our resources & tools page for detailed information:
[Resources & Tools](https://hackapertus.notion.site/basel-resources-tools)

| Models           | URL                                      |
|------------------|------------------------------------------|
| Apertus v1.5 8B  | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B)  |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

## The structure

Keep the files and directories as shown below — don't rename or move them.

| Path | What it is |
| --- | --- |
| `README.md` | The submission requirements |
| `technical_report.md` | The deeper write-up: architecture, evaluation, limitations |
| `challenge_description.md` | Complete Challenge description incl. deliverables 
| `LICENSE` | Apache-2.0 |
| `src/` | Your code |

Our additions to the template layout:

| Path | What it is |
| --- | --- |
| `CatLovers_Report.pdf` | Technical report as PDF, built from `technical_report.md` with `src/scripts/export_report_pdf.py` |
| `docs/` | `implementation_notes.md`, report figures, evaluation results, training logs, pitch page (`docs/presentation/`, served at `/show/`) |
| `src/app/` | Backend: FastAPI endpoints, Apertus orchestrator, policy engine, passkey and recovery-card checks |
| `src/frontend/` | Guest page (chat, voice, passkey and card forms) and front desk with the room grid |
| `src/data/synthetic/` | Synthetic reservations and held-out evaluation sets |
| `src/finetuning/`, `src/weights/` | Training data and scripts, the trained LoRA adapter |
| `src/scripts/` | Evaluation, phone demo (HTTPS tunnel), report screenshots |
| `src/tests/` | pytest suite (offline, Apertus scripted) |

## Environment

- Include instructions for running the project in your technical report.
- Use the following environment variables:
```
LLM_NAME — name and version of the model
LLM_BASE_URL — endpoint base URL
LLM_API_KEY — your API key
```

## 📦 Submission Requirements & Deliverables

The submission must:
1. follow the template repo and include all prerequisite files and definitions
2. run end-to-end when judges try to run it

### Git repo (URL)
- Create your repo from this template (**Use this template**).
- Keep the layout as it is: don't rename or move its files.
- Set the repo to PUBLIC (Settings --> Collaborators --> Manage Visibility)
- Submit the URL of YOUR Git repo.

### Technical Report (pdf)
- Update [technical_report.md](technical_report.md) in this repository with all the details for your submission.
- Upload a pdf of your technical report to the root of the repo, named as `TeamName_Report.pdf`.
- Format: pdf, max. 6 pages w/o references
- Submit the pdf of the technical report.

### Demo video (URL)
- Max. 2 min demo video of your prototype
- Add the link to the **Demo** field at the top of [technical_report.md](technical_report.md)
- Submit the URL of the video.

### Pitch deck (pdf)
- Max. 10 slides

## Getting started

1. Click **Use this template** to create your own repository.

## License

All Hack Apertus projects are open-sourced. Please check our Terms & Conditions for specific licensing details (6. What you build is open source): https://hackapertus.ch/terms-and-conditions

## Support

### FAQ
💡 https://hackapertus.ch/faq

### Contact

💬 In case you have questions, join the conversation on Discord. Alternatively, send an email to “hello@hackapertus.ch”.
