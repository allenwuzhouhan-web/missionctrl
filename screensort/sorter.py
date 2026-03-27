import logging
import shutil
from datetime import datetime
from pathlib import Path

from config import SCREENSHOTS_BASE, UNSORTED
from db import insert_screenshot

logger = logging.getLogger("screensort.sorter")


def sort_screenshot(original_path: Path, analysis: dict):
    category = analysis["category"]
    confidence = analysis.get("confidence", 0.0)

    if confidence < 0.5:
        category = UNSORTED

    # Build new filename: YYYY-MM-DD_category_descriptive-slug.png
    date_str = datetime.now().strftime("%Y-%m-%d")
    slug = analysis.get("filename", "screenshot").lower().replace(" ", "-")
    new_name = f"{date_str}_{category.lower()}_{slug}.png"

    # Target directory
    target_dir = SCREENSHOTS_BASE / category
    target_dir.mkdir(parents=True, exist_ok=True)
    new_path = target_dir / new_name

    # Handle duplicate filenames
    counter = 1
    while new_path.exists():
        new_name = f"{date_str}_{category.lower()}_{slug}_{counter}.png"
        new_path = target_dir / new_name
        counter += 1

    # Move file
    shutil.move(str(original_path), str(new_path))
    logger.info(f"Moved to {new_path}")

    # Log to database
    insert_screenshot(
        original_name=original_path.name,
        new_name=new_name,
        category=category,
        subcategory=analysis.get("subcategory"),
        description=analysis.get("description"),
        confidence=confidence,
        original_path=str(original_path),
        new_path=str(new_path),
    )
