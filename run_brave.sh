#!/usr/bin/env bash

# Script to launch Brave Browser on macOS with remote debugging enabled on port 9222.
# This allows Playwright to attach directly to your real browser session without bot detection.

PROFILE_DIR="$HOME/Library/Application Support/BraveSoftware/Brave-Browser/JobAutomationProfile"
BRAVE_BIN="/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"

echo "==========================================================="
echo " Starting Brave Browser with Remote Debugging (port 9222)"
echo " Profile directory: $PROFILE_DIR"
echo "==========================================================="
echo "Steps:"
echo " 1. A Brave window will open with Naukri and Indeed tabs."
echo " 2. Log in manually to both Naukri and Indeed (complete OTP/2FA if prompted)."
echo " 3. Keep this Brave window open."
echo " 4. In a separate terminal tab, run:"
echo "    .venv/bin/python fetch_saved_jobs.py"
echo "==========================================================="

if [ -x "$BRAVE_BIN" ]; then
    "$BRAVE_BIN" \
        --remote-debugging-port=9222 \
        --user-data-dir="$PROFILE_DIR" \
        --no-first-run \
        --no-default-browser-check \
        "https://www.naukri.com/mnjuser/savedjobs" \
        "https://myjobs.indeed.com/saved"
else
    echo "Error: Brave Browser not found at $BRAVE_BIN"
    exit 1
fi
