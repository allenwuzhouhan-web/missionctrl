from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS screenshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    original_name TEXT NOT NULL,
    new_name TEXT NOT NULL,
    category TEXT NOT NULL,
    subcategory TEXT,
    description TEXT,
    confidence REAL,
    original_path TEXT,
    new_path TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deadlines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    due_date TIMESTAMP,
    class_name TEXT,
    description TEXT,
    synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    class_name TEXT NOT NULL,
    assignment_name TEXT NOT NULL,
    category TEXT,
    score REAL,
    points_possible REAL,
    percentage REAL,
    date TEXT,
    is_missing BOOLEAN DEFAULT 0,
    scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(class_name, assignment_name, date)
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_type TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT,
    class_name TEXT,
    is_read BOOLEAN DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript(SCHEMA)
    conn.close()
    print(f"Database initialized at {DB_PATH}")


def insert_screenshot(
    original_name: str,
    new_name: str,
    category: str,
    subcategory: str | None,
    description: str | None,
    confidence: float | None,
    original_path: str,
    new_path: str,
):
    conn = get_db()
    conn.execute(
        """INSERT INTO screenshots
           (original_name, new_name, category, subcategory, description, confidence, original_path, new_path)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (original_name, new_name, category, subcategory, description, confidence, original_path, new_path),
    )
    conn.commit()
    conn.close()


def get_screenshots(category: str | None = None, limit: int = 50) -> list[dict]:
    conn = get_db()
    if category:
        rows = conn.execute(
            "SELECT * FROM screenshots WHERE category = ? ORDER BY created_at DESC LIMIT ?",
            (category, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM screenshots ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# --- Deadlines ---

def upsert_deadline(
    uid: str,
    title: str,
    due_date: str | None,
    class_name: str | None,
    description: str | None,
):
    conn = get_db()
    conn.execute(
        """INSERT INTO deadlines (uid, title, due_date, class_name, description, synced_at)
           VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(uid) DO UPDATE SET
               title=excluded.title,
               due_date=excluded.due_date,
               class_name = CASE WHEN excluded.class_name IS NOT NULL
                            THEN excluded.class_name ELSE deadlines.class_name END,
               description=excluded.description,
               synced_at=CURRENT_TIMESTAMP""",
        (uid, title, due_date, class_name, description),
    )
    conn.commit()
    conn.close()


def get_deadlines(
    class_name: str | None = None,
    upcoming_only: bool = False,
    limit: int = 100,
) -> list[dict]:
    conn = get_db()
    query = "SELECT * FROM deadlines WHERE 1=1"
    params: list = []
    if class_name:
        query += " AND class_name = ?"
        params.append(class_name)
    if upcoming_only:
        query += " AND due_date >= datetime('now')"
    query += " ORDER BY due_date ASC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# --- Grades ---

def upsert_grade(
    class_name: str,
    assignment_name: str,
    category: str | None,
    score: float | None,
    points_possible: float | None,
    percentage: float | None,
    date: str | None,
    is_missing: bool,
):
    conn = get_db()
    conn.execute(
        """INSERT INTO grades
           (class_name, assignment_name, category, score, points_possible,
            percentage, date, is_missing, scraped_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
           ON CONFLICT(class_name, assignment_name, date) DO UPDATE SET
               category=excluded.category,
               score=excluded.score,
               points_possible=excluded.points_possible,
               percentage=excluded.percentage,
               is_missing=excluded.is_missing,
               scraped_at=CURRENT_TIMESTAMP""",
        (class_name, assignment_name, category, score, points_possible,
         percentage, date, int(is_missing)),
    )
    conn.commit()
    conn.close()


def get_grades(
    class_name: str | None = None,
    limit: int = 200,
) -> list[dict]:
    conn = get_db()
    query = "SELECT * FROM grades WHERE 1=1"
    params: list = []
    if class_name:
        query += " AND class_name = ?"
        params.append(class_name)
    query += " ORDER BY date DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(row) for row in rows]


# --- Alerts ---

def insert_alert(
    alert_type: str,
    title: str,
    message: str,
    class_name: str | None = None,
):
    conn = get_db()
    # Dedup: skip if same alert created in last 24 hours
    existing = conn.execute(
        """SELECT 1 FROM alerts
           WHERE alert_type = ? AND title = ?
           AND created_at > datetime('now', '-24 hours')""",
        (alert_type, title),
    ).fetchone()
    if existing:
        conn.close()
        return
    conn.execute(
        "INSERT INTO alerts (alert_type, title, message, class_name) VALUES (?, ?, ?, ?)",
        (alert_type, title, message, class_name),
    )
    conn.commit()
    conn.close()


def get_alerts(
    unread_only: bool = False,
    limit: int = 50,
) -> list[dict]:
    conn = get_db()
    query = "SELECT * FROM alerts WHERE 1=1"
    params: list = []
    if unread_only:
        query += " AND is_read = 0"
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def mark_alert_read(alert_id: int):
    conn = get_db()
    conn.execute("UPDATE alerts SET is_read = 1 WHERE id = ?", (alert_id,))
    conn.commit()
    conn.close()


# --- Deadline deduplication ---

GARBAGE_CLASS_NAMES = {
    "activity", "hardcopy", "online", "project", "character sketch",
    "character", "sketch", "oral", "written", "reading", "writing",
    "homework", "assessment", "task", "assignment", "test", "quiz",
    "formative", "summative", "cap", "n/a", "none", "",
}


def deduplicate_deadlines():
    """Remove duplicate/garbage deadlines.

    Groups by normalized title. Within each group, keeps the best row:
    prefer a real class name, a 2026 date, and an MB task ID (short uid).
    Deletes the rest.
    """
    conn = get_db()
    rows = conn.execute("SELECT * FROM deadlines").fetchall()
    if not rows:
        conn.close()
        return 0

    # Group by normalized title
    groups: dict[str, list[dict]] = {}
    for row in rows:
        r = dict(row)
        key = re.sub(r"\s+", " ", (r["title"] or "").strip().lower())
        groups.setdefault(key, []).append(r)

    delete_ids = []
    cleaned_class = 0

    for _title_key, dupes in groups.items():
        if len(dupes) == 1:
            # Still clean up garbage class names on singles
            d = dupes[0]
            if d["class_name"] and d["class_name"].strip().lower() in GARBAGE_CLASS_NAMES:
                conn.execute("UPDATE deadlines SET class_name = NULL WHERE id = ?", (d["id"],))
                cleaned_class += 1
            # Fix bad years
            if d["due_date"] and not _has_valid_year(d["due_date"]):
                conn.execute("UPDATE deadlines SET due_date = ? WHERE id = ?",
                             (_fix_year(d["due_date"]), d["id"]))
            continue

        # Score each duplicate — higher is better
        scored = []
        for d in dupes:
            score = 0
            has_real_class = (d["class_name"]
                              and d["class_name"].strip().lower() not in GARBAGE_CLASS_NAMES)
            if has_real_class:
                score += 10
            if d["due_date"] and _has_valid_year(d["due_date"]):
                score += 5
            # Prefer MB task IDs (short hex) over sha256 hashes (long)
            if d["uid"] and len(d["uid"]) < 16:
                score += 3
            scored.append((score, d))

        scored.sort(key=lambda x: x[0], reverse=True)
        keep = scored[0][1]

        # Clean garbage class on the keeper too
        if keep["class_name"] and keep["class_name"].strip().lower() in GARBAGE_CLASS_NAMES:
            conn.execute("UPDATE deadlines SET class_name = NULL WHERE id = ?", (keep["id"],))
            cleaned_class += 1

        # Fix bad year on keeper
        if keep["due_date"] and not _has_valid_year(keep["due_date"]):
            conn.execute("UPDATE deadlines SET due_date = ? WHERE id = ?",
                         (_fix_year(keep["due_date"]), keep["id"]))

        for _, d in scored[1:]:
            delete_ids.append(d["id"])

    if delete_ids:
        placeholders = ",".join("?" * len(delete_ids))
        conn.execute(f"DELETE FROM deadlines WHERE id IN ({placeholders})", delete_ids)

    conn.commit()
    deleted = len(delete_ids)
    conn.close()
    return deleted


def fix_swapped_grades() -> int:
    """One-time migration: swap assignment_name <-> category for existing grade rows."""
    conn = get_db()
    rows = conn.execute("SELECT * FROM grades").fetchall()
    if not rows:
        conn.close()
        return 0
    conn.execute("DELETE FROM grades")
    for r in rows:
        r = dict(r)
        conn.execute(
            """INSERT OR REPLACE INTO grades
               (class_name, assignment_name, category, score, points_possible,
                percentage, date, is_missing, scraped_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (r["class_name"], r["category"] or "", r["assignment_name"],
             r["score"], r["points_possible"], r["percentage"],
             r["date"], r["is_missing"], r["scraped_at"]),
        )
    conn.commit()
    conn.close()
    return len(rows)


def _has_valid_year(date_str: str) -> bool:
    """Check if the date string contains year 2025 or 2026."""
    return "2025" in date_str or "2026" in date_str


def _fix_year(date_str: str) -> str:
    """Replace wrong years (2020-2024) with 2026."""
    return re.sub(r"20(?:2[0-4]|1\d)", "2026", date_str)
