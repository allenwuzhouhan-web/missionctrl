from db import get_grades, get_deadlines

grades = get_grades()
deadlines = get_deadlines(upcoming_only=False)

print("=== POWERSCHOOL GRADES (first 20) ===")
for g in grades[:20]:
    print(f"  [{g.get('class_name')}] {g.get('assignment_name')} | date={g.get('date')}")

print("\n=== MANAGEBAC DEADLINES (first 20) ===")
for d in deadlines[:20]:
    print(f"  [{d.get('class_name')}] {d.get('title')} | due={d.get('due_date')}")
