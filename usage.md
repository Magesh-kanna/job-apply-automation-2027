# Saved Jobs Fetcher & Batch Application Guide

This repository automates collecting your saved jobs from **Naukri**, **Indeed**, and **LinkedIn** using your real **Brave Browser** session (via Chrome DevTools Protocol / Playwright) and batch-applying to them with location-specific resumes.

---

## 1. Repository Files

- `run_brave.sh` — Launches Brave Browser on macOS with `--remote-debugging-port=9222` using a dedicated `JobAutomationProfile`.
- `config.json` — Holds configuration including `"cdp_url": "http://localhost:9222"`.
- `requirements.txt` — Python dependencies (`playwright>=1.40.0`).
- `fetch_saved_jobs.py` — Scrapes saved jobs from Naukri, Indeed, and LinkedIn into `saved_jobs.csv` (and optionally syncs URLs to `career-ops/data/pipeline.md`).
- `apply_saved_jobs.py` — Reads `saved_jobs.csv`, filters by target city (`chennai` / `bengaluru`), applies on Naukri, Indeed, and LinkedIn, and logs outcomes to `apply_results.csv`.
- `apply_external_and_manual.py` — Revisits jobs marked `EXTERNAL_SITE` in `apply_results.csv`, follows redirects to company/ATS sites, uploads the matching resume, fills standard form fields screen-by-screen, and updates `apply_results.csv`.
- `resume/` — Location-specific resumes:
  - `resume/chennai/Resume.pdf`
  - `resume/bengaluru/Resume.pdf`
- `saved_jobs.csv` — Exported list of saved jobs (`source`, `company`, `title`, `location`, `experience`, `salary`, `job_url`, `fetched_at`).
- `apply_results.csv` — Application audit log (`source`, `company`, `title`, `location`, `target_city`, `resume_used`, `status`, `details`, `job_url`, `timestamp`).

---

## 2. Prerequisites & Setup

1. **Python virtual environment** (`.venv`):
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. **Brave Browser** installed at `/Applications/Brave Browser.app/Contents/MacOS/Brave Browser` (macOS).
3. **Resumes**: Place your PDF resumes at:
   - `resume/chennai/Resume.pdf`
   - `resume/bengaluru/Resume.pdf`
4. **Candidate details** (if adapting for another person/role):
   - Update `CANDIDATE` and `detect_target_city()` in `apply_saved_jobs.py` and `apply_external_and_manual.py` (name, email, phone, experience, notice period, current/expected CTC, GitHub URL, and target city keywords).

---

## 3. Step 1 — Start Brave with Remote Debugging

Playwright connects to your open Brave session on port `9222` so you can use your existing logins without triggering bot detection.

> **Important:** Brave must be **completely quit** before launching with `--remote-debugging-port=9222`. If Brave is already running, launching it again prints `Opening in existing browser session.` and port `9222` will not open.

### Option A: Use your default Brave profile (recommended if you are already logged in)
```bash
killall "Brave Browser"
"/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" --remote-debugging-port=9222
```

### Option B: Use the dedicated `JobAutomationProfile`
```bash
./run_brave.sh
```

Once Brave opens, verify you are logged in to:
- **Naukri:** `https://www.naukri.com/mnjuser/savedjobs`
- **Indeed:** `https://myjobs.indeed.com/saved`
- **LinkedIn:** `https://www.linkedin.com/jobs-tracker/`

You can verify port `9222` is active by running:
```bash
curl -s http://localhost:9222/json/version
```

---

## 4. Step 2 — Fetch Saved Jobs (`fetch_saved_jobs.py`)

Run the fetcher to collect saved jobs from all three platforms into `saved_jobs.csv`:

```bash
.venv/bin/python fetch_saved_jobs.py --source all --output saved_jobs.csv --no-sync
```

### Useful Flags
- `--source {all,naukri,indeed,linkedin}` — Fetch from all platforms or a single platform (default: `all`).
- `--output <path>` — Output CSV path (default: `saved_jobs.csv`).
- `--cdp-url <url>` — Override CDP URL from `config.json` (default: `http://localhost:9222`).
- `--no-sync` — Skip appending fetched URLs to `career-ops/data/pipeline.md`.
- `--pipeline <path>` — Custom path for `pipeline.md` (default: `career-ops/data/pipeline.md`).

---

## 5. Step 3 — Batch Apply to Jobs (`apply_saved_jobs.py`)

Run the batch applier against `saved_jobs.csv`:

```bash
.venv/bin/python apply_saved_jobs.py --source all
```

To run only a single platform (for example, if another platform hit a CAPTCHA):
```bash
.venv/bin/python apply_saved_jobs.py --source linkedin
```

### How It Works
- Filters `saved_jobs.csv` for jobs matching **Chennai** (`resume/chennai/Resume.pdf`) or **Bengaluru / Bangalore** (`resume/bengaluru/Resume.pdf`).
- Skips any `job_url` already recorded in `apply_results.csv` as `APPLIED` or `ALREADY_APPLIED`.
- Stops immediately if a CAPTCHA/anti-bot gate (`BLOCKED_CAPTCHA`) is encountered.

---

## 6. Step 4 — Revisit External Site Jobs (`apply_external_and_manual.py`)

Jobs that redirect to external company career pages or ATS portals (Workday, Eightfold, Darwinbox, SmartRecruiters, etc.) are initially logged as `EXTERNAL_SITE` in `apply_results.csv`. Run:

```bash
.venv/bin/python apply_external_and_manual.py
```

### How It Works
- Reads all `EXTERNAL_SITE` rows from `apply_results.csv`.
- Unwraps LinkedIn safety redirect URLs (`linkedin.com/safety/go/...`), follows Naukri `Apply on company site` tabs, and follows Indeed external `applystart` links.
- Walks through up to 8 screens per site: uploads the city-matched `Resume.pdf`, fills standard candidate fields, checks consent boxes, and clicks `Next` / `Continue` / `Submit`.
- Updates `apply_results.csv` in place after each job.

---

## 7. Understanding `apply_results.csv` Statuses

| Status | Meaning |
| --- | --- |
| `APPLIED` | Application submitted or Apply action completed. |
| `ALREADY_APPLIED` | You had already applied to this job on the platform. |
| `EXPIRED_OR_CLOSED` | Job posting is expired, closed, or returned a 404. |
| `EXTERNAL_SITE` | Redirects to an external company/ATS site (handled by `apply_external_and_manual.py`). |
| `NEEDS_MANUAL_INPUT` | Platform modal/chatbot (e.g., LinkedIn Easy Apply / Indeed SmartApply / Naukri chatbot) has custom required questions. |
| `NEEDS_USER_ACTION` | External site could not be auto-completed across all screens (e.g., general `/careers` landing page or custom ATS fields). |
| `LOGIN_OR_SIGNUP_REQUIRED` | External portal requires creating an account or signing in. |
| `BLOCKED_CAPTCHA` | CAPTCHA, Cloudflare, or OTP verification gate encountered; complete manually in Brave. |
| `SKIPPED_NO_BUTTON` | No Apply button found on the job page. |

---

## 8. Troubleshooting

- **`Opening in existing browser session.` when starting Brave:** Brave was still running in the background. Run `killall "Brave Browser"` first, then relaunch with `--remote-debugging-port=9222`.
- **`Connection refused` on `localhost:9222`:** Verify Brave was started with `--remote-debugging-port=9222` and check `curl -s http://localhost:9222/json/version`.
- **CAPTCHA or Login wall on a job:** Complete the CAPTCHA, OTP, or sign-in manually in the open Brave window, then re-run for that source or complete the application directly.
- **Adapting for other cities or job roles:** Update `detect_target_city()` and `CANDIDATE` in `apply_saved_jobs.py` and `apply_external_and_manual.py`, and add the corresponding `Resume.pdf` under `resume/<city>/Resume.pdf`.
