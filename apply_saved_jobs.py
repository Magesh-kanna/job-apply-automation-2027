#!/usr/bin/env python3
"""
Batch-apply to Chennai and Bengaluru saved jobs from `saved_jobs.csv`
using the user's open Brave Browser CDP session (`http://localhost:9222`),
selecting `resume/chennai/Resume.pdf` or `resume/bengaluru/Resume.pdf` respectively.
"""

import argparse
import asyncio
import csv
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from playwright.async_api import Page

from automation import connect_to_chrome

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("BatchApplier")

SAVED_JOBS_CSV = Path("saved_jobs.csv")
RESULTS_CSV = Path("apply_results.csv")
CHENNAI_RESUME = Path("resume/chennai/Resume.pdf").resolve()
BENGALURU_RESUME = Path("resume/bengaluru/Resume.pdf").resolve()

RESULT_FIELDS = [
    "source",
    "company",
    "title",
    "location",
    "target_city",
    "resume_used",
    "status",
    "details",
    "job_url",
    "timestamp",
]

CANDIDATE = {
    "name": "Magesh K",
    "email": "codermagesh@gmail.com",
    "phone": "8667456069",
    "years_exp": "3.6",
}


def detect_target_city(row: Dict[str, str]) -> Optional[Tuple[str, Path]]:
    """Return ('chennai'|'bengaluru', resume_path) if row matches Chennai or Bengaluru."""
    haystack = " ".join(
        [row.get("location", ""), row.get("title", ""), row.get("company", "")]
    ).lower()
    if "chennai" in haystack:
        return "chennai", CHENNAI_RESUME
    if "bengaluru" in haystack or "bangalore" in haystack:
        return "bengaluru", BENGALURU_RESUME
    return None


def load_existing_done_urls(results_path: Path) -> set:
    if not results_path.exists():
        return set()
    done = set()
    with results_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("status") in ("APPLIED", "ALREADY_APPLIED"):
                done.add(row.get("job_url", "").strip())
    return done


def append_result(results_path: Path, record: Dict[str, str]) -> None:
    write_header = not results_path.exists()
    with results_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RESULT_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(record)


async def has_captcha_or_block(page: Page) -> bool:
    text = (await page.inner_text("body")).lower()
    return any(
        k in text
        for k in (
            "verify you are human",
            "checking your browser",
            "cloudflare",
            "recaptcha",
            "captcha",
        )
    )


async def apply_naukri(page: Page, job: Dict[str, str], resume_path: Path) -> Tuple[str, str]:
    await page.goto(job["job_url"], wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(3.0)

    if await has_captcha_or_block(page):
        return "BLOCKED_CAPTCHA", "Captcha/verification gate detected"

    body = (await page.inner_text("body")).lower()
    if "expired" in body or "no longer accepting" in body or "job you are looking for is not available" in body:
        return "EXPIRED_OR_CLOSED", "Job expired or unavailable"

    # Check if already applied
    already = await page.query_selector(
        "span.already-applied, button:has-text('Applied'), span:has-text('Applied')"
    )
    apply_btn = await page.query_selector(
        "button#apply-button, button:has-text('Apply on company site'), button:has-text('Apply')"
    )
    if already and not apply_btn:
        return "ALREADY_APPLIED", "Already applied on Naukri"

    if not apply_btn:
        if "applied" in body[:1500]:
            return "ALREADY_APPLIED", "Already applied on Naukri"
        return "SKIPPED_NO_BUTTON", "No Apply button found on Naukri page"

    btn_text = (await apply_btn.inner_text()).strip()
    if "company site" in btn_text.lower():
        return "EXTERNAL_SITE", f"External apply button: {btn_text}"

    await apply_btn.click()
    await asyncio.sleep(3.0)

    if await has_captcha_or_block(page):
        return "BLOCKED_CAPTCHA", "Captcha triggered after clicking Apply"

    body_after = (await page.inner_text("body")).lower()
    if "successfully applied" in body_after or "you have applied" in body_after:
        return "APPLIED", "Applied on Naukri"

    already_after = await page.query_selector("span.already-applied, button:has-text('Applied')")
    if already_after:
        return "APPLIED", "Applied on Naukri"

    # Check if Naukri chatbot/questionnaire opened
    chatbot = await page.query_selector("div.chatbot_Drawer, div[class*='chatbot'], div[class*='apply-modal']")
    if chatbot and await chatbot.is_visible():
        return "NEEDS_MANUAL_INPUT", "Naukri questionnaire/chatbot opened"

    return "APPLIED", "Clicked Apply on Naukri (verify in Applied Jobs)"


async def apply_indeed(page: Page, job: Dict[str, str], resume_path: Path) -> Tuple[str, str]:
    await page.goto(job["job_url"], wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(3.0)

    if await has_captcha_or_block(page):
        return "BLOCKED_CAPTCHA", "Cloudflare/Captcha on Indeed"

    body = (await page.inner_text("body")).lower()
    if "applied" in body[:1200] and ("you applied" in body or "applied on" in body):
        return "ALREADY_APPLIED", "Already applied on Indeed"
    if "expired" in body or "no longer available" in body:
        return "EXPIRED_OR_CLOSED", "Job expired on Indeed"

    apply_el = await page.query_selector(
        "a:has-text('Apply with Indeed'), button:has-text('Apply now'), a:has-text('Apply now')"
    )
    if not apply_el:
        ext_el = await page.query_selector(
            "a:has-text('Apply on company site'), button:has-text('Apply on company site')"
        )
        if ext_el:
            href = await ext_el.get_attribute("href") or ""
            return "EXTERNAL_SITE", f"External Indeed link: {href[:120]}"
        return "SKIPPED_NO_BUTTON", "No Apply button found on Indeed"

    href = await apply_el.get_attribute("href")
    if href and "smartapply.indeed.com" in href:
        await page.goto(href, wait_until="domcontentloaded", timeout=30000)
    else:
        await apply_el.click()
    await asyncio.sleep(3.0)

    for step in range(8):
        if await has_captcha_or_block(page):
            return "BLOCKED_CAPTCHA", "Captcha during Indeed SmartApply"

        cur_body = (await page.inner_text("body")).lower()
        if "application has been submitted" in cur_body or "your application was submitted" in cur_body:
            return "APPLIED", "Submitted via Indeed SmartApply"

        # Upload resume if file input is present
        file_input = await page.query_selector("input[type='file']")
        if file_input:
            try:
                await file_input.set_input_files(str(resume_path))
                await asyncio.sleep(2.0)
            except Exception:
                pass

        submit_btn = await page.query_selector(
            "button:has-text('Submit your application'), button:has-text('Submit application')"
        )
        if submit_btn and await submit_btn.is_visible() and await submit_btn.is_enabled():
            await submit_btn.click()
            await asyncio.sleep(3.5)
            continue

        cont_btn = await page.query_selector(
            "button:has-text('Continue'), button:has-text('Review your application'), button:has-text('Next')"
        )
        if cont_btn and await cont_btn.is_visible() and await cont_btn.is_enabled():
            prev_url = page.url
            await cont_btn.click()
            await asyncio.sleep(2.5)
            # If URL and body didn't progress and there's a validation error, bail
            err = await page.query_selector("[role='alert'], .ia-BasePage-error, [class*='error']")
            if err and await err.is_visible() and page.url == prev_url:
                return "NEEDS_MANUAL_INPUT", "Required question on Indeed SmartApply"
        else:
            break

    final_body = (await page.inner_text("body")).lower()
    if "submitted" in final_body or "thank you for applying" in final_body:
        return "APPLIED", "Submitted via Indeed SmartApply"
    return "NEEDS_MANUAL_INPUT", f"Stopped mid-flow on Indeed ({page.url[:80]})"


async def apply_linkedin(page: Page, job: Dict[str, str], resume_path: Path) -> Tuple[str, str]:
    await page.goto(job["job_url"], wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(3.5)

    if await has_captcha_or_block(page):
        return "BLOCKED_CAPTCHA", "Security verification on LinkedIn"

    body = (await page.inner_text("body")).lower()
    if "no longer accepting applications" in body:
        return "EXPIRED_OR_CLOSED", "Job no longer accepting applications"

    # Check if already applied
    applied_badge = await page.query_selector(
        "span:has-text('Applied'), div.jobs-s-apply__application-link, a:has-text('See application')"
    )
    if applied_badge and await applied_badge.is_visible():
        badge_txt = (await applied_badge.inner_text()).strip().lower()
        if badge_txt.startswith("applied") or "see application" in badge_txt:
            return "ALREADY_APPLIED", "Already applied on LinkedIn"

    easy_btn = await page.query_selector(
        "button:has-text('Easy Apply'), button.jobs-apply-button:has-text('Easy Apply')"
    )
    if not easy_btn or not await easy_btn.is_visible():
        ext_link = await page.query_selector("a:has-text('Apply'), button:has-text('Apply')")
        if ext_link:
            href = await ext_link.get_attribute("href") or ""
            return "EXTERNAL_SITE", f"External LinkedIn Apply: {href[:120]}"
        return "SKIPPED_NO_BUTTON", "No Apply button found on LinkedIn"

    await easy_btn.click()
    await asyncio.sleep(2.0)

    for step in range(8):
        if await has_captcha_or_block(page):
            return "BLOCKED_CAPTCHA", "Captcha during LinkedIn Easy Apply"

        modal = await page.query_selector("div.jobs-easy-apply-modal, div[role='dialog']")
        if not modal:
            break

        # Upload resume if file input is present
        file_input = await modal.query_selector("input[type='file']")
        if file_input:
            try:
                await file_input.set_input_files(str(resume_path))
                await asyncio.sleep(2.0)
            except Exception:
                pass

        # Fill phone if an empty phone input is visible
        phone_input = await modal.query_selector("input[id*='phoneNumber'], input[name*='phone']")
        if phone_input and await phone_input.is_visible():
            val = (await phone_input.input_value()).strip()
            if not val:
                await phone_input.fill(CANDIDATE["phone"])

        submit_btn = await modal.query_selector(
            "button[aria-label*='Submit application'], button:has-text('Submit application')"
        )
        if submit_btn and await submit_btn.is_visible() and await submit_btn.is_enabled():
            await submit_btn.click()
            await asyncio.sleep(3.0)
            return "APPLIED", "Submitted via LinkedIn Easy Apply"

        next_btn = await modal.query_selector(
            "button[aria-label*='Continue to next step'], button[aria-label*='Review your application'], "
            "button:has-text('Next'), button:has-text('Review')"
        )
        if next_btn and await next_btn.is_visible() and await next_btn.is_enabled():
            await next_btn.click()
            await asyncio.sleep(1.5)
            # Check for validation errors blocking progression
            err = await modal.query_selector("div.artdeco-inline-feedback--error, [role='alert']")
            if err and await err.is_visible():
                # Discard modal cleanly before moving to next job
                dismiss = await modal.query_selector("button[aria-label='Dismiss'], button.artdeco-modal__dismiss")
                if dismiss:
                    await dismiss.click()
                    await asyncio.sleep(1.0)
                    discard = await page.query_selector("button:has-text('Discard')")
                    if discard:
                        await discard.click()
                        await asyncio.sleep(1.0)
                return "NEEDS_MANUAL_INPUT", "Required custom question on LinkedIn Easy Apply"
        else:
            break

    # Cleanly close modal if still open
    dismiss = await page.query_selector("button[aria-label='Dismiss'], button.artdeco-modal__dismiss")
    if dismiss and await dismiss.is_visible():
        await dismiss.click()
        await asyncio.sleep(1.0)
        discard = await page.query_selector("button:has-text('Discard')")
        if discard:
            await discard.click()
            await asyncio.sleep(1.0)
    return "NEEDS_MANUAL_INPUT", "Could not complete LinkedIn Easy Apply modal"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp-url", default="http://localhost:9222")
    parser.add_argument(
        "--source",
        choices=["all", "naukri", "indeed", "linkedin"],
        default="all",
    )
    args = parser.parse_args()

    if not SAVED_JOBS_CSV.exists():
        raise FileNotFoundError(f"{SAVED_JOBS_CSV} not found")

    with SAVED_JOBS_CSV.open("r", encoding="utf-8", newline="") as f:
        all_rows = list(csv.DictReader(f))

    targets = []
    for row in all_rows:
        if args.source != "all" and row.get("source", "").strip().lower() != args.source:
            continue
        match = detect_target_city(row)
        if match:
            city, resume_path = match
            targets.append((row, city, resume_path))

    done_urls = load_existing_done_urls(RESULTS_CSV)
    pending = [(r, c, p) for (r, c, p) in targets if r["job_url"].strip() not in done_urls]

    logger.info(
        f"Found {len(targets)} Chennai/Bengaluru jobs ({len(done_urls)} already done, {len(pending)} pending)."
    )

    pw, browser, _ctx, page = await connect_to_chrome(args.cdp_url)
    counts: Dict[str, int] = {}
    try:
        for idx, (job, city, resume_path) in enumerate(pending, 1):
            src = job["source"].strip().lower()
            logger.info(f"[{idx}/{len(pending)}] ({src} | {city}) {job['company']} — {job['title']}")
            try:
                if src == "naukri":
                    status, details = await apply_naukri(page, job, resume_path)
                elif src == "indeed":
                    status, details = await apply_indeed(page, job, resume_path)
                elif src == "linkedin":
                    status, details = await apply_linkedin(page, job, resume_path)
                else:
                    status, details = "SKIPPED_UNKNOWN_SOURCE", f"Unknown source {src}"
            except Exception as exc:
                status, details = "ERROR", str(exc)[:150]

            counts[status] = counts.get(status, 0) + 1
            logger.info(f"  -> {status}: {details}")

            append_result(
                RESULTS_CSV,
                {
                    "source": src,
                    "company": job["company"],
                    "title": job["title"],
                    "location": job["location"],
                    "target_city": city,
                    "resume_used": str(resume_path.relative_to(Path.cwd())),
                    "status": status,
                    "details": details,
                    "job_url": job["job_url"],
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )

            if status == "BLOCKED_CAPTCHA":
                logger.warning("CAPTCHA/anti-bot gate encountered — stopping to avoid violating site protections.")
                break

            await asyncio.sleep(2.0)
    finally:
        await browser.close()
        await pw.stop()

    logger.info(f"Batch complete. Summary: {counts}")


if __name__ == "__main__":
    asyncio.run(main())
