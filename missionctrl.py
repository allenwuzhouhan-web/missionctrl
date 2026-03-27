#!/usr/bin/env python3
"""MissionCtrl — local-first personal ops center."""

import os
import sys

# Ensure we're running from the project directory so relative imports work
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import logging

from db import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)


def main():
    if len(sys.argv) < 2:
        print("Usage: python missionctrl.py <command>")
        print("Commands:")
        print("  dashboard   — Launch web dashboard (optional: port number, default 5050)")
        print("  screensort  — Watch Desktop for screenshots and auto-sort them")
        print("  calsync     — Sync ManageBac calendar deadlines")
        print("  mbsync      — Scrape ManageBac planner for class-tagged deadlines (--dump for debug)")
        print("  gradebot    — Scrape PowerSchool grades")
        print("  alerts      — Generate smart alerts")
        print("  status      — Quick overview of deadlines and alerts")
        print("  fixgrades   — One-time fix: swap assignment_name/category in existing grades")
        print("  initdb      — Initialize the database")
        sys.exit(1)

    command = sys.argv[1]

    if command == "initdb":
        init_db()

    elif command == "screensort":
        init_db()
        from screensort.watcher import start_watcher
        start_watcher()

    elif command == "calsync":
        init_db()
        from schoolsync.calsync import sync
        count = sync()
        print(f"Synced {count} calendar events.")

    elif command == "mbsync":
        init_db()
        if "--dump" in sys.argv:
            from schoolsync.mbscraper import dump_planner
            dump_planner()
        else:
            from schoolsync.mbscraper import scrape
            count = scrape()
            print(f"Synced {count} ManageBac assignments.")

    elif command == "gradebot":
        init_db()
        from schoolsync.gradebot import scrape
        count = scrape()
        print(f"Scraped {count} assignments.")

    elif command == "alerts":
        init_db()
        from server.alerts import generate_alerts
        new = generate_alerts()
        if not new:
            print("No new alerts.")
        else:
            for a in new:
                print(f"  [{a['alert_type']}] {a['title']}")
                print(f"    {a['message']}")
            print(f"\n{len(new)} alert(s) generated.")

    elif command == "dashboard":
        init_db()
        from dashboard import create_app
        app = create_app()
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 5050
        print(f"MissionCtrl Dashboard: http://localhost:{port}")
        app.run(host="127.0.0.1", port=port, debug=False)

    elif command == "fixgrades":
        init_db()
        from db import fix_swapped_grades
        count = fix_swapped_grades()
        print(f"Swapped assignment_name <-> category for {count} grades.")

    elif command == "status":
        init_db()
        from db import get_deadlines, get_alerts
        deadlines = get_deadlines(upcoming_only=True, limit=5)
        alerts = get_alerts(unread_only=True, limit=5)
        print(f"Upcoming deadlines: {len(deadlines)}")
        for d in deadlines:
            print(f"  {d['due_date'][:10] if d['due_date'] else '???'} | {d['title']}")
        print(f"\nUnread alerts: {len(alerts)}")
        for a in alerts:
            print(f"  [{a['alert_type']}] {a['title']}")

    else:
        print(f"Unknown command: {command}")
        sys.exit(1)


if __name__ == "__main__":
    main()
