"""Workflow 1 - Meeting-to-Execution.

Transcript -> extraction -> action items -> task cards -> follow-up email draft.
(Post tools: Fireflies + ChatGPT + Trello.)  The email is only ever *drafted*.
"""
from __future__ import annotations

import re
from email.message import EmailMessage

from . import llm
from .common import (DATA, OUT, find_date, read_json, run_pipeline, to_date,
                     write_json, write_text)

LINE = re.compile(r"^\[(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\]\s+(?P<speaker>[^:]{1,40}):\s*(?P<text>.+)$")

ACTION_PREFIX = re.compile(r"^(?:action(?:\s+item)?|todo)\s*[:\-]\s*(?:(?P<name>[A-Z][a-z]+)\s*[:\-]\s*)?(?P<task>.+)", re.I)
ASSIGN = re.compile(r"^(?P<name>[A-Z][a-z]+),?\s+(?:(?:can|could|will|would)\s+you|please)\s+(?P<task>.+)")
SELF = re.compile(r"\b(?:I'll|I will|I can|I'm going to|I am going to|I'm gonna|let me)\s+(?P<task>.+)", re.I)
NAMED = re.compile(r"^(?P<name>[A-Z][a-z]+)\s+(?:will|to)\s+(?P<task>.+)")
DECISION = re.compile(r"\b(we decided|we agreed|decision:|let's go with|we're going with|agreed to)\b", re.I)
URGENT = re.compile(r"\b(urgent|asap|critical|blocker|immediately)\b", re.I)


# ----------------------------- stage 1: transcript ------------------------- #
def parse_transcript(text):
    meta = {"title": "Meeting", "date": None, "attendees": []}
    utterances = []
    for raw in text.replace("’", "'").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = LINE.match(line)
        if m:
            utterances.append(m.groupdict())
        elif line.lower().startswith("meeting:"):
            meta["title"] = line.split(":", 1)[1].strip()
        elif line.lower().startswith("date:"):
            meta["date"] = to_date(line.split(":", 1)[1])
        elif line.lower().startswith("attendees:"):
            meta["attendees"] = re.findall(r"[A-Z][a-z]+", re.sub(r"\(.*?\)", "", line.split(":", 1)[1]))
    if not meta["attendees"]:
        meta["attendees"] = sorted({u["speaker"] for u in utterances})
    return meta, utterances


# ----------------------------- stage 2: extraction ------------------------- #
def clean_task(task, ref):
    """Strip the deadline phrase out of the wording; return (title, due)."""
    due = None
    hit = find_date(task, ref)
    if hit:
        due, (start, end) = hit
        head = re.sub(r"\b(?:by|on|until|due(?:\s+on)?)\s+(?:the\s+)?$", "", task[:start], flags=re.I)
        task = head + task[end:]
    task = re.sub(r"\s+", " ", task).strip(" .,;?!")
    task = re.sub(r"\s+(?:too|as well|please)$", "", task, flags=re.I).strip(" .,;?!")
    return (task[:1].upper() + task[1:]) if task else task, due


def extract(utterances, attendees, ref):
    """Rule-based extraction of decisions and commitments."""
    decisions, actions = [], []
    for u in utterances:
        urgent = bool(URGENT.search(u["text"]))
        for sent in re.split(r"(?<=[.!?])\s+", u["text"]):
            sent = sent.strip()
            if DECISION.search(sent):
                decisions.append({"ts": u["ts"], "speaker": u["speaker"], "text": sent.rstrip(".")})
                continue
            owner = task = None
            if (m := ACTION_PREFIX.match(sent)):
                owner, task = m.group("name") or u["speaker"], m.group("task")
            elif (m := ASSIGN.match(sent)) and m.group("name") in attendees:
                owner, task = m.group("name"), m.group("task")
            elif (m := NAMED.match(sent)) and m.group("name") in attendees:
                owner, task = m.group("name"), m.group("task")
            elif (m := SELF.search(sent)):
                owner, task = u["speaker"], m.group("task")
            if not task:
                continue
            title, due = clean_task(task, ref)
            if len(title.split()) < 2:
                continue
            soon = due is not None and (due - ref).days <= 3
            actions.append({
                "title": title, "owner": owner, "due": due,
                "priority": "High" if urgent or soon else "Medium",
                "source": f"[{u['ts']}] {u['speaker']}: {sent}",
            })
    return decisions, actions


# ----------------------------- stage 4/5: cards + email -------------------- #
def make_cards(actions):
    cards = []
    for i, a in enumerate(actions, 1):
        cards.append({
            "id": f"T-{i:03d}", "name": a["title"], "list": "To Do", "owner": a["owner"],
            "due": a["due"].isoformat() if a["due"] else None, "priority": a["priority"],
            "desc": f"Source: {a['source']}" + ("" if a["due"] else "\n⚠ No deadline stated - confirm one."),
        })
    return cards


def draft_email(meta, decisions, cards, contacts):
    owners = sorted({c["owner"] for c in cards})
    lines = [f"Hi all,", "", f"Thanks for joining {meta['title']} on {meta['date']}. Recap below.", ""]
    if decisions:
        lines += ["**Decisions**"] + [f"- {d['text']} (at {d['ts']})" for d in decisions] + [""]
    lines += ["**Action items**", "", "| Owner | Task | Due |", "|---|---|---|"]
    for c in sorted(cards, key=lambda c: (c["owner"], c["due"] or "9999")):
        lines.append(f"| {c['owner']} | {c['name']} | {c['due'] or '**TBC**'} |")
    missing = [c for c in cards if not c["due"]]
    lines += [""]
    if missing:
        lines.append(f"Owners of items marked TBC: please reply with a date ({', '.join(sorted({c['owner'] for c in missing}))}).")
    lines += ["If anything here is wrong, reply to this email and I'll correct the board.", "", "Thanks,", "Dana"]
    body = "\n".join(lines)
    subject = f"Follow-up: {meta['title']} - decisions & action items ({meta['date']})"
    to = [contacts.get(n, f"{n.lower()}@example.com") for n in sorted(set(meta["attendees"]) | set(owners))]
    return subject, to, body


# ----------------------------- orchestration ------------------------------- #
def run(as_of=None, quiet=False, src=None, out=OUT / "1_meeting_to_execution"):
    contacts = read_json(DATA / "contacts.json")
    state = {"src": src or DATA / "meeting_transcript.txt"}

    def s_transcript(s):
        s["meta"], s["utterances"] = parse_transcript(open(s["src"], encoding="utf-8").read())

    def s_extract(s):
        ref = s["meta"]["date"]
        s["decisions"], s["actions"] = extract(s["utterances"], s["meta"]["attendees"], ref)

    def s_items(s):
        s["actions"].sort(key=lambda a: (a["due"] is None, a["due"]))

    def s_tasks(s):
        s["cards"] = make_cards(s["actions"])
        board = {"name": s["meta"]["title"], "lists": ["To Do", "In Progress", "Review", "Done"], "cards": s["cards"]}
        write_json(out / "board.json", board)
        md = [f"# Board: {s['meta']['title']}", ""]
        for lst in board["lists"]:
            md.append(f"## {lst}")
            md += [f"- **{c['id']}** {c['name']} - {c['owner']}, due {c['due'] or 'TBC'} ({c['priority']})"
                   for c in s["cards"] if c["list"] == lst] or ["_empty_"]
            md.append("")
        write_text(out / "board.md", "\n".join(md))

    def s_followup(s):
        subject, to, body = draft_email(s["meta"], s["decisions"], s["cards"], contacts)
        polished = llm.ai_text(
            "You are a project manager writing a concise, friendly meeting follow-up email. "
            "Keep every owner, task and date exactly as given; do not invent items.",
            f"Polish this draft (keep the table):\n\n{body}", body)
        write_text(out / "followup_email.md", f"**To:** {', '.join(to)}\n**Subject:** {subject}\n\n{polished}\n")
        msg = EmailMessage()
        msg["To"], msg["Subject"] = ", ".join(to), subject
        msg.set_content(polished)
        write_text(out / "followup_email.eml", msg.as_string())  # a DRAFT file - nothing is sent
        s["email"] = {"subject": subject, "to": to, "body": polished}

    stages = [("Meeting transcript parsed", s_transcript), ("AI extraction (decisions + commitments)", s_extract),
              ("Action items normalised & sorted", s_items), ("Task creation (Trello-style board)", s_tasks),
              ("Follow-up email drafted (not sent)", s_followup)]
    run_pipeline("Meeting-to-Execution Workflow", stages, state, quiet)
    if not quiet:
        print(f"  {len(state['cards'])} tasks, {len(state['decisions'])} decisions -> {out}")
    return state
