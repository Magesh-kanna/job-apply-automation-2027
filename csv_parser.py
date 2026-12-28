import csv
import re
from typing import List, Dict, Any, Optional

def parse_connections_csv(file_path: str) -> List[Dict[str, str]]:
    """
    Parses LinkedIn's exported Connections.csv file.
    Gracefully handles introductory disclaimer lines (e.g. 'Notes:')
    and varying header positions or missing URL columns.
    """
    with open(file_path, mode="r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    header_index = -1
    for i, line in enumerate(lines[:10]):  # check first 10 lines for header
        lower = line.lower()
        if "first name" in lower and "last name" in lower:
            header_index = i
            break

    if header_index == -1:
        raise ValueError(f"Could not find valid LinkedIn CSV header in {file_path}")

    csv_data = lines[header_index:]
    reader = csv.DictReader(csv_data)
    
    connections = []
    for row in reader:
        # Standardize keys by stripping whitespace and lowercasing
        clean_row = {k.strip().lower(): (v.strip() if v else "") for k, v in row.items() if k}
        
        first_name = clean_row.get("first name", "")
        last_name = clean_row.get("last name", "")
        if not first_name and not last_name:
            continue

        company = clean_row.get("company", "")
        position = clean_row.get("position", "")
        url = clean_row.get("url", "")
        connected_on = clean_row.get("connected on", "")

        connections.append({
            "first_name": first_name,
            "last_name": last_name,
            "full_name": f"{first_name} {last_name}".strip(),
            "company": company,
            "position": position,
            "url": url,
            "connected_on": connected_on
        })

    return connections


def matches_filter(
    connection: Dict[str, str],
    target_designations: List[str],
    target_companies: List[str]
) -> bool:
    """
    Checks if a connection matches the given designation and company filters.
    Case-insensitive substring matching. If a filter list is empty, it matches all.
    """
    conn_position = connection.get("position", "").lower()
    conn_company = connection.get("company", "").lower()

    # Designation filter
    if target_designations:
        designation_match = any(
            target.strip().lower() in conn_position 
            for target in target_designations 
            if target.strip()
        )
        if not designation_match:
            return False

    # Company filter
    if target_companies:
        company_match = any(
            target.strip().lower() in conn_company 
            for target in target_companies 
            if target.strip()
        )
        if not company_match:
            return False

    return True


def filter_connections(
    connections: List[Dict[str, str]],
    target_designations: List[str],
    target_companies: List[str],
    max_count: int,
    already_contacted_urls_or_names: Optional[set] = None
) -> List[Dict[str, str]]:
    """
    Filters connections based on role, company, and history, capping at max_count.
    """
    already_contacted = already_contacted_urls_or_names or set()
    filtered = []

    for conn in connections:
        # Check if already processed
        unique_key = conn.get("url") or conn.get("full_name")
        if unique_key in already_contacted:
            continue

        if matches_filter(conn, target_designations, target_companies):
            filtered.append(conn)
            if len(filtered) >= max_count:
                break

    return filtered


def format_custom_message(template: str, connection: Dict[str, str]) -> str:
    """
    Replaces ${firstname}, ${lastname}, ${fullname}, ${company}, ${designation}
    and resolves Spintax {A|B|C}.
    """
    import random
    
    # 1. Spintax resolution: {choice1|choice2|choice3}
    pattern = re.compile(r"\{([^{}]+)\}")
    resolved = template
    while pattern.search(resolved):
        resolved = pattern.sub(lambda m: random.choice(m.group(1).split("|")), resolved)

    # 2. Template placeholders
    first_name = connection.get("first_name", "")
    last_name = connection.get("last_name", "")
    full_name = connection.get("full_name", "")
    company = connection.get("company", "")
    position = connection.get("position", "")

    replacements = {
        "${firstname}": first_name,
        "${lastname}": last_name,
        "${fullname}": full_name,
        "${company}": company,
        "${designation}": position,
        "${position}": position,
    }

    # Also support lowercase without braces if user types $firstname
    for placeholder, val in replacements.items():
        resolved = resolved.replace(placeholder, val)
        # handle case-insensitive or without braces: $firstname, $company
        plain_key = placeholder.replace("{", "").replace("}", "")
        resolved = re.sub(re.escape(plain_key), val, resolved, flags=re.IGNORECASE)

    # Clean up double spaces if any empty fields
    resolved = re.sub(r" +", " ", resolved).strip()
    return resolved

