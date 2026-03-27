"""MissionCtrl Dashboard — Flask web UI."""
from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, send_file

import keyring

# Add project root to path so we can import db, config, etc.
_project_root = str(Path(__file__).resolve().parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import config
from config import CATEGORIES, CLASS_MAPPING
from db import get_alerts, get_deadlines, get_grades, get_screenshots, mark_alert_read, upsert_deadline
from schoolsync.matcher import _normalize_class, match_deadlines_to_grades
from server.alerts import generate_alerts

logger = logging.getLogger("dashboard")

# Matcher cache — skip AI by default for speed
_matcher_cache: dict = {"data": None, "timestamp": 0}
MATCHER_CACHE_TTL = 300  # 5 minutes


def _cached_matcher(skip_ai: bool = True) -> list[dict]:
    now = time.time()
    if _matcher_cache["data"] is None or (now - _matcher_cache["timestamp"]) > MATCHER_CACHE_TTL:
        try:
            _matcher_cache["data"] = match_deadlines_to_grades(skip_ai=skip_ai)
            _matcher_cache["timestamp"] = now
        except Exception as e:
            logger.warning(f"Matcher failed: {e}")
            _matcher_cache["data"] = _matcher_cache["data"] or []
    return _matcher_cache["data"]


def _invalidate_cache():
    _matcher_cache["data"] = None
    _matcher_cache["timestamp"] = 0


_BEIJING = timezone(timedelta(hours=8))


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        pass
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _hours_remaining(due_date_str: str | None) -> float | None:
    dt = _parse_dt(due_date_str)
    if not dt:
        return None
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_BEIJING)
    return (dt - now).total_seconds() / 3600


def _enrich_deadline(dl: dict) -> dict:
    """Normalize class name and add hours_remaining to a deadline dict."""
    dl["class_name"] = _normalize_class(dl.get("class_name"), source="mb")
    dl["hours_remaining"] = _hours_remaining(dl.get("due_date"))
    return dl


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).parent / "templates"),
        static_folder=str(Path(__file__).parent / "static"),
    )

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/classes")
    def api_classes():
        return jsonify(sorted(CLASS_MAPPING.keys()))

    @app.route("/api/dashboard")
    def api_dashboard():
        # Alerts
        alerts = get_alerts(unread_only=True)

        # All deadlines for analysis
        all_deadlines = get_deadlines(upcoming_only=False, limit=500)
        upcoming = get_deadlines(upcoming_only=True, limit=10)
        for dl in upcoming:
            _enrich_deadline(dl)

        # Due today / due this week
        now = datetime.now(_BEIJING)
        today_end = now.replace(hour=23, minute=59, second=59)
        week_end = now + timedelta(days=7)
        overdue_cutoff = now - timedelta(days=5)

        due_today = []
        due_this_week = []
        overdue = []
        for dl in all_deadlines:
            dt = _parse_dt(dl.get("due_date"))
            if not dt:
                continue
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_BEIJING)
            if dt < now:
                if dt >= overdue_cutoff:
                    overdue.append(_enrich_deadline(dict(dl)))
            elif dt <= today_end:
                due_today.append(_enrich_deadline(dict(dl)))
            elif dt <= week_end:
                due_this_week.append(_enrich_deadline(dict(dl)))

        # Class summary
        all_grades = get_grades(limit=1000)
        by_class: dict[str, list] = {}
        for g in all_grades:
            norm = _normalize_class(g["class_name"], source="ps")
            if norm:
                by_class.setdefault(norm, []).append(g)

        class_summary = []
        for cls_name in sorted(CLASS_MAPPING.keys()):
            grades = by_class.get(cls_name, [])
            pcts = [g["percentage"] for g in grades if g.get("percentage") is not None]
            # Sort grades by date for sparkline data
            dated = []
            for g in grades:
                dt = _parse_dt(g.get("date"))
                if dt and g.get("percentage") is not None:
                    dated.append({"date": dt.isoformat(), "pct": g["percentage"]})
            dated.sort(key=lambda x: x["date"])

            class_summary.append({
                "class_name": cls_name,
                "grade_count": len(grades),
                "avg_percentage": round(sum(pcts) / len(pcts), 1) if pcts else None,
                "missing_count": sum(1 for g in grades if g.get("is_missing")),
                "sparkline": [d["pct"] for d in dated[-10:]],
            })

        # Quick stats
        all_pcts = [g["percentage"] for g in all_grades if g.get("percentage") is not None]
        quick_stats = {
            "total_deadlines": len(all_deadlines),
            "due_today": len(due_today),
            "due_this_week": len(due_this_week) + len(due_today),
            "overdue_count": len(overdue),
            "avg_grade": round(sum(all_pcts) / len(all_pcts), 1) if all_pcts else None,
            "missing_work_count": sum(1 for g in all_grades if g.get("is_missing")),
            "total_classes": len(CLASS_MAPPING),
        }

        return jsonify({
            "alerts": [dict(a) for a in alerts],
            "upcoming_deadlines": upcoming,
            "due_today": due_today,
            "overdue": overdue[-5:],  # last 5 overdue
            "class_summary": class_summary,
            "quick_stats": quick_stats,
        })

    @app.route("/api/grades")
    def api_grades():
        class_filter = request.args.get("class")
        all_grades = get_grades(limit=1000)

        by_class: dict[str, list] = {}
        for g in all_grades:
            norm = _normalize_class(g["class_name"], source="ps") or g["class_name"]
            entry = dict(g)
            entry["class_name"] = norm
            by_class.setdefault(norm, []).append(entry)

        if class_filter:
            by_class = {k: v for k, v in by_class.items() if k == class_filter}

        def _date_sort_key(g):
            """Convert MM/DD/YYYY to sortable YYYY-MM-DD."""
            d = g.get("date") or ""
            parts = d.split("/")
            if len(parts) == 3:
                return f"{parts[2]}-{parts[0].zfill(2)}-{parts[1].zfill(2)}"
            return d

        for cls in by_class:
            by_class[cls].sort(key=_date_sort_key)

        return jsonify(by_class)

    @app.route("/api/deadlines")
    def api_deadlines():
        class_filter = request.args.get("class")
        status_filter = request.args.get("status")

        # Use fast matcher (skip_ai=True) so this never hangs
        results = _cached_matcher(skip_ai=True)

        out = []
        for r in results:
            dl = dict(r["deadline"])
            _enrich_deadline(dl)

            entry = {
                "deadline": dl,
                "grade": dict(r["grade"]) if r.get("grade") else None,
                "match_score": r.get("match_score", 0),
                "match_method": r.get("match_method", "none"),
            }
            out.append(entry)

        if class_filter:
            out = [r for r in out if r["deadline"].get("class_name") == class_filter]
        if status_filter:
            if status_filter == "matched":
                out = [r for r in out if r["grade"]]
            elif status_filter == "unmatched":
                out = [r for r in out if not r["grade"] and r["match_method"] != "event_filtered"]
            elif status_filter == "events":
                out = [r for r in out if r["match_method"] == "event_filtered"]

        # Hide deadlines overdue by more than 5 days
        now = datetime.now(_BEIJING)
        cutoff = now - timedelta(days=5)

        def _not_stale(r):
            dt = _parse_dt(r["deadline"].get("due_date"))
            if not dt:
                return True
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_BEIJING)
            return dt >= cutoff

        out = [r for r in out if _not_stale(r)]
        out.sort(key=lambda r: r["deadline"].get("due_date") or "9999")
        return jsonify(out)

    @app.route("/api/alerts")
    def api_alerts():
        unread = request.args.get("unread", "false").lower() == "true"
        alerts = get_alerts(unread_only=unread)
        return jsonify([dict(a) for a in alerts])

    @app.route("/api/alerts/<int:alert_id>/read", methods=["POST"])
    def api_mark_alert_read(alert_id: int):
        mark_alert_read(alert_id)
        return jsonify({"ok": True})

    @app.route("/api/screenshots")
    def api_screenshots():
        category = request.args.get("category")
        screenshots = get_screenshots(category=category, limit=200)
        return jsonify([dict(s) for s in screenshots])

    @app.route("/api/screenshot-image/<int:screenshot_id>")
    def screenshot_image(screenshot_id: int):
        screenshots = get_screenshots(limit=500)
        ss = next((s for s in screenshots if s["id"] == screenshot_id), None)
        if not ss:
            abort(404)
        path = Path(ss["new_path"])
        if not path.exists():
            abort(404)
        return send_file(str(path), mimetype="image/png")

    @app.route("/api/performance")
    def api_performance():
        all_grades = get_grades(limit=1000)
        by_class: dict[str, list] = {}
        for g in all_grades:
            norm = _normalize_class(g["class_name"], source="ps")
            if norm:
                by_class.setdefault(norm, []).append(g)

        perf = []
        for cls_name in sorted(CLASS_MAPPING.keys()):
            grades = by_class.get(cls_name, [])
            pcts = [g["percentage"] for g in grades if g.get("percentage") is not None]
            perf.append({
                "class_name": cls_name,
                "avg_percentage": round(sum(pcts) / len(pcts), 1) if pcts else None,
                "grade_count": len(grades),
                "missing_count": sum(1 for g in grades if g.get("is_missing")),
            })
        return jsonify(perf)

    @app.route("/api/deadlines/create", methods=["POST"])
    def api_create_deadline():
        data = request.get_json()
        if not data or not data.get("title"):
            return jsonify({"error": "title is required"}), 400
        uid = f"manual-{int(time.time() * 1000)}"
        upsert_deadline(
            uid=uid,
            title=data["title"],
            due_date=data.get("due_date"),
            class_name=data.get("class_name"),
            description=data.get("description"),
        )
        _invalidate_cache()
        return jsonify({"ok": True, "uid": uid})

    @app.route("/api/refresh")
    def api_refresh():
        _invalidate_cache()
        try:
            generate_alerts()
        except Exception as e:
            logger.warning(f"Alert generation failed: {e}")
        return api_dashboard()

    # ===== SETTINGS =====

    @app.route("/api/settings")
    def api_settings():
        """Return current credential usernames and whether passwords are set."""
        env_path = Path(__file__).resolve().parent.parent / ".env"
        env_vals = {}
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    env_vals[k.strip()] = v.strip()

        mb_user = env_vals.get("MANAGEBAC_USERNAME", "")
        ps_user = env_vals.get("POWERSCHOOL_USERNAME", "")
        ical_url = env_vals.get("ICAL_URL", "")
        gemini_key = env_vals.get("GEMINI_API_KEY", "")

        mb_has_pw = bool(keyring.get_password(
            config.MANAGEBAC_KEYRING_SERVICE, mb_user
        )) if mb_user else False
        ps_has_pw = bool(keyring.get_password(
            config.POWERSCHOOL_KEYRING_SERVICE, ps_user
        )) if ps_user else False

        return jsonify({
            "managebac_username": mb_user,
            "managebac_has_password": mb_has_pw,
            "powerschool_username": ps_user,
            "powerschool_has_password": ps_has_pw,
            "ical_url": ical_url,
            "gemini_api_key": gemini_key[:8] + "..." if len(gemini_key) > 8 else gemini_key,
        })

    @app.route("/api/settings", methods=["POST"])
    def api_settings_save():
        """Save credentials to .env and Keychain."""
        data = request.get_json()
        if not data:
            return jsonify({"error": "No data"}), 400

        env_path = Path(__file__).resolve().parent.parent / ".env"

        # Read current .env
        env_lines = {}
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line_stripped = line.strip()
                if "=" in line_stripped and not line_stripped.startswith("#"):
                    k, v = line_stripped.split("=", 1)
                    env_lines[k.strip()] = v.strip()

        # Update usernames in .env
        changed = False
        for env_key, form_key in [
            ("MANAGEBAC_USERNAME", "managebac_username"),
            ("POWERSCHOOL_USERNAME", "powerschool_username"),
            ("ICAL_URL", "ical_url"),
            ("GEMINI_API_KEY", "gemini_api_key"),
        ]:
            val = data.get(form_key)
            if val is not None and val != env_lines.get(env_key, ""):
                env_lines[env_key] = val
                changed = True

        # Ensure URL keys stay in .env even if unchanged
        for key in ["POWERSCHOOL_URL", "MANAGEBAC_URL"]:
            if key not in env_lines:
                env_lines[key] = getattr(config, key, "")

        if changed:
            lines = [f"{k}={v}" for k, v in env_lines.items()]
            env_path.write_text("\n".join(lines) + "\n")
            # Reload config values
            os.environ.update(env_lines)
            config.MANAGEBAC_KEYRING_USERNAME = env_lines.get("MANAGEBAC_USERNAME", "")
            config.POWERSCHOOL_KEYRING_USERNAME = env_lines.get("POWERSCHOOL_USERNAME", "")
            config.ICAL_URL = env_lines.get("ICAL_URL", "")
            config.GEMINI_API_KEY = env_lines.get("GEMINI_API_KEY", "")

        # Save passwords to Keychain
        mb_user = env_lines.get("MANAGEBAC_USERNAME", "") or data.get("managebac_username", "")
        ps_user = env_lines.get("POWERSCHOOL_USERNAME", "") or data.get("powerschool_username", "")

        mb_pw = data.get("managebac_password")
        if mb_pw and mb_user:
            keyring.set_password(config.MANAGEBAC_KEYRING_SERVICE, mb_user, mb_pw)

        ps_pw = data.get("powerschool_password")
        if ps_pw and ps_user:
            keyring.set_password(config.POWERSCHOOL_KEYRING_SERVICE, ps_user, ps_pw)

        return jsonify({"ok": True})

    return app
