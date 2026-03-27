import os
import re
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")

# API
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash"

# Paths
HOME = Path.home()
DB_PATH = HOME / ".missionctrl" / "missionctrl.db"
SCREENSHOTS_BASE = HOME / "Screenshots"
WATCH_DIR = HOME / "Desktop"

# Categories
CATEGORIES = ["School", "Code", "Gaming", "Maker", "Chat", "Research"]
UNSORTED = "Unsorted"

# === Phase 2: SchoolSync ===

# CalSync
ICAL_URL = os.getenv("ICAL_URL", "")

# GradeBot (PowerSchool)
POWERSCHOOL_URL = os.getenv("POWERSCHOOL_URL", "").rstrip("/")
POWERSCHOOL_KEYRING_SERVICE = "missionctrl-powerschool"
POWERSCHOOL_KEYRING_USERNAME = os.getenv("POWERSCHOOL_USERNAME", "")

# ManageBac (direct scraper)
MANAGEBAC_URL = os.getenv("MANAGEBAC_URL", "").rstrip("/")
MANAGEBAC_KEYRING_SERVICE = "missionctrl-managebac"
MANAGEBAC_KEYRING_USERNAME = os.getenv("MANAGEBAC_USERNAME", "")

# Class name mapping: ManageBac name -> PowerSchool name
CLASS_MAPPING = {
    "Art(G8)": "Art(G8) (Grade 8) 805",
    "Chinese Language Arts(G8)": "Chinese Language Arts(G8) (Grade 8) 805",
    "Computer Science(G8)": "Computer Science(G8) (Grade 8) 805",
    "English Language Arts Honors(G8)": "English Language Arts Honors(G8) (Grade 8) C",
    "ESL(G8)": "ESL(G8) (Grade 8) A",
    "Fitness(G8)": "Fitness(G8) (Grade 8) 805",
    "Geography(G8)": "Geography(G8) (Grade 8) 805",
    "History(G8)": "History(G8) (Grade 8) 805",
    "Home Science(G8)": "Home Science(G8) (Grade 8) 805",
    "Morality and Law(G8)": "Morality and Law(G8) (Grade 8) 805",
    "Physical Education(G8)": "Physical Education(G8) (Grade 8) Lakers",
    "PreCalculus": "PreCalculus (Grade 8) C",
    "Science(G8)": "Science(G8) (Grade 8) 805",
    "Social Studies(G8)": "Social Studies(G8) (Grade 8) 805",
    "String Ensemble(G8)": "String Ensemble(G8) (Grade 8) A",
}

# Alert thresholds
ALERT_DEADLINE_HOURS = 48
ALERT_GRADE_THRESHOLD = 85.0
ALERT_GRADE_DROP_PCT = 3.0
ALERT_STREAK_COUNT = 3
ALERT_STREAK_THRESHOLD = 90.0

# macOS screenshot filename pattern
# macOS uses narrow no-break space (\u202f) before AM/PM, and hours can be single-digit
SCREENSHOT_PATTERN = re.compile(
    r"^Screenshot \d{4}-\d{2}-\d{2} at \d{1,2}\.\d{2}\.\d{2}\s*[AP]M\.png$"
)
