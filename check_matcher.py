import logging
from collections import Counter

logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

from schoolsync.matcher import match_deadlines_to_grades

results = match_deadlines_to_grades()

# Count by method
methods = Counter(r["match_method"] for r in results)
matched = [r for r in results if r["grade"]]
events = [r for r in results if r["match_method"] == "event_filtered"]
unmatched = [r for r in results if not r["grade"] and r["match_method"] != "event_filtered"]

print(f"\n{'='*70}")
print(f"MATCHER RESULTS: {len(matched)} matched, {len(events)} events, {len(unmatched)} unmatched / {len(results)} total")
print(f"By method: {dict(methods)}")
print(f"{'='*70}\n")

if matched:
    print("MATCHED:")
    for r in sorted(matched, key=lambda x: x["match_method"]):
        dl = r["deadline"]
        gr = r["grade"]
        tag = r["match_method"]
        print(f"  [{tag}] score={r['match_score']:3d}  "
              f"{dl['title'][:40]:<40s} → {gr['class_name'][:30]} / {gr['assignment_name'][:25]}  "
              f"(due={dl.get('due_date', '?')[:10]}  graded={gr.get('date', '?')[:10]})")
    print()

if events:
    print("EVENTS (filtered out):")
    for r in events:
        print(f"  [event] {r['deadline']['title']}")
    print()

if unmatched:
    print("UNMATCHED:")
    for r in unmatched:
        dl = r["deadline"]
        cls = dl.get("class_name") or "(no class)"
        print(f"  {dl['title'][:50]:<50s}  class={cls:<30s}  due={dl.get('due_date', '?')}")
    print()
