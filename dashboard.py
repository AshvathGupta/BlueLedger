"""Presentation data for the grades dashboard and local daily grade snapshots."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path


def number(value):
    try:
        n = float(str(value).strip().replace("%", "").replace(",", ""))
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def iso_date(value):
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(str(value), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def mark_details(mark):
    categories = []
    for item in mark.get("gradeCalculationSummary") or []:
        if not isinstance(item, dict) or str(item.get("type", "")).upper() == "TOTAL":
            continue
        categories.append({
            "name": item.get("type") or "Uncategorized",
            "weight": number(item.get("weight")),
            "earned": number(item.get("points")),
            "possible": number(item.get("pointsPossible")),
        })
    assignments = []
    for item in mark.get("assignments") or []:
        category = item.get("type") or "Uncategorized"
        earned = number(item.get("scoreCalValue"))
        if earned is None:
            earned = number(item.get("score"))
        possible = number(item.get("scoreMaxValue"))
        if possible is None:
            possible = number(item.get("pointPossible"))
        assignments.append({
            "name": item.get("measure") or item.get("measureDescription") or "Untitled assignment",
            "category": category,
            "date": iso_date(item.get("dueDate")) or iso_date(item.get("date")),
            "display": item.get("displayScore") or "Not graded",
            "earned": earned,
            "possible": possible,
        })
    # If the district does not provide category weights, expose categories
    # without inventing weights. The calculator can estimate by total points.
    if not categories:
        by_name = {}
        for a in assignments:
            cat = by_name.setdefault(a["category"], {
                "name": a["category"], "weight": None, "earned": 0, "possible": 0,
            })
            if a["earned"] is not None and a["possible"] is not None and a["possible"] > 0:
                cat["earned"] += a["earned"]
                cat["possible"] += a["possible"]
        categories = list(by_name.values())
    return {"categories": categories, "assignments": assignments}


def dashboard_data(gradebooks):
    periods = []
    classes = {}
    for book in gradebooks:
        period = book.get("reportingPeriod") or {}
        label = period.get("gradePeriod")
        index = period.get("index")
        if label is None or index is None:
            continue
        index = str(index)
        if not any(p["index"] == index for p in periods):
            periods.append({"index": index, "label": str(label),
                            "start": iso_date(period.get("startDate")),
                            "end": iso_date(period.get("endDate"))})
        for course in book.get("courses") or []:
            title = course.get("title") or course.get("courseName") or "Unnamed class"
            key = json.dumps([str(course.get("courseID") or title), str(course.get("period") or "")],
                             separators=(",", ":"))
            entry = classes.setdefault(key, {"id": key, "name": title, "grades": {}, "details": {}})
            marks = course.get("marks") or []
            mark = next((m for m in marks if m.get("markName") == label), None)
            if mark is None and len(marks) == 1:
                mark = marks[0]
            if mark is not None:
                entry["grades"][index] = {
                    "grade": mark.get("calculatedScoreString"),
                    "score": mark.get("calculatedScoreRaw"),
                }
                entry["details"][index] = mark_details(mark)
    return {"periods": periods, "classes": list(classes.values())}


HISTORY_FILE = Path(__file__).resolve().parent / ".data" / "grade-history.json"


def record_history(data, account_key, path=HISTORY_FILE):
    """Save one observed grade per day, without credentials or assignments."""
    try:
        history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        day = datetime.now(timezone.utc).date().isoformat()
        account = history.setdefault(account_key, {})
        for course in data["classes"]:
            course_history = account.setdefault(course["id"], {})
            for period, grade in course["grades"].items():
                score = number(grade.get("score"))
                if score is None or str(grade.get("grade", "")).upper() == "N/A":
                    continue
                course_history.setdefault(period, {})[day] = score
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(history, separators=(",", ":")), encoding="utf-8")
        temporary.replace(path)
    except (OSError, ValueError, TypeError):
        return


def attach_history(data, account_key, path=HISTORY_FILE):
    try:
        account = json.loads(path.read_text(encoding="utf-8")).get(account_key, {})
    except (OSError, ValueError, TypeError):
        account = {}
    for course in data["classes"]:
        course["history"] = account.get(course["id"], {})
    return data
