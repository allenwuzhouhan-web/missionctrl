from schoolsync.calsync import fetch_ical
from icalendar import Calendar

text = fetch_ical()
cal = Calendar.from_ical(text)

count = 0
for component in cal.walk():
    if component.name != "VEVENT":
        continue
    print("--- EVENT ---")
    for key in component:
        print(f"  {key}: {component[key]}")
    count += 1
    if count >= 5:
        break
