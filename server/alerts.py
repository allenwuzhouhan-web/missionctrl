"""Alert Engine — generate smart alerts from deadlines, grades, and matcher data."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from config import (
    ALERT_DEADLINE_HOURS,
    ALERT_GRADE_THRESHOLD,
    ALERT_GRADE_DROP_PCT,
    ALERT_STREAK_COUNT,
    ALERT_STREAK_THRESHOLD,
)
from db import get_deadlines, get_grades, insert_alert
from schoolsync.matcher import match_deadlines_to_grades, _normalize_class

logger = logging.getLogger("server.alerts")


def generate_alerts() -> list[dict]:
    new_alerts = []
    new_alerts.extend(_check_deadline_warnings())
    new_alerts.extend(_check_grade_contextualized_warnings())
    new_alerts.extend(_check_missing_work())
    new_alerts.extend(_check_grade_drops())
    new_alerts.extend(_check_positive_streaks())

    for a in new_alerts:
        insert_alert(**a)

    logger.info(f"Generated {len(new_alerts)} new alerts.")
    return new_alerts


def _check_deadline_warnings() -> list[dict]:
    alerts = []
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(hours=ALERT_DEADLINE_HOURS)
    deadlines = get_deadlines(upcoming_only=True)

    for dl in deadlines:
        if not dl.get("due_date"):
            continue
        try:
            due = datetime.fromisoformat(dl["due_date"])
        except ValueError:
            continue
        if now <= due <= cutoff:
            hours_left = (due - now).total_seconds() / 3600
            alerts.append({
                "alert_type": "deadline_warning",
                "title": f"Due soon: {dl['title']}",
                "message": f"{dl['title']} is due in {hours_left:.0f} hours "
                           f"({due.strftime('%a %b %d %I:%M %p')}).",
                "class_name": dl.get("class_name"),
            })
    return alerts


def _check_grade_contextualized_warnings() -> list[dict]:
    alerts = []
    matches = match_deadlines_to_grades()
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(hours=ALERT_DEADLINE_HOURS)

    for m in matches:
        dl = m["deadline"]
        if not dl.get("due_date"):
            continue
        try:
            due = datetime.fromisoformat(dl["due_date"])
        except ValueError:
            continue
        if not (now <= due <= cutoff):
            continue

        class_name = _normalize_class(dl.get("class_name"), source="mb")
        if not class_name:
            continue
        class_grades = get_grades(class_name=class_name)
        recent = [g for g in class_grades if g.get("percentage") is not None][:5]
        if not recent:
            continue
        avg = sum(g["percentage"] for g in recent) / len(recent)

        if avg < ALERT_GRADE_THRESHOLD:
            alerts.append({
                "alert_type": "grade_context_warning",
                "title": f"Priority: {dl['title']} (grade at {avg:.1f}%)",
                "message": f"{dl['title']} is due soon and your recent average in "
                           f"{class_name} is {avg:.1f}% (below {ALERT_GRADE_THRESHOLD}%). "
                           f"Consider prioritizing this.",
                "class_name": class_name,
            })
    return alerts


def _check_missing_work() -> list[dict]:
    alerts = []
    for g in get_grades():
        if g.get("is_missing"):
            alerts.append({
                "alert_type": "missing_work",
                "title": f"Missing: {g['assignment_name']}",
                "message": f"'{g['assignment_name']}' in {g['class_name']} is marked as missing.",
                "class_name": g["class_name"],
            })
    return alerts


def _check_grade_drops() -> list[dict]:
    alerts = []
    grades = get_grades(limit=1000)

    by_class: dict = {}
    for g in grades:
        by_class.setdefault(g["class_name"], []).append(g)

    for class_name, class_grades in by_class.items():
        pcts = [g["percentage"] for g in class_grades if g.get("percentage") is not None]
        if len(pcts) < 2:
            continue
        latest, previous = pcts[0], pcts[1]
        drop = previous - latest
        if drop >= ALERT_GRADE_DROP_PCT:
            alerts.append({
                "alert_type": "grade_drop",
                "title": f"Grade drop in {class_name}: {previous:.1f}% -> {latest:.1f}%",
                "message": f"Your most recent grade in {class_name} dropped {drop:.1f}% "
                           f"(from {previous:.1f}% to {latest:.1f}%).",
                "class_name": class_name,
            })
    return alerts


def _check_positive_streaks() -> list[dict]:
    alerts = []
    grades = get_grades(limit=1000)

    by_class: dict = {}
    for g in grades:
        by_class.setdefault(g["class_name"], []).append(g)

    for class_name, class_grades in by_class.items():
        streak = 0
        for g in class_grades:
            if g.get("percentage") is not None and g["percentage"] >= ALERT_STREAK_THRESHOLD:
                streak += 1
            else:
                break
        if streak >= ALERT_STREAK_COUNT:
            alerts.append({
                "alert_type": "positive_streak",
                "title": f"On fire in {class_name}!",
                "message": f"You have {streak} consecutive assignments above "
                           f"{ALERT_STREAK_THRESHOLD}% in {class_name}. Keep it up!",
                "class_name": class_name,
            })
    return alerts
