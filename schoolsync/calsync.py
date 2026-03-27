"""CalSync — fetch ManageBac .ics calendar and upsert deadlines into SQLite."""
from __future__ import annotations

import logging
from datetime import datetime

import requests
from icalendar import Calendar

from config import ICAL_URL
from db import upsert_deadline

logger = logging.getLogger("schoolsync.calsync")


def fetch_ical(url: str | None = None) -> str:
    target = url or ICAL_URL
    if not target:
        raise ValueError("No ICAL_URL configured. Set it in .env.")
    resp = requests.get(target, timeout=30)
    resp.raise_for_status()
    return resp.text


def parse_events(ical_text: str) -> list[dict]:
    cal = Calendar.from_ical(ical_text)
    events = []
    for component in cal.walk():
        if component.name != "VEVENT":
            continue

        uid = str(component.get("UID", ""))
        summary = str(component.get("SUMMARY", ""))
        dtstart = component.get("DTSTART")
        due_date = dtstart.dt if dtstart else None

        # Normalize to ISO string
        if isinstance(due_date, datetime):
            due_date = due_date.isoformat()
        elif due_date is not None:
            due_date = datetime.combine(due_date, datetime.min.time()).isoformat()

        description = str(component.get("DESCRIPTION", "")) or None

        # Extract class name — ManageBac uses "Class - Assignment" or "Class: Assignment"
        class_name = None
        if " - " in summary:
            class_name, summary = summary.split(" - ", 1)
        elif ": " in summary:
            class_name, summary = summary.split(": ", 1)

        events.append({
            "uid": uid,
            "title": summary.strip(),
            "due_date": due_date,
            "class_name": class_name.strip() if class_name else None,
            "description": description,
        })
    return events


def sync(url: str | None = None) -> int:
    logger.info("Starting CalSync...")
    ical_text = fetch_ical(url)
    events = parse_events(ical_text)
    for ev in events:
        upsert_deadline(**ev)
    logger.info(f"CalSync complete: {len(events)} events synced.")
    return len(events)
