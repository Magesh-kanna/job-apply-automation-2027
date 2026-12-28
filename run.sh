#!/usr/bin/env bash

# Wrapper script to execute the LinkedIn DM automation engine using the local venv

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -d ".venv" ]; then
    echo "Virtual environment not found. Please install first."
    exit 1
fi

"$SCRIPT_DIR/.venv/bin/python3" main.py "$@"

