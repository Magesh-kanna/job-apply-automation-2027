#!/usr/bin/env python3
"""
Fetch saved jobs from Naukri and Indeed via an open Brave Browser CDP session,
export them (with company list) to CSV, and sync the job links into
career-ops/data/pipeline.md for evaluation and application.

Reuses `connect_to_chrome` from `automation.py` (Playwright CDP).
"""

import argparse
import asyncio
import csv
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin

from playwright.async_api import Page

from automation import connect_to_chrome

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("SavedJobsFetcher")

NAUKRI_SAVED_URL = "https://www.naukri.com/mnjuser/savedjobs"
INDEED_SAVED_URL = "https://myjobs.indeed.com/saved"
LINKEDIN_SAVED_URL = "https://www.linkedin.com/jobs-tracker/"
DEFAULT_PIPELINE_PATH = Path("career-ops/data/pipeline.md")

CSV_FIELDNAMES = [
    "source",
    "company",
    "title",
    "location",
    "experience",
    "salary",
    "job_url",
    "fetched_at",
]


def load_cdp_url(default: str = "http://localhost:9222") -> str:
    """Read cdp_url from config.json if available."""
    config_path = Path("config.json")
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data.get("cdp_url"), str) and data["cdp_url"].strip():
                return data["cdp_url"].strip()
        except Exception:
            pass
    return default


def clean_text(value: Optional[str]) -> str:
    """Collapse whitespace and strip pipe characters that break markdown tables."""
    if not value:
        return ""
    return re.sub(r"\s+", " ", str(value)).replace("|", "-").strip()


async def wait_for_manual_login(page: Page, site_name: str, check_fn) -> None:
    """Pause and prompt the user to log in inside Brave if the page requires auth."""
    if not await check_fn(page):
        return

    print("\n" + "=" * 60)
    print(f"Login or verification required for {site_name}.")
    print("Please complete login in the open Brave Browser window.")
    print("=" * 60)
    await asyncio.to_thread(
        input, f"Press Enter once {site_name} saved jobs are visible... "
    )
    await asyncio.sleep(2.0)


async def _naukri_needs_login(page: Page) -> bool:
    url = page.url.lower()
    if any(token in url for token in ("nlogin", "login", "mnjuser/homepage")):
        return True
    login_btn = await page.query_selector(
        "a#login_Layer, button:has-text('Login'), form[name='loginForm']"
    )
    saved_cards = await page.query_selector_all(
        "article.jobTuple, .srp-jobtuple-wrapper, .cust-job-tuple, [class*='jobTuple']"
    )
    return bool(login_btn and not saved_cards)


async def _indeed_needs_login(page: Page) -> bool:
    url = page.url.lower()
    if any(token in url for token in ("secure.indeed.com/auth", "account/login")):
        return True
    body_text = (await page.inner_text("body")).lower()
    if "sign in" in body_text and "saved" not in url:
        return True
    if "verify you are human" in body_text or "cloudflare" in body_text:
        return True
    return False


async def _linkedin_needs_login(page: Page) -> bool:
    url = page.url.lower()
    if any(token in url for token in ("/login", "/uas/login", "/checkpoint", "authwall")):
        return True
    login_form = await page.query_selector("form.login__form, input#username, a[href*='/login']")
    job_links = await page.query_selector_all('a[href*="/jobs/view/"]')
    return bool(login_form and not job_links)


def _extract_naukri_api_jobs(payload: Any, fetched_at: str) -> List[Dict[str, str]]:
    """Extract jobs from Naukri's saved-jobs JSON API response if intercepted."""
    jobs: List[Dict[str, str]] = []
    candidates: List[Dict[str, Any]] = []

    if isinstance(payload, dict):
        for key in ("jobDetails", "savedJobs", "jobs", "data", "results"):
            val = payload.get(key)
            if isinstance(val, list):
                candidates.extend(item for item in val if isinstance(item, dict))
    elif isinstance(payload, list):
        candidates.extend(item for item in payload if isinstance(item, dict))

    for item in candidates:
        title = clean_text(item.get("title") or item.get("jobTitle"))
        company = clean_text(item.get("companyName") or item.get("company"))
        jd_url = item.get("jdURL") or item.get("jobUrl") or item.get("url") or ""
        if jd_url and not str(jd_url).startswith("http"):
            jd_url = urljoin("https://www.naukri.com", str(jd_url))

        placeholders = item.get("placeholders") or []
        exp = ""
        sal = ""
        loc = clean_text(item.get("location") or item.get("city"))
        if isinstance(placeholders, list):
            for ph in placeholders:
                if not isinstance(ph, dict):
                    continue
                ptype = str(ph.get("type", "")).lower()
                label = clean_text(ph.get("label"))
                if ptype == "experience" and not exp:
                    exp = label
                elif ptype == "salary" and not sal:
                    sal = label
                elif ptype == "location" and not loc:
                    loc = label

        if title and jd_url:
            jobs.append(
                {
                    "source": "naukri",
                    "company": company or "Unknown",
                    "title": title,
                    "location": loc,
                    "experience": exp,
                    "salary": sal,
                    "job_url": str(jd_url).split("?")[0],
                    "fetched_at": fetched_at,
                }
            )
    return jobs


async def _scrape_naukri_dom(page: Page, fetched_at: str) -> List[Dict[str, str]]:
    """Fallback DOM scraper for Naukri saved jobs page."""
    raw_cards = await page.evaluate(
        """() => {
            const selectors = [
                'article.one-theme-job-tuple',
                'article.jobTuple',
                '.srp-jobtuple-wrapper',
                '.cust-job-tuple',
                '[data-job-id]'
            ];
            let cards = [];
            for (const sel of selectors) {
                const found = Array.from(document.querySelectorAll(sel));
                if (found.length > 0) {
                    cards = found;
                    break;
                }
            }
            return cards.map(card => {
                const linkEl = card.querySelector('a.tupleLink, a.title, a[class*="title"], h2 a, h3 a');
                const titleEl = card.querySelector('.title, a.title, a[class*="title"], h2 a, h3 a');
                const compEl = card.querySelector('.org, a.comp-name, a.subTitle, [class*="comp-name"], [class*="company"]');
                const locEl = card.querySelector('.loc, .locWdth, [class*="loc"]');
                const expEl = card.querySelector('.exp, .expwdth, [class*="exp"]');
                const salEl = card.querySelector('.salary, .sal, [class*="sal"]');
                return {
                    title: titleEl ? titleEl.textContent.trim() : '',
                    url: linkEl ? linkEl.href : '',
                    company: compEl ? compEl.textContent.trim() : '',
                    location: locEl ? locEl.textContent.trim() : '',
                    experience: expEl ? expEl.textContent.trim() : '',
                    salary: salEl ? salEl.textContent.trim() : ''
                };
            });
        }"""
    )

    jobs: List[Dict[str, str]] = []
    for card in raw_cards:
        title = clean_text(card.get("title"))
        url = (card.get("url") or "").strip()
        if not title or not url:
            continue
        jobs.append(
            {
                "source": "naukri",
                "company": clean_text(card.get("company")) or "Unknown",
                "title": title,
                "location": clean_text(card.get("location")),
                "experience": clean_text(card.get("experience")),
                "salary": clean_text(card.get("salary")),
                "job_url": url.split("?")[0],
                "fetched_at": fetched_at,
            }
        )
    return jobs


async def fetch_naukri_saved_jobs(page: Page) -> List[Dict[str, str]]:
    """Fetch all saved jobs from Naukri."""
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    api_jobs: List[Dict[str, str]] = []

    async def on_response(response):
        url = response.url.lower()
        if "naukri.com" in url and any(
            k in url for k in ("savedjob", "saved-job", "jobapi")
        ):
            try:
                if "application/json" in (response.headers.get("content-type") or ""):
                    data = await response.json()
                    parsed = _extract_naukri_api_jobs(data, fetched_at)
                    if parsed:
                        api_jobs.extend(parsed)
            except Exception:
                pass

    page.on("response", on_response)
    try:
        logger.info(f"Navigating to Naukri Saved Jobs: {NAUKRI_SAVED_URL}")
        await page.goto(NAUKRI_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3.0)
        await wait_for_manual_login(page, "Naukri", _naukri_needs_login)

        if "savedjobs" not in page.url.lower():
            await page.goto(NAUKRI_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3.0)

        all_dom_jobs: List[Dict[str, str]] = []
        seen_urls: Set[str] = set()
        page_num = 1

        while True:
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await asyncio.sleep(1.5)
            dom_jobs = await _scrape_naukri_dom(page, fetched_at)
            new_count = 0
            for job in dom_jobs:
                if job["job_url"] not in seen_urls:
                    seen_urls.add(job["job_url"])
                    all_dom_jobs.append(job)
                    new_count += 1

            logger.info(f"Naukri page {page_num}: found {new_count} new jobs in DOM.")

            next_btn = await page.query_selector(
                "a.fright.fs14.btn-secondary.br2:not(.disabled), "
                "a:has-text('Next'):not([disabled]), "
                "button:has-text('Next'):not([disabled])"
            )
            if next_btn and await next_btn.is_visible():
                await next_btn.click()
                await asyncio.sleep(2.5)
                page_num += 1
            else:
                break

        combined = api_jobs if len(api_jobs) > len(all_dom_jobs) else all_dom_jobs
        if api_jobs and all_dom_jobs:
            # Merge both sources, preferring API metadata when URLs overlap
            by_url = {j["job_url"]: j for j in all_dom_jobs}
            for j in api_jobs:
                by_url[j["job_url"]] = j
            combined = list(by_url.values())

        logger.info(f"Total Naukri saved jobs fetched: {len(combined)}")
        return combined
    finally:
        page.remove_listener("response", on_response)


async def _scrape_indeed_dom(page: Page, fetched_at: str) -> List[Dict[str, str]]:
    """Scrape saved job cards from Indeed's My Jobs -> Saved page."""
    raw_cards = await page.evaluate(
        """() => {
            const selectors = [
                '[data-testid="saved-job-card"]',
                '.atw-JobInfo',
                'li[class*="job"]',
                '[class*="JobCard"]',
                'div.job_seen_beacon'
            ];
            let cards = [];
            for (const sel of selectors) {
                const found = Array.from(document.querySelectorAll(sel));
                if (found.length > 0) {
                    cards = found;
                    break;
                }
            }

            if (cards.length === 0) {
                // Generic fallback: links containing viewjob?jk= or /rc/clk
                const links = Array.from(document.querySelectorAll('a[href*="viewjob"], a[href*="jk="]'));
                return links.map(a => {
                    const container = a.closest('li, article, div') || a.parentElement;
                    const textLines = container ? container.innerText.split('\\n').map(s => s.trim()).filter(Boolean) : [];
                    return {
                        title: a.textContent.trim(),
                        url: a.href,
                        company: textLines[1] || '',
                        location: textLines[2] || '',
                        salary: ''
                    };
                });
            }

            return cards.map(card => {
                const titleEl = card.querySelector('a[href*="viewjob"], a[href*="jk="], h2 a, [data-testid="job-title"] a, a');
                const compEl = card.querySelector('[data-testid="company-name"], .companyName, [class*="company"]');
                const locEl = card.querySelector('[data-testid="text-location"], .companyLocation, [class*="location"]');
                const salEl = card.querySelector('[data-testid="attribute_snippet_testid"], .salary-snippet-container, [class*="salary"]');
                return {
                    title: titleEl ? titleEl.textContent.trim() : '',
                    url: titleEl ? titleEl.href : '',
                    company: compEl ? compEl.textContent.trim() : '',
                    location: locEl ? locEl.textContent.trim() : '',
                    salary: salEl ? salEl.textContent.trim() : ''
                };
            });
        }"""
    )

    jobs: List[Dict[str, str]] = []
    for card in raw_cards:
        title = clean_text(card.get("title"))
        url = (card.get("url") or "").strip()
        if not title or not url:
            continue
        # Normalize Indeed viewjob URL if jk= query param is present
        jk_match = re.search(r"[?&]jk=([a-zA-Z0-9_-]+)", url)
        if jk_match and "indeed.com" in url:
            host = "https://in.indeed.com" if "in.indeed.com" in url else "https://www.indeed.com"
            url = f"{host}/viewjob?jk={jk_match.group(1)}"

        jobs.append(
            {
                "source": "indeed",
                "company": clean_text(card.get("company")) or "Unknown",
                "title": title,
                "location": clean_text(card.get("location")),
                "experience": "",
                "salary": clean_text(card.get("salary")),
                "job_url": url,
                "fetched_at": fetched_at,
            }
        )
    return jobs


async def fetch_indeed_saved_jobs(page: Page) -> List[Dict[str, str]]:
    """Fetch all saved jobs from Indeed."""
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logger.info(f"Navigating to Indeed Saved Jobs: {INDEED_SAVED_URL}")
    await page.goto(INDEED_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(3.0)
    await wait_for_manual_login(page, "Indeed", _indeed_needs_login)

    if "saved" not in page.url.lower():
        await page.goto(INDEED_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3.0)

    all_jobs: List[Dict[str, str]] = []
    seen_urls: Set[str] = set()
    page_num = 1

    while True:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

        show_more = await page.query_selector(
            "button:has-text('Show more'), button:has-text('Load more')"
        )
        if show_more and await show_more.is_visible():
            await show_more.click()
            await asyncio.sleep(2.0)
            continue

        dom_jobs = await _scrape_indeed_dom(page, fetched_at)
        new_count = 0
        for job in dom_jobs:
            if job["job_url"] not in seen_urls:
                seen_urls.add(job["job_url"])
                all_jobs.append(job)
                new_count += 1

        logger.info(f"Indeed page {page_num}: found {new_count} saved jobs.")

        next_btn = await page.query_selector(
            "a[data-testid='pagination-page-next'], a[aria-label='Next Page'], button:has-text('Next')"
        )
        if next_btn and await next_btn.is_visible():
            await next_btn.click()
            await asyncio.sleep(2.5)
            page_num += 1
        else:
            break

    logger.info(f"Total Indeed saved jobs fetched: {len(all_jobs)}")
    return all_jobs


async def _scrape_linkedin_dom(page: Page, fetched_at: str) -> List[Dict[str, str]]:
    """Scrape saved job cards from LinkedIn's Job Tracker page."""
    raw_cards = await page.evaluate(
        r"""() => {
            const links = Array.from(document.querySelectorAll('a[href*="/jobs/view/"]'))
                .filter(a => (a.innerText || '').trim().toLowerCase() !== 'apply');
            return links.map(a => {
                const ps = Array.from(a.querySelectorAll('p'));
                let title = '';
                if (ps[0]) {
                    const spans = Array.from(ps[0].querySelectorAll('span'))
                        .map(s => (s.innerText || '').trim())
                        .filter(Boolean);
                    const cleanSpan = spans.find(t => !/\(verified job\)/i.test(t));
                    title = cleanSpan || (ps[0].innerText || '').trim();
                }
                const meta = ps[1] ? (ps[1].innerText || '').trim() : '';
                return {
                    title,
                    meta,
                    url: a.href || ''
                };
            });
        }"""
    )

    jobs: List[Dict[str, str]] = []
    for card in raw_cards:
        title = clean_text(card.get("title"))
        url = (card.get("url") or "").strip().split("?")[0]
        if not title or not url:
            continue

        meta = clean_text(card.get("meta"))
        if " · " in meta:
            company, location = [part.strip() for part in meta.split(" · ", 1)]
        else:
            company, location = meta, ""

        jobs.append(
            {
                "source": "linkedin",
                "company": company or "Unknown",
                "title": title,
                "location": location,
                "experience": "",
                "salary": "",
                "job_url": url,
                "fetched_at": fetched_at,
            }
        )
    return jobs


async def fetch_linkedin_saved_jobs(page: Page) -> List[Dict[str, str]]:
    """Fetch all saved jobs from LinkedIn Job Tracker."""
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    logger.info(f"Navigating to LinkedIn Saved Jobs: {LINKEDIN_SAVED_URL}")
    await page.goto(LINKEDIN_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(3.5)
    await wait_for_manual_login(page, "LinkedIn", _linkedin_needs_login)

    if "jobs-tracker" not in page.url.lower() and "saved-jobs" not in page.url.lower():
        await page.goto(LINKEDIN_SAVED_URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3.5)

    all_jobs: List[Dict[str, str]] = []
    seen_urls: Set[str] = set()
    page_num = 1

    while True:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

        dom_jobs = await _scrape_linkedin_dom(page, fetched_at)
        new_count = 0
        for job in dom_jobs:
            if job["job_url"] not in seen_urls:
                seen_urls.add(job["job_url"])
                all_jobs.append(job)
                new_count += 1

        logger.info(f"LinkedIn page {page_num}: found {new_count} new saved jobs.")

        next_btn = await page.query_selector(
            "button:has-text('Next'):not([disabled]), button[aria-label='Next']:not([disabled])"
        )
        if next_btn and await next_btn.is_visible() and await next_btn.is_enabled():
            await next_btn.click()
            await asyncio.sleep(2.5)
            page_num += 1
        else:
            break

    logger.info(f"Total LinkedIn saved jobs fetched: {len(all_jobs)}")
    return all_jobs


def deduplicate_jobs(jobs: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Deduplicate jobs by normalized job_url while preserving order."""
    seen: Set[str] = set()
    unique: List[Dict[str, str]] = []
    for job in jobs:
        url = job.get("job_url", "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(job)
    return unique


def write_jobs_csv(jobs: List[Dict[str, str]], output_path: Path) -> None:
    """Write fetched saved jobs to a CSV file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()
        writer.writerows(jobs)
    logger.info(f"Wrote {len(jobs)} jobs to {output_path}")


def sync_to_career_ops_pipeline(
    jobs: List[Dict[str, str]], pipeline_path: Path = DEFAULT_PIPELINE_PATH
) -> int:
    """
    Append new job URLs into career-ops/data/pipeline.md under `## Pending`
    using the canonical `- [ ] {url} | {company} | {title} | {location}` format.
    """
    if not pipeline_path.exists():
        logger.warning(f"Pipeline file not found at {pipeline_path}; skipping sync.")
        return 0

    content = pipeline_path.read_text(encoding="utf-8")
    existing_urls = set(re.findall(r"https?://[^\s|]+", content))

    new_lines: List[str] = []
    for job in jobs:
        url = job["job_url"].strip()
        if not url or url in existing_urls:
            continue
        existing_urls.add(url)
        parts = [url, job["company"] or "Unknown", job["title"] or "Unknown Role"]
        if job.get("location"):
            parts.append(job["location"])
        new_lines.append("- [ ] " + " | ".join(parts))

    if not new_lines:
        logger.info("No new job URLs to add to career-ops/data/pipeline.md.")
        return 0

    block = "\n".join(new_lines) + "\n"
    pending_match = re.search(r"^## Pending\s*\n", content, flags=re.MULTILINE)
    if pending_match:
        insert_pos = pending_match.end()
        updated = content[:insert_pos] + block + content[insert_pos:]
    else:
        updated = content.rstrip() + "\n\n## Pending\n" + block

    pipeline_path.write_text(updated, encoding="utf-8")
    logger.info(f"Added {len(new_lines)} new URLs to {pipeline_path}")
    return len(new_lines)


def print_company_summary(jobs: List[Dict[str, str]]) -> None:
    """Print unique companies grouped by source."""
    companies = sorted({j["company"] for j in jobs if j.get("company")})
    print("\n" + "=" * 60)
    print(f"Fetched {len(jobs)} saved jobs across {len(companies)} companies:")
    for company in companies:
        count = sum(1 for j in jobs if j["company"] == company)
        print(f"  - {company} ({count})")
    print("=" * 60)


async def run(args: argparse.Namespace) -> None:
    cdp_url = args.cdp_url or load_cdp_url()
    logger.info(f"Connecting to Brave Browser via CDP at {cdp_url}...")
    playwright, browser, _context, page = await connect_to_chrome(cdp_url)

    all_jobs: List[Dict[str, str]] = []
    try:
        if args.source in ("all", "naukri"):
            all_jobs.extend(await fetch_naukri_saved_jobs(page))
        if args.source in ("all", "indeed"):
            all_jobs.extend(await fetch_indeed_saved_jobs(page))
        if args.source in ("all", "linkedin"):
            all_jobs.extend(await fetch_linkedin_saved_jobs(page))
    finally:
        await browser.close()
        await playwright.stop()

    unique_jobs = deduplicate_jobs(all_jobs)
    write_jobs_csv(unique_jobs, Path(args.output))

    if not args.no_sync:
        sync_to_career_ops_pipeline(unique_jobs, Path(args.pipeline))

    print_company_summary(unique_jobs)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch saved jobs from Naukri, Indeed, and LinkedIn via Brave Browser CDP."
    )
    parser.add_argument(
        "--source",
        choices=["all", "naukri", "indeed", "linkedin"],
        default="all",
        help="Which job board(s) to fetch saved jobs from (default: all).",
    )
    parser.add_argument(
        "--output",
        default="saved_jobs.csv",
        help="Output CSV file path (default: saved_jobs.csv).",
    )
    parser.add_argument(
        "--pipeline",
        default=str(DEFAULT_PIPELINE_PATH),
        help="Path to career-ops pipeline.md (default: career-ops/data/pipeline.md).",
    )
    parser.add_argument(
        "--cdp-url",
        default="",
        help="CDP URL for Brave Browser (default: value in config.json or http://localhost:9222).",
    )
    parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Do not append fetched URLs to career-ops/data/pipeline.md.",
    )
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
