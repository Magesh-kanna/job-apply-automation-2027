#!/usr/bin/env bash

# Script to launch Google Chrome on macOS with remote debugging enabled on port 9222.
# This allows Playwright to attach directly to your real browser session without bot detection.

PROFILE_DIR="$HOME/Library/Application Support/Google/Chrome/LinkedInAutomationProfile"

echo "==========================================================="
echo " Starting Google Chrome with Remote Debugging (port 9222)"
echo " Profile directory: $PROFILE_DIR"
echo "==========================================================="
echo "Steps:"
echo " 1. A new Chrome window will open."
echo " 2. Navigate to https://www.linkedin.com and log in manually (complete 2FA if prompted)."
echo " 3. Keep that Chrome window open."
echo " 4. In a separate terminal tab, run: ./run.sh --preview (or --dry-run / --live)"
echo "==========================================================="

if [ -d "/Applications/Google Chrome.app" ]; then
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
        --remote-debugging-port=9222 \
        --user-data-dir="$PROFILE_DIR" \
        --no-first-run \
        --no-default-browser-check \
        "https://www.linkedin.com"
else
    echo "Error: Google Chrome not found at /Applications/Google Chrome.app"
    exit 1
fi

