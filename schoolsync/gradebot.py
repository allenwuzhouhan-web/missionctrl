"""GradeBot — scrape PowerSchool grades using Playwright."""
from __future__ import annotations

import logging
import re

import keyring
from playwright.sync_api import sync_playwright, Page

from config import (
    POWERSCHOOL_URL,
    POWERSCHOOL_KEYRING_SERVICE,
    POWERSCHOOL_KEYRING_USERNAME,
)
from db import upsert_grade

logger = logging.getLogger("schoolsync.gradebot")


def _get_credentials() -> tuple:
    username = POWERSCHOOL_KEYRING_USERNAME
    if not username:
        raise ValueError("POWERSCHOOL_USERNAME not set in .env")
    password = keyring.get_password(POWERSCHOOL_KEYRING_SERVICE, username)
    if not password:
        raise ValueError(
            f"No password in Keychain for service='{POWERSCHOOL_KEYRING_SERVICE}', "
            f"user='{username}'. Run:\n"
            f"  python -c \"import keyring; keyring.set_password("
            f"'{POWERSCHOOL_KEYRING_SERVICE}', '{username}', 'YOUR_PASSWORD')\""
        )
    return username, password


def _login(page: Page, username: str, password: str):
    page.goto(f"{POWERSCHOOL_URL}/public/home.html")
    page.wait_for_load_state("networkidle")
    page.fill("#fieldAccount", username)
    page.fill("#fieldPassword", password)
    page.click("#btn-enter-sign-in")
    page.wait_for_load_state("networkidle")
    logger.info("Logged into PowerSchool.")


def _select_term_on_home(page: Page):
    """Try to switch to the current/latest term on the PowerSchool home page.

    PowerSchool home page often has term selector links or buttons
    that control which term's data is shown for all classes.
    """
    # Try clicking term links — only use href-based selectors (safe)
    for selector in [
        "a[href*='fg=S2']",
        "a[href*='fg=Q4']",
        "a[href*='fg=Q3']",
        "a[href*='fg=Q2']",
    ]:
        try:
            link = page.query_selector(selector)
            if link and link.is_visible():
                text = (link.inner_text() or "").strip()
                logger.info(f"Clicking term selector: '{text}'")
                link.click()
                page.wait_for_load_state("networkidle")
                return True
        except Exception:
            continue

    # Try finding a dropdown/select for terms
    try:
        select = page.query_selector("select[name*='term'], select[name*='fg'], select.term-select")
        if select:
            options = select.query_selector_all("option")
            # Pick the latest term option
            for opt in reversed(options):
                val = opt.get_attribute("value") or ""
                text = (opt.inner_text() or "").strip()
                if any(t in val.upper() or t in text.upper() for t in ["S2", "Q4", "Q3", "Q2"]):
                    select.select_option(value=val)
                    page.wait_for_load_state("networkidle")
                    logger.info(f"Selected term from dropdown: '{text}'")
                    return True
    except Exception:
        pass

    logger.info("No term selector found on home page — using default term.")
    return False


def _get_class_links(page: Page) -> list[dict]:
    page.goto(f"{POWERSCHOOL_URL}/guardian/home.html")
    page.wait_for_load_state("networkidle")

    # Don't try term selection on home page — it can break navigation.
    # Term selection happens on individual class score pages instead.

    try:
        page.wait_for_selector("tr[id^='ccid_']", timeout=10000)
    except Exception:
        logger.warning("Timed out waiting for class rows.")

    classes = []
    rows = page.query_selector_all("tr[id^='ccid_']")

    for row in rows:
        link_el = row.query_selector("a[href*='scores']")
        name_el = row.query_selector("td.table-element-text-align-start")
        if not link_el or not name_el:
            continue
        name = name_el.evaluate(
            "td => td.childNodes[0].textContent"
        ).replace("\u00a0", "").strip()
        if not name:
            continue
        raw_url = link_el.get_attribute("href")
        # Rewrite to full-year view (fg=Y25) so we get S1 + S2 grades
        full_year_url = re.sub(r"fg=\w+", "fg=Y25", raw_url)
        # Ensure begdate/enddate are present (some URLs lack them)
        if "begdate=" in full_year_url:
            full_year_url = re.sub(r"begdate=[\d/]+", "begdate=08/29/2025", full_year_url)
        else:
            full_year_url += "&begdate=08/29/2025"
        if "enddate=" in full_year_url:
            full_year_url = re.sub(r"enddate=[\d/]+", "enddate=07/05/2026", full_year_url)
        else:
            full_year_url += "&enddate=07/05/2026"
        classes.append({
            "name": name,
            "url": full_year_url,
        })

    logger.info(f"Found {len(classes)} classes.")
    return classes


def _get_term_urls(base_url: str) -> list[dict]:
    """Generate score page URLs for multiple terms from a base score URL.

    Just swaps the fg= parameter — don't touch dates, let PowerSchool handle them.
    Strips date params for non-original terms so PS uses term defaults.
    """
    results = [{"fg": "original", "url": base_url}]

    # Try Q2 and S2 (current semester) with no date params
    url_no_dates = re.sub(r"&?begdate=[^&]+", "", base_url)
    url_no_dates = re.sub(r"&?enddate=[^&]+", "", url_no_dates)

    for fg in ["Q2", "S2"]:
        url = re.sub(r"fg=\w+", f"fg={fg}", url_no_dates)
        if url != base_url:
            results.append({"fg": fg, "url": url})

    return results


def _try_select_term_on_scores_page(page: Page):
    """After navigating to a class scores page, try to find and click S2/latest term."""
    # Look for term navigation links on the scores page itself
    term_links = page.query_selector_all("a[href*='fg=']")
    if not term_links:
        return

    # Score terms by preference (higher = more recent)
    term_pref = {"S2": 20, "Q4": 19, "Q3": 18, "S1": 17, "Q2": 16, "Q1": 15, "Y1": 10}

    best_link = None
    best_score = -1

    for link in term_links:
        text = (link.inner_text() or "").strip().upper()
        href = link.get_attribute("href") or ""
        fg_match = re.search(r"fg=(\w+)", href)
        term = fg_match.group(1).upper() if fg_match else text
        for key, score in term_pref.items():
            if key in term and score > best_score:
                best_score = score
                best_link = link

    if best_link and best_score > 17:  # Only click if we found something better than S1
        term_text = (best_link.inner_text() or "").strip()
        logger.info(f"  Switching to term: {term_text}")
        best_link.click()
        page.wait_for_load_state("networkidle")


def _find_score_pct_indices(cells: list) -> tuple[int, int]:
    """Scan cells from the right to find score (X/Y) and percentage columns.

    PowerSchool tables have variable column counts due to colspan on Flags.
    The reliable pattern from the right is:
    [..., score(X/Y), percentage(number), letter_grade, view_comments]

    Returns (score_index, pct_index) or falls back to (-4, -3).
    """
    n = len(cells)
    # Scan from the right looking for the score cell (contains "/")
    for i in range(n - 1, 2, -1):
        text = (cells[i].inner_text() or "").strip()
        if "/" in text and any(c.isdigit() for c in text):
            # Found the score cell — percentage is the next one
            return i, i + 1 if i + 1 < n else i
    # Fallback: assume score is 4th from end, pct is 3rd from end
    return n - 4, n - 3


def _scrape_class_grades(page: Page, class_info: dict) -> list[dict]:
    url = class_info["url"]
    if not url.startswith("http"):
        url = f"{POWERSCHOOL_URL}/guardian/{url.lstrip('/')}"
    import time as _time

    logger.info(f"  Loading: {url}")
    page.goto(url)
    page.wait_for_load_state("networkidle")

    # Wait for Angular to render the score table (PS uses ng-scope)
    try:
        page.wait_for_selector("table#scoreTable, table.assignmentTable", timeout=8000)
    except Exception:
        # One retry with longer wait
        logger.info(f"  Table not found, retrying...")
        _time.sleep(3)
        page.reload()
        page.wait_for_load_state("networkidle")
        try:
            page.wait_for_selector("table#scoreTable, table.assignmentTable", timeout=8000)
        except Exception:
            pass

    assignments = []

    # Wait for tables to load (some pages use AJAX)
    try:
        page.wait_for_selector("table", timeout=5000)
    except Exception:
        pass

    rows = page.query_selector_all("table.assignmentTable tr:not(.center)")
    if not rows:
        rows = page.query_selector_all("table#scoreTable tr")
    if not rows:
        # Try any table with grade-like content
        rows = page.query_selector_all("table tr")

    # Debug: if no data rows found, log what tables exist
    data_rows = [r for r in rows if len(r.query_selector_all("td")) >= 4]
    if not data_rows:
        tables = page.query_selector_all("table")
        logger.info(f"  DEBUG: {len(tables)} tables, {len(rows)} rows on page")
        for i, t in enumerate(tables[:5]):
            tid = t.get_attribute("id") or ""
            tcls = t.get_attribute("class") or ""
            tr_count = len(t.query_selector_all("tr"))
            logger.info(f"    table[{i}] id='{tid}' class='{tcls}' rows={tr_count}")

    score_idx = None
    pct_idx = None
    logged_sample = False

    for row in rows:
        cells = row.query_selector_all("td")
        if len(cells) < 4:
            continue
        try:
            n = len(cells)

            # Detect score/pct columns on first data row
            if score_idx is None:
                score_idx, pct_idx = _find_score_pct_indices(cells)
                # Log sample for debugging
                all_text = [(cells[i].inner_text() or "").strip()[:30] for i in range(n)]
                logger.info(f"  Sample row ({n} cells): {all_text}")
                logger.info(f"  Using score_idx={score_idx}, pct_idx={pct_idx}")

            date_text = (cells[0].inner_text() or "").strip()
            category_text = (cells[1].inner_text() or "").strip()
            name_text = (cells[2].inner_text() or "").strip() if n > 4 else ""

            score_text = (cells[score_idx].inner_text() or "").strip() if score_idx < n else ""
            pct_text = (cells[pct_idx].inner_text() or "").strip() if pct_idx < n else ""

            # Check for missing status via row class or score text
            # (Don't scan flag cells — their labels always contain "missing")
            row_class = (row.get_attribute("class") or "").lower()
            is_missing = (
                "missing" in row_class
                or score_text == "M"
                or "missing" in score_text.lower()
            )

            score, points_possible, percentage = _parse_score(score_text, pct_text)

            assignments.append({
                "class_name": class_info["name"],
                "assignment_name": name_text or category_text,
                "category": category_text if name_text else None,
                "score": score,
                "points_possible": points_possible,
                "percentage": percentage,
                "date": date_text or None,
                "is_missing": is_missing,
            })
        except Exception as e:
            logger.warning(f"Could not parse row in {class_info['name']}: {e}")
    return assignments


def _parse_score(score_text: str, pct_text: str) -> tuple:
    score = points_possible = percentage = None
    # Clean score text — may have extra info in parentheses or newlines
    clean = score_text.split("\n")[0].strip()  # Take first line only
    clean = clean.replace("\u2014", "").replace("\u2013", "").replace("—", "").replace("--", "").strip()
    if "/" in clean:
        parts = clean.split("/")
        try:
            score = float(parts[0].strip())
            points_possible = float(parts[1].strip())
        except ValueError:
            pass
    elif clean.replace(".", "", 1).isdigit():
        try:
            score = float(clean)
        except ValueError:
            pass
    pct_clean = pct_text.replace("%", "").replace("\u2014", "").replace("\u2013", "").replace("—", "").replace("--", "").strip()
    if pct_clean:
        try:
            percentage = float(pct_clean)
        except ValueError:
            pass
    if score is not None and points_possible and percentage is None:
        percentage = round(score / points_possible * 100, 2)
    return score, points_possible, percentage


def scrape() -> int:
    username, password = _get_credentials()
    total = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()

        _login(page, username, password)
        classes = _get_class_links(page)

        import time as _time
        for i, cls in enumerate(classes):
            if i > 0:
                _time.sleep(2)
            assignments = _scrape_class_grades(page, cls)
            for a in assignments:
                upsert_grade(**a)
            total += len(assignments)
            logger.info(f"  {cls['name']}: {len(assignments)} assignments")

        browser.close()

    logger.info(f"GradeBot complete: {total} assignments scraped.")
    return total
