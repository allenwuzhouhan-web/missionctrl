"""Smart Matcher — correlate ManageBac deadlines with PowerSchool grades and screenshots."""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime

from thefuzz import fuzz

from config import CLASS_MAPPING, GEMINI_API_KEY, GEMINI_MODEL
from db import get_deadlines, get_grades, get_screenshots

logger = logging.getLogger("schoolsync.matcher")

DATE_PROXIMITY_DAYS = 14  # widened — teachers often enter grades late

# Event title keywords — these are NOT real assignments
EVENT_KEYWORDS = {
    "contest", "competition", "concert", "performance", "rehearsal",
    "tournament", "match", "game", "ceremony", "assembly", "field trip",
    "比赛", "朗诵比赛", "演讲", "表演", "音乐会", "运动会",
}

# Keywords to infer class from deadline title (for classless deadlines)
CLASS_INFERENCE_MAP = {
    "chinese": "Chinese Language Arts(G8)",
    "中文": "Chinese Language Arts(G8)",
    "语文": "Chinese Language Arts(G8)",
    "作文": "Chinese Language Arts(G8)",
    "阅读": "Chinese Language Arts(G8)",
    "同步练习": "Chinese Language Arts(G8)",
    "precalc": "PreCalculus",
    "math": "PreCalculus",
    "algebra": "PreCalculus",
    "exponential": "PreCalculus",
    "logarithm": "PreCalculus",
    "equation": "PreCalculus",
    "calculus": "PreCalculus",
    "esl": "ESL(G8)",
    "toefl": "ESL(G8)",
    "dubbing": "ESL(G8)",
    "english": "English Language Arts Honors(G8)",
    "essay": "English Language Arts Honors(G8)",
    "ela": "English Language Arts Honors(G8)",
    "novel": "English Language Arts Honors(G8)",
    "reading response": "English Language Arts Honors(G8)",
    "science": "Science(G8)",
    "lab": "Science(G8)",
    "biology": "Science(G8)",
    "physics": "Science(G8)",
    "chemistry": "Science(G8)",
    "experiment": "Science(G8)",
    "history": "History(G8)",
    "geography": "Geography(G8)",
    "geo": "Geography(G8)",
    "map": "Geography(G8)",
    "art": "Art(G8)",
    "sketch": "Art(G8)",
    "drawing": "Art(G8)",
    "painting": "Art(G8)",
    "cs": "Computer Science(G8)",
    "computer": "Computer Science(G8)",
    "coding": "Computer Science(G8)",
    "python": "Computer Science(G8)",
    "programming": "Computer Science(G8)",
    "fitness": "Fitness(G8)",
    "pe": "Physical Education(G8)",
    "morality": "Morality and Law(G8)",
    "law": "Morality and Law(G8)",
    "道法": "Morality and Law(G8)",
    "道德": "Morality and Law(G8)",
    "home science": "Home Science(G8)",
    "cooking": "Home Science(G8)",
    "social studies": "Social Studies(G8)",
    "string": "String Ensemble(G8)",
    "violin": "String Ensemble(G8)",
    "orchestra": "String Ensemble(G8)",
    "ensemble": "String Ensemble(G8)",
    "cello": "String Ensemble(G8)",
}

# Gemini client singleton
_client = None


def _get_gemini():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


def _normalize_class(name: str | None, source: str = "mb") -> str | None:
    """Normalize a class name to its CLASS_MAPPING key (short MB form) as canonical."""
    if not name:
        return None
    name_clean = name.strip()

    _ps_to_key = {v: k for k, v in CLASS_MAPPING.items()}

    if source == "ps":
        if name_clean in CLASS_MAPPING:
            return name_clean
        if name_clean in _ps_to_key:
            return _ps_to_key[name_clean]
        return name_clean

    # MB source: strip common prefixes
    stripped = name_clean
    for prefix in ("MS ", "HS ", "ES "):
        if stripped.startswith(prefix):
            stripped = stripped[len(prefix):]
            break
    stripped = stripped.replace(".(", "(")

    if stripped in CLASS_MAPPING:
        return stripped
    if stripped in _ps_to_key:
        return _ps_to_key[stripped]

    for mb_key in CLASS_MAPPING:
        if stripped.startswith(mb_key) or mb_key.startswith(stripped):
            return mb_key

    return name_clean


def _parse_date(raw: str) -> datetime | None:
    """Parse a date string in ISO or MM/DD/YYYY format."""
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(raw[:len(fmt) + 6], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        return None


def _is_event(title: str) -> bool:
    """Check if a deadline title looks like an event rather than an assignment."""
    title_lower = title.lower()
    return any(kw in title_lower for kw in EVENT_KEYWORDS)


def _guess_grade_category(title: str) -> str | None:
    """Guess whether a deadline corresponds to a Summative or Formative grade.

    Returns "Summative Assessment", "Formative Assessment", or None.
    """
    title_lower = title.lower()
    summative_keywords = {
        "test", "quiz", "exam", "project", "essay", "final",
        "presentation", "report", "assessment", "考试", "写作",
        "期中", "期末", "大作文", "论文",
    }
    formative_keywords = {
        "hw", "homework", "practice", "worksheet", "warm up",
        "warmup", "classwork", "bell ringer", "同步练习",
        "练习", "作业", "小测",
    }
    for kw in summative_keywords:
        if kw in title_lower:
            return "Summative Assessment"
    for kw in formative_keywords:
        if kw in title_lower:
            return "Formative Assessment"
    return None


def _infer_class_from_title(title: str) -> str | None:
    """Try to infer class from deadline title using keyword matching."""
    title_lower = title.lower()

    # Check for Chinese characters -> likely Chinese Language Arts
    if re.search(r"[\u4e00-\u9fff]", title):
        return "Chinese Language Arts(G8)"

    # Check multi-word keys first (longer match = more specific)
    for kw, cls in sorted(CLASS_INFERENCE_MAP.items(), key=lambda x: -len(x[0])):
        if kw in title_lower:
            return cls

    return None


def _compute_date_score(deadline: dict, grade: dict) -> int:
    """Score on date proximity (0-100). 0 if beyond DATE_PROXIMITY_DAYS."""
    if not deadline.get("due_date") or not grade.get("date"):
        return 0
    try:
        dl_date = _parse_date(deadline["due_date"])
        g_date = _parse_date(grade["date"])
        if not dl_date or not g_date:
            return 0
        days_apart = abs((dl_date - g_date).days)
        if days_apart > DATE_PROXIMITY_DAYS:
            return 0
        return int(100 * (1 - days_apart / DATE_PROXIMITY_DAYS))
    except (ValueError, TypeError):
        return 0


def _pick_best_grade(deadline: dict, candidates: list[dict]) -> tuple[dict | None, int]:
    """Pick the best grade from candidates using date proximity + category heuristic.

    When multiple grades fall on the same/close dates, prefer the one matching
    the guessed category (Summative vs Formative).
    """
    if not candidates:
        return None, 0

    guessed_cat = _guess_grade_category(deadline.get("title", ""))

    best_grade = None
    best_score = 0

    for g in candidates:
        score = _compute_date_score(deadline, g)
        if score <= 0:
            continue
        # Category bonus: +10 if the grade category matches our guess
        if guessed_cat and g.get("category") and guessed_cat.lower() in g["category"].lower():
            score = min(100, score + 10)
        if score > best_score:
            best_score = score
            best_grade = g

    return best_grade, best_score


AI_MATCH_PROMPT = """You are matching school assignment deadlines (from ManageBac) to grade entries (from PowerSchool).

IMPORTANT CONTEXT:
- PowerSchool grade names are GENERIC: almost all are just "Formative Assessment", "Summative Assessment", or "CAP"
- Do NOT match by assignment name similarity — it's useless here
- Instead, match by: (1) class/subject, (2) date proximity, (3) assessment type (test→Summative, homework→Formative)

DEADLINES (unmatched):
{deadlines_json}

GRADE ENTRIES (available):
{grades_json}

For each deadline, find the best matching grade entry based on:
1. Class/subject context (deadline class should match grade class)
2. Date proximity (due date should be close to grade date, within ~14 days)
3. Assessment type (tests/projects → Summative, homework/practice → Formative)

Also flag deadlines that are NOT real assignments — performances, concerts, contests, sporting events should be marked as events.

Return a JSON array with one entry per deadline:
[
  {{"deadline_idx": 0, "grade_idx": 2, "confidence": 0.85}},
  {{"deadline_idx": 1, "grade_idx": null, "confidence": 0, "is_event": true}},
  ...
]

- deadline_idx: index in the deadlines array
- grade_idx: index in the grades array, or null if no match
- confidence: 0.0-1.0
- is_event: true if this deadline is an event, not an assignment (omit or false otherwise)

Return ONLY valid JSON. No markdown fencing or extra text."""


def _ai_match_batch(
    unmatched_deadlines: list[dict],
    all_grades: list[dict],
) -> list[dict]:
    """Use Gemini to match unmatched deadlines to grade entries. Retries once on failure."""
    if not unmatched_deadlines or not GEMINI_API_KEY:
        return [{"deadline_idx": i, "grade_idx": None, "confidence": 0}
                for i in range(len(unmatched_deadlines))]

    dl_summary = [
        {"idx": i, "title": d["title"], "class": d.get("class_name"), "due": d.get("due_date")}
        for i, d in enumerate(unmatched_deadlines)
    ]
    gr_summary = [
        {"idx": i, "class": g["class_name"], "assignment": g["assignment_name"],
         "category": g.get("category"), "date": g.get("date")}
        for i, g in enumerate(all_grades)
    ]

    prompt = AI_MATCH_PROMPT.format(
        deadlines_json=json.dumps(dl_summary, indent=2),
        grades_json=json.dumps(gr_summary, indent=2),
    )

    for attempt in range(2):
        try:
            response = _get_gemini().models.generate_content(
                model=GEMINI_MODEL,
                contents=[{"role": "user", "parts": [{"text": prompt}]}],
            )
            text = response.text.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                if text.endswith("```"):
                    text = text[:-3].strip()
            return json.loads(text)
        except Exception as e:
            logger.warning(f"AI matching attempt {attempt+1} failed: {e}")
            if attempt == 0:
                time.sleep(5)

    return [{"deadline_idx": i, "grade_idx": None, "confidence": 0}
            for i in range(len(unmatched_deadlines))]


def match_deadlines_to_grades(skip_ai: bool = False) -> list[dict]:
    deadlines = get_deadlines(upcoming_only=False)
    grades = get_grades()

    # Group grades by normalized class
    grades_by_class: dict[str, list[dict]] = {}
    for g in grades:
        norm = _normalize_class(g["class_name"], source="ps")
        if norm:
            grades_by_class.setdefault(norm, []).append(g)

    results = []
    unmatched = []  # (index_in_results, deadline)
    used_grade_ids: set[int] = set()  # prevent double-matching

    # Pre-filter events
    for dl in deadlines:
        if _is_event(dl.get("title", "")):
            results.append({
                "deadline": dl,
                "grade": None,
                "match_score": 0,
                "match_method": "event_filtered",
            })
            continue

        # Pass 1: class + date proximity (for deadlines WITH a class name)
        norm_class = _normalize_class(dl.get("class_name"), source="mb")
        best_match = None
        best_score = 0

        if norm_class and norm_class in grades_by_class:
            available = [g for g in grades_by_class[norm_class]
                         if g["id"] not in used_grade_ids]
            best_match, best_score = _pick_best_grade(dl, available)

        if best_match:
            used_grade_ids.add(best_match["id"])
            results.append({
                "deadline": dl,
                "grade": best_match,
                "match_score": best_score,
                "match_method": "class+date",
            })
        else:
            idx = len(results)
            results.append({
                "deadline": dl,
                "grade": None,
                "match_score": 0,
                "match_method": "none",
            })
            unmatched.append((idx, dl))

    # Pass 2: title-based class inference (for classless deadlines)
    still_unmatched = []
    for result_idx, dl in unmatched:
        if dl.get("class_name"):
            # Already had a class but no date match — skip to AI
            still_unmatched.append((result_idx, dl))
            continue

        inferred = _infer_class_from_title(dl.get("title", ""))
        if not inferred:
            still_unmatched.append((result_idx, dl))
            continue

        norm_inferred = _normalize_class(inferred, source="mb")
        if norm_inferred and norm_inferred in grades_by_class:
            available = [g for g in grades_by_class[norm_inferred]
                         if g["id"] not in used_grade_ids]
            best_match, best_score = _pick_best_grade(dl, available)
            if best_match:
                used_grade_ids.add(best_match["id"])
                results[result_idx]["grade"] = best_match
                results[result_idx]["match_score"] = best_score
                results[result_idx]["match_method"] = "inferred"
                continue

        still_unmatched.append((result_idx, dl))

    # Pass 3: AI batch matching for remaining unmatched (skip for dashboard speed)
    if still_unmatched and not skip_ai:
        logger.info(f"Pass 3: AI matching {len(still_unmatched)} unmatched deadlines...")
        unmatched_dls = [dl for _, dl in still_unmatched]
        ai_results = _ai_match_batch(unmatched_dls, grades)

        for ai_res in ai_results:
            dl_idx = ai_res.get("deadline_idx")
            if dl_idx is None or dl_idx >= len(still_unmatched):
                continue
            result_idx = still_unmatched[dl_idx][0]

            if ai_res.get("is_event"):
                results[result_idx]["match_method"] = "event_filtered"
                continue

            grade_idx = ai_res.get("grade_idx")
            confidence = ai_res.get("confidence", 0)
            if (grade_idx is not None and 0 <= grade_idx < len(grades)
                    and confidence >= 0.5
                    and grades[grade_idx]["id"] not in used_grade_ids):
                used_grade_ids.add(grades[grade_idx]["id"])
                results[result_idx]["grade"] = grades[grade_idx]
                results[result_idx]["match_score"] = int(confidence * 100)
                results[result_idx]["match_method"] = "ai"

    matched = sum(1 for r in results if r["grade"])
    events = sum(1 for r in results if r["match_method"] == "event_filtered")
    logger.info(f"Matched {matched} of {len(results)} deadlines ({events} events filtered).")
    return results


def link_screenshots_to_classes() -> dict:
    screenshots = get_screenshots(category="School", limit=500)
    by_class: dict = {}

    keyword_map: dict = {}
    all_names = set(CLASS_MAPPING.keys()) | set(CLASS_MAPPING.values())
    for name in all_names:
        for word in name.lower().split():
            if len(word) > 2:
                keyword_map[word] = _normalize_class(name, source="mb") or name

    for ss in screenshots:
        sub = (ss.get("subcategory") or "").lower()
        matched_class = keyword_map.get(sub)
        if not matched_class:
            for kw, cls_name in keyword_map.items():
                if fuzz.ratio(sub, kw) > 80:
                    matched_class = cls_name
                    break
        if matched_class:
            by_class.setdefault(matched_class, []).append(ss)

    logger.info(f"Linked {sum(len(v) for v in by_class.values())} screenshots to {len(by_class)} classes.")
    return by_class
