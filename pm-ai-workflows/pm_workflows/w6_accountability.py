"""Workflow 6 - Team Accountability & Follow-up.

Task tracker -> deadline monitoring -> automated reminders -> escalation -> accountability report.
(Post tools: ChatGPT + Slack + ClickUp.)  Messages are produced as Slack-API-shaped payloads in a
DRY-RUN outbox; wire the last step to chat.postMessage (see README) to go live.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from . import llm
from .common import DATA, OUT, read_csv, run_pipeline, to_date, write_json, write_text

REMIND_DAYS = 2          # friendly heads-up this many days before the due date
ESCALATE_OVERDUE = 3     # days late before the manager is looped in
ESCALATE_BLOCKED = 2     # days blocked before the manager is looped in


def classify(c, as_of):
    """Return the follow-up action for one open commitment (or None)."""
    due = to_date(c["due"])
    late = (as_of - due).days
    blocked_for = (as_of - to_date(c["blocked_since"])).days if c["status"] == "blocked" and c["blocked_since"] else 0
    if late >= ESCALATE_OVERDUE:
        return "escalate", f"{late} days overdue"
    if blocked_for >= ESCALATE_BLOCKED:
        return "escalate", f"blocked for {blocked_for} days"
    if late >= 1:
        return "nudge", f"{late} day(s) overdue"
    if late == 0:
        return "due_today", "due today"
    if -late <= REMIND_DAYS:
        return "reminder", f"due in {-late} day(s)"
    return None


def wording(kind, c, why):
    t = c["task"]
    base = {
        "reminder": f"Hi {c['owner']} 👋 quick heads-up: *{t}* is {why} ({c['due']}). Anything blocking you?",
        "due_today": f"Hi {c['owner']}, *{t}* is due today. Can you confirm it will land, or tell me what's in the way?",
        "nudge": f"Hi {c['owner']}, *{t}* is {why} (was due {c['due']}). Can you share a new date or a blocker?",
        "escalate": f"{c['manager']}: *{t}* ({c['owner']}) is {why} and still open - needs your help to unblock or re-prioritise.",
    }[kind]
    return llm.ai_text("You write short, kind, direct Slack reminders. Keep task name, owner and dates exactly; max 2 sentences.", base, base, 120)


def monitor(rows, as_of):
    actions = []
    for c in rows:
        if c["status"] == "done":
            continue
        res = classify(c, as_of)
        if not res:
            continue
        kind, why = res
        to = c["manager"] if kind == "escalate" else c["owner"]
        handle = next((r["slack"] for r in rows if r["owner"] == to), f"@{to.lower()}")
        actions.append({"id": c["id"], "kind": kind, "why": why, "task": c["task"], "owner": c["owner"],
                        "payload": {"channel": handle, "text": wording(kind, c, why)}})
    order = {"escalate": 0, "nudge": 1, "due_today": 2, "reminder": 3}
    return sorted(actions, key=lambda a: order[a["kind"]])


def report(rows, as_of, actions):
    done = [c for c in rows if c["status"] == "done"]
    on_time = [c for c in done if to_date(c["completed"]) <= to_date(c["due"])]
    open_ = [c for c in rows if c["status"] != "done"]
    overdue = [c for c in open_ if to_date(c["due"]) < as_of]
    per = defaultdict(lambda: {"done": 0, "on_time": 0, "open": 0, "overdue": 0})
    for c in rows:
        p = per[c["owner"]]
        if c["status"] == "done":
            p["done"] += 1
            p["on_time"] += to_date(c["completed"]) <= to_date(c["due"])
        else:
            p["open"] += 1
            p["overdue"] += to_date(c["due"]) < as_of
    pct = lambda a, b: round(100 * a / b) if b else None
    return {
        "as_of": as_of, "commitments": len(rows), "completed": len(done), "open": len(open_), "overdue": len(overdue),
        "on_time_rate": pct(len(on_time), len(done)), "completion_rate": pct(len(done), len(rows)),
        "reminders": sum(a["kind"] in ("reminder", "due_today", "nudge") for a in actions),
        "escalations": sum(a["kind"] == "escalate" for a in actions),
        "by_owner": {o: {**v, "on_time_rate": pct(v["on_time"], v["done"])} for o, v in sorted(per.items())},
    }


def render(r, actions):
    na = lambda v: "n/a" if v is None else f"{v}%"
    L = [f"# Accountability Report - {r['as_of']}", "",
         f"| Commitments | Completed | Open | Overdue | On-time rate | Reminders sent | Escalations |", "|---|---|---|---|---|---|---|",
         f"| {r['commitments']} | {r['completed']} ({na(r['completion_rate'])}) | {r['open']} | {r['overdue']} | {na(r['on_time_rate'])} | {r['reminders']} | {r['escalations']} |",
         "", "## By owner", "", "| Owner | Done | On-time | Open | Overdue |", "|---|---|---|---|---|"]
    L += [f"| {o} | {v['done']} | {na(v['on_time_rate'])} | {v['open']} | {v['overdue']} |" for o, v in r["by_owner"].items()]
    L += ["", "## Follow-up actions queued", "", "| Action | Task | Owner | Why | Sent to |", "|---|---|---|---|---|"]
    L += [f"| {a['kind']} | {a['id']} {a['task']} | {a['owner']} | {a['why']} | {a['payload']['channel']} |" for a in actions]
    return "\n".join(L) + "\n"


def run(as_of=None, quiet=False, src=None, out=OUT / "6_team_accountability"):
    as_of = as_of or date.today()
    state = {}
    stages = [
        ("Task tracker loaded", lambda s: s.update(rows=read_csv(src or DATA / "commitments.csv"))),
        ("Deadline monitoring + automated reminders + escalation rules", lambda s: s.update(actions=monitor(s["rows"], as_of))),
        ("Slack outbox written (dry run - nothing posted)", lambda s: write_json(out / "slack_outbox.json", [a["payload"] | {"kind": a["kind"], "task_id": a["id"]} for a in s["actions"]])),
        ("Accountability report generated", lambda s: (s.update(report=report(s["rows"], as_of, s["actions"])),
                                                       write_text(out / "accountability_report.md", render(s["report"], s["actions"])),
                                                       write_json(out / "accountability.json", s["report"]))),
    ]
    run_pipeline("Team Accountability & Follow-up", stages, state, quiet)
    if not quiet:
        r = state["report"]
        print(f"  {r['reminders']} reminders, {r['escalations']} escalations, on-time rate {r['on_time_rate']}% -> {out}")
    return state
