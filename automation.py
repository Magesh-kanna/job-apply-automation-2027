import asyncio
import json
import logging
import random
import sys
from typing import Dict, Any, List
from urllib.parse import quote

from playwright.async_api import async_playwright, Page, BrowserContext
from csv_parser import (
    parse_connections_csv,
    filter_connections,
    format_custom_message
)
import database

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("LinkedInAutomation")


async def connect_to_chrome(cdp_url: str):
    """Connects to an existing Chrome instance via Chrome DevTools Protocol."""
    playwright = await async_playwright().start()
    try:
        browser = await playwright.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = context.pages[0] if context.pages else await context.new_page()
        return playwright, browser, context, page
    except Exception as e:
        await playwright.stop()
        raise ConnectionError(
            f"Could not connect to Chrome at {cdp_url}. "
            f"Please ensure Chrome is running with remote debugging enabled.\nError: {e}"
        )


async def check_first_message_condition(page: Page) -> bool:
    """
    Inspects the opened LinkedIn messaging drawer/thread.
    Returns True if this is a true first message (no prior message history).
    Returns False if previous messages exist.
    """
    # Selectors for chat event items in LinkedIn messaging overlay
    history_selectors = [
        ".msg-s-event-listitem",
        ".msg-s-message-list__event",
        "li.msg-s-message-list__event"
    ]
    
    for selector in history_selectors:
        items = await page.query_selector_all(selector)
        if len(items) > 0:
            return False
            
    return True


async def close_chat_overlay(page: Page):
    """Closes any open messaging popups on LinkedIn."""
    close_selectors = [
        "button[data-control-name='overlay.close_conversation_window']",
        "button[aria-label*='Close your conversation']",
        "button[aria-label*='Close conversation']",
        "button.msg-overlay-bubble-header__control--close"
    ]
    for sel in close_selectors:
        btn = await page.query_selector(sel)
        if btn and await btn.is_visible():
            try:
                await btn.click()
                await asyncio.sleep(0.5)
            except Exception:
                pass


async def open_connection_profile(page: Page, connection: Dict[str, str]) -> bool:
    """Navigates to the connection's profile by URL or by 1st-degree people search."""
    url = connection.get("url", "").strip()
    if url and "linkedin.com/in/" in url:
        logger.info(f"Navigating to profile URL: {url}")
        await page.goto(url, wait_until="domcontentloaded")
        await asyncio.sleep(random.uniform(2.5, 4.0))
        return True

    # Fallback if URL is missing in CSV: Search by full name filtered to 1st degree connections
    full_name = connection.get("full_name", "")
    logger.info(f"URL missing for {full_name}. Searching 1st-degree connections...")
    search_url = f"https://www.linkedin.com/search/results/people/?keywords={quote(full_name)}&network=%5B%22F%22%5D"
    await page.goto(search_url, wait_until="domcontentloaded")
    await asyncio.sleep(random.uniform(3.0, 5.0))

    # Click first search result matching the name
    result_link = await page.query_selector("span.entity-result__title-text a.app-aware-link")
    if result_link:
        await result_link.click()
        await asyncio.sleep(random.uniform(2.5, 4.0))
        return True

    logger.warning(f"Could not find profile for {full_name}")
    return False


async def open_message_box(page: Page) -> bool:
    """Finds and clicks the Message button on the target's profile."""
    # Look for the primary or secondary message button
    message_button_selectors = [
        "div.ph5 button:has-text('Message')",
        "div.pvs-profile-actions button:has-text('Message')",
        "button[aria-label*='Message']",
        "a[aria-label*='Message']"
    ]
    
    for sel in message_button_selectors:
        btn = await page.query_selector(sel)
        if btn and await btn.is_visible():
            await btn.click()
            await asyncio.sleep(random.uniform(2.0, 3.5))
            return True

    return False


async def process_connection(
    page: Page,
    connection: Dict[str, str],
    custom_message_template: str,
    dry_run: bool = True
) -> str:
    """
    Executes the outreach sequence for a single connection:
    1. Navigate to profile.
    2. Open message box.
    3. Check for existing messages.
    4. Format message (resolving Spintax and variables).
    5. Type and send (or simulate if dry_run).
    Returns status: 'SENT', 'SIMULATED_DRY_RUN', 'SKIPPED_EXISTING_MESSAGES', 'FAILED'
    """
    full_name = connection.get("full_name")
    logger.info(f"--- Processing: {full_name} ({connection.get('position')} @ {connection.get('company')}) ---")

    # Step 1: Open Profile
    opened = await open_connection_profile(page, connection)
    if not opened:
        return "FAILED"

    # Step 2: Open Message Box
    opened_box = await open_message_box(page)
    if not opened_box:
        logger.warning(f"Message button not found or disabled for {full_name}")
        return "FAILED"

    # Step 3: Check First Message condition
    is_first_message = await check_first_message_condition(page)
    if not is_first_message:
        logger.info(f"Skipping {full_name}: Chat history already exists (not a first message).")
        await close_chat_overlay(page)
        return "SKIPPED_EXISTING_MESSAGES"

    # Step 4: Prepare Personalized Message
    message_body = format_custom_message(custom_message_template, connection)

    # Step 5: Locate input field
    input_selectors = [
        "div[role='textbox'][aria-label*='Write a message']",
        "div.msg-form__contenteditable[contenteditable='true']",
        "div[contenteditable='true'][role='textbox']"
    ]
    
    msg_box = None
    for sel in input_selectors:
        el = await page.query_selector(sel)
        if el and await el.is_visible():
            msg_box = el
            break

    if not msg_box:
        logger.error(f"Could not locate message input box for {full_name}")
        await close_chat_overlay(page)
        return "FAILED"

    await msg_box.click()
    await asyncio.sleep(0.8)

    if dry_run:
        logger.info(f"[DRY-RUN] Verified clean first message! Would type & send:\n\"\"\"\n{message_body}\n\"\"\"")
        await asyncio.sleep(1.5)
        await close_chat_overlay(page)
        return "SIMULATED_DRY_RUN"

    # Live Mode: Type with human keystroke latency
    logger.info(f"Typing message to {full_name} with simulated keystrokes...")
    await page.keyboard.type(message_body, delay=random.randint(35, 75))
    await asyncio.sleep(random.uniform(1.2, 2.5))

    # Click Send
    send_button_selectors = [
        "button.msg-form__send-button",
        "button[type='submit']:has-text('Send')",
        "button[aria-label*='Send message']"
    ]
    send_btn = None
    for sel in send_button_selectors:
        btn = await page.query_selector(sel)
        if btn and await btn.is_visible():
            send_btn = btn
            break

    if not send_btn:
        logger.error("Send button not found after typing!")
        return "FAILED"

    await send_btn.click()
    logger.info(f"Successfully sent message to {full_name}!")
    await asyncio.sleep(2.0)
    await close_chat_overlay(page)
    return "SENT"

