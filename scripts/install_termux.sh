#!/data/data/com.termux/files/usr/bin/sh
# No root needed. pycryptodome/aiohttp may compile native code on first install.
set -e
cd "$(dirname "$0")/.."
pkg update -y
pkg install -y python clang make libffi openssl git
python -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py --check
echo "[OK] Installed. Start with: sh scripts/run_termux.sh"
