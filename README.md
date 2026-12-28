# LinkedIn Safe 1st-Degree DM Automation

This project automates sending personalized **first messages** to your 1st-degree LinkedIn connections while strictly enforcing safety guardrails to protect your account.

---

## 🛡️ Safety & Anti-Ban Features Built-In

1. **Daily Safety Cap**: Restricted to **5 messages/day** by default.
2. **First-Message Detection**: Checks the chat history on LinkedIn before typing. If you've ever exchanged messages with that contact before, it automatically **skips** them.
3. **No Duplicate Messaging**: Maintains a local SQLite database (`history.db`) recording every contacted profile so no one is messaged twice across multiple runs or days.
4. **Human Simulation**:
   - Variable keystroke typing delays (35–75ms per character).
   - Natural randomized delays between messages (45–90s).
5. **No Password Storing / Undetectable CDP Connection**: Connects to your real Google Chrome browser via Chrome DevTools Protocol (`--remote-debugging-port=9222`), preserving your normal IP, browser session, extensions, and cookies.

---

## 📁 File Structure

* `config.json` — All user settings (custom message, designation filters, company filters, member count limit).
* `Connections.csv` — Your exported connections file (replace the sample dummy with the one from your downloaded LinkedIn zip).
* `main.py` — The CLI entry point with `--preview`, `--dry-run`, and `--live` options.
* `csv_parser.py` — Robust parser and filter for LinkedIn CSV exports.
* `automation.py` — Browser automation engine (Playwright CDP).
* `database.py` — SQLite database manager for tracking history.
* `run_chrome.sh` — Helper script to launch Google Chrome in debugging mode.
* `run.sh` — Helper script to run the Python automation.

---

## ⚙️ How to Configure `config.json`

Open `config.json` and adjust the fields:

```json
{
  "custom_message": "Hi ${firstname}, hope you're having a productive week! Noticed your profile and wanted to reach out regarding your work at ${company}. Would love to connect and share notes whenever you have a moment.",
  "count_of_members": 5,
  "designation_of_members": [
    "Software Engineer",
    "Technical Lead",
    "Founder"
  ],
  "company_of_members": [],
  "csv_file_path": "Connections.csv",
  "dry_run": true,
  "delay_between_messages_seconds": {
    "min": 45,
    "max": 90
  },
  "cdp_url": "http://localhost:9222"
}
```

### Available Dynamic Variables in `custom_message`:
* `${firstname}` — Contact's first name (e.g. `Sarah`)
* `${lastname}` — Contact's last name (e.g. `Connor`)
* `${fullname}` — Contact's full name
* `${company}` — Company name from LinkedIn
* `${designation}` or `${position}` — Job title from LinkedIn
* **Spintax Support**: You can also use `{Hi|Hello|Hey}` or `{Hope you're having a great week|Hope all is well}` to generate varied text for each person!

---

## 🚀 How to Run (Step-by-Step)

### Step 1: Copy Your CSV
Unzip your LinkedIn export archive, find `Connections.csv`, and place it in this folder (replacing the dummy `Connections.csv`).

### Step 2: Preview Your Matches (No Browser Needed)
To verify your filters without even opening a browser, run:
```bash
./run.sh --preview
```
This displays all connections matching your designation and company criteria, along with the rendered personalized messages.

### Step 3: Launch Google Chrome in Debugging Mode
In your terminal, execute:
```bash
./run_chrome.sh
```
* A new Chrome window will open.
* Log into **[linkedin.com](https://www.linkedin.com)** manually (and complete 2FA if prompted).
* **Keep this Chrome window open.**

### Step 4: Run in Dry-Run Mode (Safe Verification)
In a separate terminal tab, run:
```bash
./run.sh --dry-run
```
The script will connect to your open Chrome browser, visit the matching profiles, open the message window, verify there is no prior message history, and print what it would send—**without clicking Send**.

### Step 5: Run in Live Mode
When you are satisfied with the preview, run:
```bash
./run.sh --live
```
It will ask for a quick confirmation (`y/N`), and then send the personalized messages up to your `count_of_members` limit (5/day) with safe human pacing.

