#!/data/data/com.termux/files/usr/bin/sh
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || { echo "Run sh scripts/install_termux.sh first."; exit 1; }
exec .venv/bin/python main.py
