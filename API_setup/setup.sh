#!/usr/bin/env bash
# Setup for macOS / Linux. Run in this folder:  bash setup.sh
set -e
cd "$(dirname "$0")"

PY=""
for c in python3.12 python3.11 python3.10 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
    PY="$c"; break
  fi
done
[ -z "$PY" ] && { echo "!! Python 3.10+ not found. Install it from https://python.org"; exit 1; }

[ -d .venv ] || { echo "==> Creating .venv ($PY)..."; "$PY" -m venv .venv; }
VPY=.venv/bin/python

echo "==> Installing packages (takes a few minutes)..."
"$VPY" -m pip install --upgrade pip --quiet
"$VPY" -m pip install -r requirements.txt --quiet

"$VPY" -m ipykernel install --user --name hackapertus --display-name "Python (hackapertus)"

[ -f .env ] || cp .env.example .env
[ -f token.txt ] || touch token.txt

if [ -s token.txt ] || grep -q '^APERTUS_API_KEY=.' .env; then
  echo "==> Testing Apertus..."
  "$VPY" apertus.py --list-models
  "$VPY" apertus.py "Say hello to the Basel hackathon in one sentence."
else
  echo "==> No key yet: paste it into token.txt, then run: python apertus.py --list-models"
fi

echo
echo "Done. Next:"
echo "  source .venv/bin/activate"
echo "  python apertus.py \"Hello\""
