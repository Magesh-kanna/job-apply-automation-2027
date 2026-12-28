import argparse
import asyncio
import json
import logging
import os
import random
import sys
from typing import Dict, Any

from csv_parser import (
    parse_connections_csv,
    filter_connections,
    format_custom_message
)
import database
from automation import connect_to_chrome, process_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("Main")

CONFIG_FILE = "config.json"


def load_config(config_path: str = CONFIG_FILE) -> Dict[str, Any]:
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def print_banner():
    banner = """
===========================================================
  LinkedIn Safe 1st-Degree DM Automation Engine
===========================================================
    """
    print(banner)


def preview_matching_candidates(config: Dict[str, Any]):
    csv_file = config.get("csv_file_path", "Connections.csv")
    if not os.path.exists(csv_file):
        print(f"Error: CSV file '{csv_file}' not found.")
        return

    connections = parse_connections_csv(csv_file)
    designations = config.get("designation_of_members", [])
    companies = config.get("company_of_members", [])
    max_count = config.get("count_of_members", 5)
    template = config.get("custom_message", "")

    contacted = database.get_contacted_identifiers()
    filtered = filter_connections(connections, designations, companies, max_count, contacted)

    print(f"\n--- Preview Filter Results ({len(filtered)} matching candidates) ---")
    print(f"Filters Active:")
    print(f"  * Roles / Designations: {designations if designations else 'Any'}")
    print(f"  * Companies:            {companies if companies else 'Any'}")
    print(f"  * Limit:                {max_count}")
    print(f"  * Excluded (already in DB): {len(contacted)} profiles\n")

    if not filtered:
        print("No candidates matched your filter criteria or all have already been messaged.")
        return

    for idx, conn in enumerate(filtered, 1):
        sample_msg = format_custom_message(template, conn)
        print(f"[{idx}] {conn['full_name']}")
        print(f"    Role:    {conn.get('position', 'N/A')}")
        print(f"    Company: {conn.get('company', 'N/A')}")
        print(f"    URL:     {conn.get('url', 'N/A')}")
        print(f"    Sample Message:")
        for line in sample_msg.splitlines():
            print(f"      | {line}")
        print("-" * 55)


async def run_automation(dry_run_override: bool = None):
    config = load_config()
    dry_run = dry_run_override if dry_run_override is not None else config.get("dry_run", True)
    
    csv_file = config.get("csv_file_path", "Connections.csv")
    if not os.path.exists(csv_file):
        logger.error(f"Connections CSV file '{csv_file}' not found! Please place it in the folder.")
        sys.exit(1)

    # Check today's quota
    sent_today = database.get_today_sent_count()
    daily_quota = config.get("count_of_members", 5)
    remaining_quota = max(0, daily_quota - sent_today)

    logger.info(f"Today's Progress: {sent_today}/{daily_quota} messages sent. Remaining capacity: {remaining_quota}")
    if remaining_quota <= 0 and not dry_run:
        logger.warning("Daily quota reached! Halting to protect your LinkedIn account.")
        return

    # Parse and filter
    connections = parse_connections_csv(csv_file)
    designations = config.get("designation_of_members", [])
    companies = config.get("company_of_members", [])
    contacted = database.get_contacted_identifiers()

    target_count = remaining_quota if not dry_run else daily_quota
    targets = filter_connections(connections, designations, companies, target_count, contacted)

    if not targets:
        logger.info("No eligible candidates found matching filters or all have already been processed.")
        return

    logger.info(f"Selected {len(targets)} candidate(s) for this run. Mode: {'[DRY RUN - Safe Simulation]' if dry_run else '[LIVE - Sending Messages]'}")

    # Connect to Chrome
    cdp_url = config.get("cdp_url", "http://localhost:9222")
    logger.info(f"Connecting to Chrome via CDP at {cdp_url}...")
    playwright, browser, context, page = await connect_to_chrome(cdp_url)

    delays = config.get("delay_between_messages_seconds", {"min": 45, "max": 90})
    template = config.get("custom_message", "")

    processed_count = 0
    try:
        for idx, conn in enumerate(targets, 1):
            status = await process_connection(page, conn, template, dry_run=dry_run)
            
            # Record in local database
            database.record_outreach(
                connection=conn,
                message=format_custom_message(template, conn),
                status=status
            )

            if status in ("SENT", "SIMULATED_DRY_RUN"):
                processed_count += 1

            # If there are more targets, wait a safe human delay
            if idx < len(targets) and status in ("SENT", "SIMULATED_DRY_RUN"):
                sleep_secs = random.uniform(delays.get("min", 45), delays.get("max", 90))
                logger.info(f"Sleeping {sleep_secs:.1f}s before next contact to simulate human pacing...")
                await asyncio.sleep(sleep_secs)

        logger.info(f"Batch complete. Processed {processed_count} contact(s).")
    finally:
        await browser.close()
        await playwright.stop()


def main():
    print_banner()
    parser = argparse.ArgumentParser(description="LinkedIn Safe 1st-Degree DM Automation")
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Preview matching contacts and formatted messages from Connections.csv without launching browser"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run through browser and verify chat windows without clicking Send"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Actually send messages (respects count_of_members limit)"
    )

    args = parser.parse_args()

    if args.preview:
        config = load_config()
        preview_matching_candidates(config)
        return

    if args.live:
        confirm = input("⚠️  WARNING: You are about to run in LIVE mode. Messages will be sent. Continue? (y/N): ")
        if confirm.lower() != 'y':
            print("Aborted.")
            return
        asyncio.run(run_automation(dry_run_override=False))
    else:
        # Default to dry-run
        asyncio.run(run_automation(dry_run_override=True))


if __name__ == "__main__":
    main()

