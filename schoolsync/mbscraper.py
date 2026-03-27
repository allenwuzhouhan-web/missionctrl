"""MBScraper — scrape ManageBac student planner using Playwright + Gemini vision."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from datetime import datetime
from pathlib import Path

import keyring
from playwright.sync_api import sync_playwright, Page

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    MANAGEBAC_URL,
    MANAGEBAC_KEYRING_SERVICE,
    MANAGEBAC_KEYRING_USERNAME,
)
from db import upsert_deadline, deduplicate_deadlines

logger = logging.getLogger("schoolsync.mbscraper")

DEBUG_DIR = Path.home() / ".missionctrl" / "debug"

# Gemini client singleton (same pattern as screensort/analyzer.py)
_client = None


def _get_gemini():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


EXTRACT_PROMPT = """You are looking at a screenshot of a ManageBac "Tasks and Deadlines" page for a student.
The current year is 2026. All dates should be in 2025 or 2026 — do NOT use years like 2020 or 2023.

Extract every assignment/task visible. For each, return:
- "title": the full assignment title (do NOT truncate with "...")
- "class_name": the actual class/subject name, e.g. "English Language Arts Honors(G8)", "ESL(G8)", "PreCalculus", "Science(G8)". IMPORTANT: labels like "Online", "Hardcopy", "Project", "Character Sketch", "Activity" are NOT class names — those are task categories. The class name is the school subject.
- "due_date": due date in ISO format YYYY-MM-DD (or YYYY-MM-DDTHH:MM:SS if time shown). Use the correct year (2025 or 2026).
- "is_event": true if this is NOT a real assignment but rather a performance, concert, contest, sporting event, or school-wide event; false for actual homework/assignments/assessments

If you cannot determine the class name for a task, set class_name to null.
Skip any purely informational items with no title.

Return ONLY a valid JSON array. No markdown fencing or extra text.
Example: [{"title": "Essay Draft", "class_name": "English Language Arts Honors(G8)", "due_date": "2026-03-20", "is_event": false}]"""


def _get_credentials() -> tuple:
    username = MANAGEBAC_KEYRING_USERNAME
    if not username:
        raise ValueError("MANAGEBAC_USERNAME not set in .env")
    password = keyring.get_password(MANAGEBAC_KEYRING_SERVICE, username)
    if not password:
        raise ValueError(
            f"No password in Keychain for service='{MANAGEBAC_KEYRING_SERVICE}', "
            f"user='{username}'. Run:\n"
            f"  python3 -c \"import keyring; keyring.set_password("
            f"'{MANAGEBAC_KEYRING_SERVICE}', '{username}', 'YOUR_PASSWORD')\""
        )
    return username, password


def _dismiss_cookie_banner(page: Page):
    """Click the 'remember me for 30 days' / accept cookies button if present."""
    for selector in [
        "button:has-text('30')",
        "button:has-text('Remember')",
        "button:has-text('Accept')",
        "a:has-text('30')",
        ".cookie-banner button",
        "#cookie-consent button",
        "[data-cookie-consent] button",
    ]:
        try:
            btn = page.locator(selector).first
            if btn.is_visible(timeout=2000):
                btn.click()
                logger.info(f"Dismissed cookie banner via: {selector}")
                page.wait_for_timeout(500)
                return
        except Exception:
            continue


def _login(page: Page, username: str, password: str):
    page.goto(f"{MANAGEBAC_URL}/login")
    page.wait_for_load_state("networkidle")
    _dismiss_cookie_banner(page)
    page.fill("input[name='login']", username)
    page.fill("input[name='password']", password)
    page.click("input[type='submit'], button[type='submit']")
    # Wait for redirect to student area — allows manual SSO/MFA completion
    page.wait_for_url("**/student/**", timeout=60000)
    _dismiss_cookie_banner(page)
    logger.info("Logged into ManageBac.")


_TASK_PATHS = [
    "/student/tasks_and_deadlines",
    "/student/tasks",
    "/student/planner",
    "/student/home",
]


def _navigate_to_tasks(page: Page):
    """Try known ManageBac task page paths until one loads task content."""
    for path in _TASK_PATHS:
        url = f"{MANAGEBAC_URL}{path}"
        logger.info(f"Trying {url}")
        page.goto(url)
        page.wait_for_load_state("networkidle")
        # If the page has substantial content, use it
        body_text = page.inner_text("body")
        if len(body_text) > 200:
            logger.info(f"Using task page: {path}")
            return
    logger.warning("No task page found with substantial content; using last attempted page.")


def _screenshot_full_page(page: Page) -> list[bytes]:
    """Scroll through the page in viewport-sized chunks, taking a screenshot of each."""
    viewport = page.viewport_size
    vh = viewport["height"] if viewport else 800
    total_height = page.evaluate("document.body.scrollHeight")

    screenshots = []
    offset = 0
    while offset < total_height:
        page.evaluate(f"window.scrollTo(0, {offset})")
        page.wait_for_timeout(500)
        screenshots.append(page.screenshot())
        offset += vh

    return screenshots


def _send_screenshot_to_gemini(image_bytes: bytes) -> list[dict]:
    """Send a single screenshot to Gemini and parse the JSON response."""
    b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    response = _get_gemini().models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                    {"text": EXTRACT_PROMPT},
                ],
            }
        ],
    )
    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text[:-3].strip()
    return json.loads(text)


def _make_uid(title: str, due_date: str | None) -> str:
    raw = f"mb:{title}:{due_date or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _scrape_via_screenshot(page: Page) -> list[dict]:
    """Take full-page screenshots, send to Gemini, deduplicate results."""
    chunks = _screenshot_full_page(page)
    logger.info(f"Captured {len(chunks)} viewport screenshots for Gemini extraction.")

    all_items: list[dict] = []
    for i, img in enumerate(chunks):
        try:
            items = _send_screenshot_to_gemini(img)
            logger.info(f"  Chunk {i+1}: {len(items)} items extracted.")
            all_items.extend(items)
        except Exception as e:
            logger.warning(f"  Chunk {i+1} extraction failed: {e}")

    # Deduplicate by (title, due_date)
    seen = set()
    assignments = []
    for item in all_items:
        if item.get("is_event"):
            logger.debug(f"Skipping event: {item.get('title')}")
            continue
        title = (item.get("title") or "").strip()
        if not title:
            continue
        due_date = item.get("due_date")
        key = (title, due_date)
        if key in seen:
            continue
        seen.add(key)
        assignments.append({
            "uid": _make_uid(title, due_date),
            "title": title,
            "due_date": due_date,
            "class_name": (item.get("class_name") or "").strip() or None,
            "description": None,
        })

    logger.info(f"Gemini extracted {len(assignments)} unique assignments (events filtered).")
    return assignments


def _parse_mb_date(time_text: str, group_date_text: str | None) -> str | None:
    """Parse ManageBac date formats into ISO strings.

    time_text: e.g. "Mar 19, 4:40 PM" (from inside the task tile)
    group_date_text: e.g. "Thursday, Mar 19" (from the section header above)
    """
    # Current school year context — assume dates are in the current or next academic year
    now = datetime.now()

    # Try parsing the per-task time like "Mar 19, 4:40 PM"
    # Strip any SVG/icon text artifacts and whitespace
    time_clean = re.sub(r"[^\w\s,:APMapm]", "", time_text).strip()

    for fmt in ("%b %d, %I:%M %p", "%b %d, %I %p", "%b %d"):
        try:
            parsed = datetime.strptime(time_clean, fmt)
            # Assign year: if month is in the past by >6 months, it's next year
            year = now.year
            test = parsed.replace(year=year)
            if (now - test).days > 180:
                year += 1
            return parsed.replace(year=year).isoformat()
        except ValueError:
            continue

    # Fall back to group header date like "Thursday, Mar 19"
    if group_date_text:
        match = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2})", group_date_text)
        if match:
            try:
                parsed = datetime.strptime(f"{match.group(1)} {match.group(2)}", "%b %d")
                year = now.year
                test = parsed.replace(year=year)
                if (now - test).days > 180:
                    year += 1
                return parsed.replace(year=year).strftime("%Y-%m-%d")
            except ValueError:
                pass

    return None


def _extract_task_id_from_href(href: str | None) -> str | None:
    """Extract task ID from href like /student/classes/123/core_tasks/456."""
    if not href:
        return None
    match = re.search(r"/core_tasks/(\d+)", href)
    return match.group(1) if match else None


def _scrape_planner_selectors(page: Page) -> list[dict]:
    """Scrape using actual ManageBac DOM selectors (f-tile structure)."""
    # Scroll to bottom to load all lazy content
    for _ in range(10):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(300)

    task_els = page.query_selector_all("div.f-task-tile")
    if not task_els:
        return []

    assignments = []
    for el in task_els:
        try:
            # Title: inside h5.f-tile__title > a > span.f-truncate-item
            title_el = el.query_selector("h5.f-tile__title a.f-tile__title-link span.f-truncate-item")
            if not title_el:
                title_el = el.query_selector("h5.f-tile__title a.f-tile__title-link")
            title = title_el.inner_text().strip() if title_el else None
            if not title:
                continue

            # Task ID from the title link href
            link_el = el.query_selector("h5.f-tile__title a.f-tile__title-link")
            href = link_el.get_attribute("href") if link_el else None
            task_id = _extract_task_id_from_href(href)

            # Class name: a.f-truncate-item inside .f-tile__description .hstack
            class_el = el.query_selector(".f-tile__description .hstack a.f-truncate-item")
            class_name = class_el.inner_text().strip() if class_el else None

            # Due date/time: first span in .hstack (contains clock icon + text)
            date_el = el.query_selector(".f-tile__description .hstack > span:first-child")
            time_text = date_el.inner_text().strip() if date_el else ""

            # Get group date header: walk up to the section, then find preceding p
            group_date = None
            section = el.evaluate_handle(
                "el => el.closest('section.f-tile__wrapper')"
            )
            if section:
                group_p = section.evaluate_handle(
                    "sec => sec.previousElementSibling && "
                    "sec.previousElementSibling.matches('p.text-secondary') ? "
                    "sec.previousElementSibling : null"
                )
                if group_p:
                    try:
                        group_date = group_p.inner_text().strip()
                    except Exception:
                        pass

            due_date = _parse_mb_date(time_text, group_date) if time_text else None

            uid = task_id or _make_uid(title, due_date)
            assignments.append({
                "uid": uid,
                "title": title,
                "due_date": due_date,
                "class_name": class_name,
                "description": None,
            })
        except Exception as e:
            logger.warning(f"Could not parse task element: {e}")

    return assignments


def _scrape_planner(page: Page) -> list[dict]:
    """Try selector-based scraping first; fall back to Gemini screenshot extraction."""
    _navigate_to_tasks(page)

    assignments = _scrape_planner_selectors(page)
    if assignments:
        logger.info(f"Selector-based scraping found {len(assignments)} tasks.")
        return assignments

    logger.info("Selector-based scraping found 0 tasks — falling back to Gemini screenshot extraction.")
    return _scrape_via_screenshot(page)


def dump_planner():
    """Login, navigate to tasks page, save HTML + screenshot to debug dir for inspection."""
    username, password = _get_credentials()
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        _login(page, username, password)
        _navigate_to_tasks(page)

        # Save HTML
        html_path = DEBUG_DIR / "tasks_page.html"
        html_path.write_text(page.content(), encoding="utf-8")
        print(f"Saved HTML → {html_path}")

        # Save screenshot
        ss_path = DEBUG_DIR / "tasks_page.png"
        page.screenshot(path=str(ss_path), full_page=True)
        print(f"Saved screenshot → {ss_path}")

        browser.close()


def scrape() -> int:
    username, password = _get_credentials()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        _login(page, username, password)
        assignments = _scrape_planner(page)

        for a in assignments:
            upsert_deadline(**a)

        browser.close()

    # Clean up duplicates and garbage class names
    deleted = deduplicate_deadlines()
    if deleted:
        logger.info(f"Dedup: removed {deleted} duplicate deadlines.")

    logger.info(f"MBScraper complete: {len(assignments)} deadlines upserted.")
    return len(assignments)
