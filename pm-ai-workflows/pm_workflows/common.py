"""Shared helpers: pipeline runner, file IO and natural-language date parsing."""
from __future__ import annotations

import calendar
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "output"


# --------------------------------------------------------------------------- #
# Pipeline runner - every workflow is "stage -> stage -> stage" over a state dict
# --------------------------------------------------------------------------- #
def run_pipeline(title, stages, state, quiet=False):
    """Run [(label, fn), ...] in order. Each fn mutates and reads `state`."""
    if not quiet:
        print(f"\n== {title} ==")
    for i, (label, fn) in enumerate(stages, 1):
        fn(state)
        if not quiet:
            print(f"  [{i}/{len(stages)}] ✓ {label}")
    return state


# --------------------------------------------------------------------------- #
# File helpers
# --------------------------------------------------------------------------- #
def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_json(path, obj):
    return write_text(path, json.dumps(obj, indent=2, default=str) + "\n")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path, rows, fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return path


def to_date(value):
    """ISO string / date -> date. Empty -> None."""
    if not value:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def bar(pct, width=20):
    pct = max(0, min(100, pct))
    filled = round(width * pct / 100)
    return "█" * filled + "░" * (width - filled)


# --------------------------------------------------------------------------- #
# Natural-language date finder ("by Friday", "Jan 24", "next Tuesday", ...)
# --------------------------------------------------------------------------- #
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_WD = "|".join(WEEKDAYS)
_MON = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
# Order matters: at the same start position the first alternative wins,
# and "next tuesday" must beat plain "tuesday".
_DATE_RE = re.compile(
    rf"""
      (?P<iso>\d{{4}}-\d{{2}}-\d{{2}})
    | (?P<md>\b(?P<mon>{_MON})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b)
    | (?P<nextwd>\bnext\s+(?P<nwd>{_WD})\b)
    | (?P<wd>\b(?:this\s+)?(?P<wday>{_WD})\b)
    | (?P<tom>\btomorrow\b)
    | (?P<eow>\bend\s+of\s+(?:the\s+)?week\b)
    | (?P<eom>\bend\s+of\s+(?:the\s+)?month\b)
    | (?P<nw>\bnext\s+week\b)
    | (?P<indays>\bin\s+(?P<n>\d+)\s+days?\b)
    """,
    re.I | re.X,
)


def _monday(d):
    return d - timedelta(days=d.weekday())


def find_date(text, ref):
    """Find the first date expression in `text`, resolved relative to `ref`.

    Returns (date, (start, end)) or None. The span lets callers strip the
    deadline phrase out of the task wording.
    """
    m = _DATE_RE.search(text)
    if not m:
        return None
    span = m.span()
    if m.group("iso"):
        return date.fromisoformat(m.group("iso")), span
    if m.group("md"):
        month = MONTHS[m.group("mon").lower()[:3]]
        day = int(m.group("day"))
        try:
            d = date(ref.year, month, day)
        except ValueError:
            return None
        if d < ref - timedelta(days=30):  # "Jan 5" said in December means next year
            d = date(ref.year + 1, month, day)
        return d, span
    if m.group("nextwd"):
        idx = WEEKDAYS.index(m.group("nwd").lower())
        return _monday(ref) + timedelta(days=7 + idx), span
    if m.group("wd"):
        idx = WEEKDAYS.index(m.group("wday").lower())
        delta = (idx - ref.weekday()) % 7 or 7
        return ref + timedelta(days=delta), span
    if m.group("tom"):
        return ref + timedelta(days=1), span
    if m.group("eow"):
        return (ref + timedelta(days=4 - ref.weekday()) if ref.weekday() <= 4 else ref), span
    if m.group("eom"):
        return date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1]), span
    if m.group("nw"):
        return _monday(ref) + timedelta(days=7 + 4), span
    if m.group("indays"):
        return ref + timedelta(days=int(m.group("n"))), span
    return None
