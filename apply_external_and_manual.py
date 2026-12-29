#!/usr/bin/env python3
"""
Revisit EXTERNAL_SITE and NEEDS_MANUAL_INPUT jobs from `apply_results.csv`,
navigate through multi-screen application flows (uploading Chennai or Bengaluru
Resume.pdf respectively), auto-fill candidate details, submit where possible,
and log any jobs blocked by Login / OTP / CAPTCHA for the user.
"""

import asyncio
import csv
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from playwright.async_api import BrowserContext, Page

from automation import connect_to_chrome

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ExternalApplier")

RESULTS_CSV = Path("apply_results.csv")
CHENNAI_RESUME = Path("resume/chennai/Resume.pdf").resolve()
BENGALURU_RESUME = Path("resume/bengaluru/Resume.pdf").resolve()

CANDIDATE = {
    "first_name": "Magesh",
    "last_name": "K",
    "full_name": "Magesh K",
    "email": "codermagesh@gmail.com",
    "phone": "8667456069",
    "github": "https://github.com/Magesh-kanna",
    "current_company": "Network People Services Technologies",
    "current_title": "Software Developer (Flutter)",
    "experience_years": "3.6",
    "notice_days": "20",
    "current_ctc_lpa": "8.3",
    "expected_ctc_lpa": "12.5",
    "education": "Master of Computer Applications (MCA)",
}


def unwrap_linkedin_safety_url(url: str) -> str:
    if "linkedin.com/safety/go/" in url:
        qs = parse_qs(urlparse(url).query)
        if "url" in qs and qs["url"]:
            return unquote(qs["url"][0])
    return url


async def detect_gate(page: Page) -> Optional[str]:
    """Return gate reason if page has CAPTCHA, OTP, or Login wall."""
    text = (await page.inner_text("body")).lower()
    url = page.url.lower()
    if any(
        k in text
        for k in (
            "verify you are human",
            "checking your browser",
            "cloudflare",
            "i'm not a robot",
            "recaptcha",
            "hcaptcha",
        )
    ):
        return "CAPTCHA_REQUIRED"
    if any(k in text for k in ("enter otp", "one-time password", "verification code sent")):
        return "OTP_REQUIRED"
    # Detect login / sign-in walls (e.g. Workday, Eightfold, Darwinbox, Cutshort)
    has_pw = await page.query_selector("input[type='password']:visible")
    if has_pw:
        return "LOGIN_OR_SIGNUP_REQUIRED"
    if any(tok in url for tok in ("/login", "/signin", "auth/login")) and not await page.query_selector(
        "input[type='file'], button:has-text('Submit')"
    ):
        return "LOGIN_OR_SIGNUP_REQUIRED"
    return None


def is_success_text(text: str) -> bool:
    low = text.lower()
    return any(
        k in low
        for k in (
            "application has been submitted",
            "your application was submitted",
            "application submitted",
            "successfully applied",
            "applied successfully",
            "thank you for applying",
            "thanks for applying",
            "we have received your application",
            "your application has been received",
            "your application was sent",
            "application sent",
        )
    )


def is_expired_text(text: str) -> bool:
    low = text.lower()
    return any(
        k in low
        for k in (
            "no longer accepting applications",
            "job is no longer available",
            "job has expired",
            "position has been filled",
            "job not found",
            "page not found",
            "this job is closed",
            "job you are looking for is expired",
        )
    )


async def fill_visible_form_fields(page: Page, city: str, resume_path: Path) -> None:
    """Upload resume and auto-fill standard candidate fields on the current screen."""
    # 1. Upload resume to any file input (even if styled/hidden)
    file_inputs = await page.query_selector_all("input[type='file']")
    for fi in file_inputs:
        try:
            accept = (await fi.get_attribute("accept") or "").lower()
            if not accept or any(ext in accept for ext in ("pdf", "doc", "application", "*")):
                await fi.set_input_files(str(resume_path))
                await asyncio.sleep(1.5)
        except Exception:
            pass

    # 2. Fill text/email/tel/number inputs and textareas via JS label matching
    city_proper = "Chennai" if city == "chennai" else "Bengaluru"
    await page.evaluate(
        """({ cand, city }) => {
            const setVal = (el, val) => {
                if (!el || el.disabled || el.readOnly) return;
                if (el.value && el.value.trim() !== '') return;
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype
                    : window.HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                if (setter) setter.call(el, val);
                else el.value = val;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                el.dispatchEvent(new Event('blur', { bubbles: true }));
            };

            const getHint = (el) => {
                const id = el.id;
                let labelText = '';
                if (id) {
                    const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                    if (lbl) labelText = lbl.innerText || '';
                }
                if (!labelText) {
                    const parentLbl = el.closest('label');
                    if (parentLbl) labelText = parentLbl.innerText || '';
                }
                if (!labelText) {
                    const container = el.closest('div, li, fieldset, td');
                    if (container) labelText = (container.innerText || '').slice(0, 140);
                }
                return [
                    labelText,
                    el.placeholder || '',
                    el.name || '',
                    el.id || '',
                    el.getAttribute('aria-label') || ''
                ].join(' ').toLowerCase();
            };

            const inputs = Array.from(document.querySelectorAll('input, textarea'));
            for (const el of inputs) {
                const type = (el.type || 'text').toLowerCase();
                if (['hidden', 'file', 'submit', 'button', 'reset', 'image'].includes(type)) continue;
                if (el.offsetParent === null) continue;

                if (type === 'checkbox') {
                    const h = getHint(el);
                    if (/agree|consent|privacy|terms|confirm|acknowledge|accept/i.test(h) && !el.checked) {
                        el.click();
                    }
                    continue;
                }

                const h = getHint(el);
                if (h.includes('first name') || h.includes('firstname') || h.includes('given name')) {
                    setVal(el, cand.first_name);
                } else if (h.includes('last name') || h.includes('lastname') || h.includes('surname') || h.includes('family name')) {
                    setVal(el, cand.last_name);
                } else if (h.includes('full name') || /\bname\b/.test(h)) {
                    setVal(el, cand.full_name);
                } else if (type === 'email' || h.includes('email')) {
                    setVal(el, cand.email);
                } else if (type === 'tel' || h.includes('phone') || h.includes('mobile') || h.includes('contact number')) {
                    setVal(el, cand.phone);
                } else if (h.includes('github') || h.includes('portfolio') || h.includes('website')) {
                    setVal(el, cand.github);
                } else if (h.includes('notice')) {
                    setVal(el, cand.notice_days);
                } else if (h.includes('current ctc') || h.includes('current salary') || h.includes('present salary')) {
                    setVal(el, cand.current_ctc_lpa);
                } else if (h.includes('expected ctc') || h.includes('expected salary')) {
                    setVal(el, cand.expected_ctc_lpa);
                } else if (h.includes('experience') || h.includes('years')) {
                    setVal(el, type === 'number' ? '4' : cand.experience_years);
                } else if (h.includes('current company') || h.includes('employer')) {
                    setVal(el, cand.current_company);
                } else if (h.includes('current role') || h.includes('designation') || h.includes('job title')) {
                    setVal(el, cand.current_title);
                } else if (h.includes('city') || h.includes('location')) {
                    setVal(el, city);
                } else if (h.includes('degree') || h.includes('qualification') || h.includes('education')) {
                    setVal(el, cand.education);
                }
            }
        }""",
        {"cand": CANDIDATE, "city": city_proper},
    )


async def run_screen_by_screen(page: Page, city: str, resume_path: Path) -> Tuple[str, str]:
    """Navigate through multi-screen application steps on the current page."""
    for step in range(8):
        await asyncio.sleep(1.5)
        body = await page.inner_text("body")
        if is_success_text(body):
            return "APPLIED", f"Submitted on external site ({page.url[:80]})"
        if is_expired_text(body):
            return "EXPIRED_OR_CLOSED", f"Job expired/closed ({page.url[:80]})"

        gate = await detect_gate(page)
        if gate:
            return gate, f"{gate} at {page.url[:120]}"

        await fill_visible_form_fields(page, city, resume_path)
        await asyncio.sleep(1.0)

        # Prefer final Submit buttons first, then Next/Continue/Apply
        submit_selectors = [
            "button[type='submit']:visible",
            "input[type='submit']:visible",
            "button:has-text('Submit application'):visible",
            "button:has-text('Submit your application'):visible",
            "button:has-text('Submit'):visible",
            "button:has-text('Send application'):visible",
            "button:has-text('Apply now'):visible",
        ]
        clicked = False
        for sel in submit_selectors:
            btn = await page.query_selector(sel)
            if btn and await btn.is_enabled():
                await btn.click()
                clicked = True
                await asyncio.sleep(3.0)
                break

        if not clicked:
            next_selectors = [
                "button:has-text('Continue'):visible",
                "button:has-text('Next'):visible",
                "button:has-text('Save and Continue'):visible",
                "button:has-text('Review'):visible",
                "a:has-text('Apply'):visible",
                "button:has-text('Apply'):visible",
            ]
            for sel in next_selectors:
                btn = await page.query_selector(sel)
                if btn and await btn.is_enabled():
                    await btn.click()
                    clicked = True
                    await asyncio.sleep(2.5)
                    break

        if not clicked:
            break

        body_after = await page.inner_text("body")
        if is_success_text(body_after):
            return "APPLIED", f"Submitted on external site ({page.url[:80]})"

    gate = await detect_gate(page)
    if gate:
        return gate, f"{gate} at {page.url[:120]}"
    return "NEEDS_USER_ACTION", f"Could not auto-complete all screens at {page.url[:120]}"


async def process_external_job(
    context: BrowserContext, page: Page, job: Dict[str, str]
) -> Tuple[str, str]:
    src = job["source"].strip().lower()
    city = job["target_city"].strip().lower()
    resume_path = CHENNAI_RESUME if city == "chennai" else BENGALURU_RESUME

    if src == "linkedin":
        # Check if we saved the external URL in details, or fetch it from the LinkedIn page
        ext_url = ""
        m = re.search(r"https?://\S+", job.get("details", ""))
        if m:
            ext_url = unwrap_linkedin_safety_url(m.group(0))
        if not ext_url or "linkedin.com" in ext_url:
            await page.goto(job["job_url"], wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3.0)
            ext_el = await page.query_selector("a:has-text('Apply')")
            if ext_el:
                href = await ext_el.get_attribute("href") or ""
                ext_url = unwrap_linkedin_safety_url(href)

        if not ext_url:
            return "NEEDS_USER_ACTION", f"No external Apply URL found on {job['job_url']}"

        target_page = await context.new_page()
        try:
            await target_page.goto(ext_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3.0)
            return await run_screen_by_screen(target_page, city, resume_path)
        finally:
            await target_page.close()

    if src == "naukri":
        await page.goto(job["job_url"], wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3.0)
        body = await page.inner_text("body")
        if is_expired_text(body):
            return "EXPIRED_OR_CLOSED", "Job expired on Naukri"
        ext_btn = await page.query_selector("button:has-text('Apply on company site')")
        if not ext_btn:
            if "applied" in body.lower()[:1500]:
                return "ALREADY_APPLIED", "Already applied on Naukri"
            return "NEEDS_USER_ACTION", f"Apply button missing on Naukri ({job['job_url']})"

        new_page = None
        try:
            async with context.expect_page(timeout=10000) as page_info:
                await ext_btn.click()
            new_page = await page_info.value
            await new_page.wait_for_load_state("domcontentloaded", timeout=25000)
            await asyncio.sleep(3.0)
            return await run_screen_by_screen(new_page, city, resume_path)
        except Exception:
            # Sometimes Naukri navigates in the same tab
            await asyncio.sleep(3.0)
            if "naukri.com" not in page.url:
                return await run_screen_by_screen(page, city, resume_path)
            return "NEEDS_USER_ACTION", f"External redirect did not open ({page.url[:100]})"
        finally:
            if new_page and not new_page.is_closed():
                await new_page.close()

    if src == "indeed":
        ext_url = ""
        m = re.search(r"https?://\S+", job.get("details", ""))
        if m:
            ext_url = m.group(0)
        if not ext_url:
            ext_url = job["job_url"]

        target_page = await context.new_page()
        try:
            await target_page.goto(ext_url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(3.5)
            return await run_screen_by_screen(target_page, city, resume_path)
        finally:
            await target_page.close()

    return "NEEDS_USER_ACTION", f"Unsupported source {src}"


async def main() -> None:
    if not RESULTS_CSV.exists():
        raise FileNotFoundError(f"{RESULTS_CSV} not found")

    with RESULTS_CSV.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    to_revisit = [
        (i, r)
        for i, r in enumerate(rows)
        if r.get("status") in ("EXTERNAL_SITE",)
    ]
    logger.info(f"Revisiting {len(to_revisit)} EXTERNAL_SITE jobs...")

    pw, browser, context, page = await connect_to_chrome("http://localhost:9222")
    counts: Dict[str, int] = {}
    try:
        for num, (idx, job) in enumerate(to_revisit, 1):
            logger.info(
                f"[{num}/{len(to_revisit)}] ({job['source']} | {job['target_city']}) {job['company']} — {job['title']}"
            )
            try:
                status, details = await process_external_job(context, page, job)
            except Exception as exc:
                status, details = "NEEDS_USER_ACTION", f"Error: {str(exc)[:120]}"

            counts[status] = counts.get(status, 0) + 1
            logger.info(f"  -> {status}: {details}")

            rows[idx]["status"] = status
            rows[idx]["details"] = details
            rows[idx]["timestamp"] = datetime.now(timezone.utc).isoformat()

            with RESULTS_CSV.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            await asyncio.sleep(1.5)
    finally:
        await browser.close()
        await pw.stop()

    logger.info(f"External revisit complete. Summary: {counts}")


if __name__ == "__main__":
    asyncio.run(main())
