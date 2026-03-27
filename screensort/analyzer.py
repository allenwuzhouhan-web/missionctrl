import base64
import json
import logging
from pathlib import Path

from google import genai

from config import GEMINI_API_KEY, GEMINI_MODEL, CATEGORIES

logger = logging.getLogger("screensort.analyzer")

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client

PROMPT = f"""Analyze this macOS screenshot and return a JSON object with these fields:
- "filename": a short descriptive slug (lowercase, hyphens, no extension), e.g. "vscode-python-function"
- "category": one of {CATEGORIES}
- "subcategory": a more specific label (e.g. "python", "math", "discord"), lowercase
- "confidence": 0.0-1.0, how confident you are in the category
- "description": one brief sentence describing what's in the screenshot

Return ONLY valid JSON, no markdown fencing or extra text."""


def analyze_screenshot(path: Path) -> dict:
    image_bytes = path.read_bytes()
    b64 = base64.standard_b64encode(image_bytes).decode("utf-8")

    response = _get_client().models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                    {"text": PROMPT},
                ],
            }
        ],
    )

    text = response.text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text[:-3].strip()

    result = json.loads(text)

    # Validate category
    if result.get("category") not in CATEGORIES:
        logger.warning(f"Unknown category '{result.get('category')}', defaulting to low confidence")
        result["category"] = CATEGORIES[0]
        result["confidence"] = 0.3

    return result
