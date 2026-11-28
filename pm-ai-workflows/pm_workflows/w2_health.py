"""Workflow 2 - Automated Project Health Monitoring.

Project tracker -> analysis -> risk detection -> daily health report.
(Post tools: ChatGPT + Google Sheets + Asana.)  Tracker = CSV export of a sheet.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from . import llm
from .common import DATA, OUT, bar, read_csv, run_pipeline, to_date, write_json, write_text

SOON_DAYS = 3          # "due soon and not started" window
CAPACITY_OPEN = 3      # open tasks that make an owner a capacity bottleneck
DEP_FANOUT = 2         # downstream tasks that make a late task a dependency bottleneck


def downstream(task_id, dependents, seen=None):
    seen = seen if seen is not None else set()
    for d in dependents.get(task_id, ()):
        if d not in seen:
            seen.add(d)
            downstream(d, dependents, seen)
    return seen


def analyse(rows, as_of):
    tasks = []
    for r in rows:
        t = dict(r)
        t["due"] = to_date(r["due"])
        t["open"] = r["status"] != "done"
        t["overdue_days"] = (as_of - t["due"]).days if t["open"] and t["due"] < as_of else 0
        tasks.append(t)

    dependents = defaultdict(set)
    for t in tasks:
        if t["blocked_by"]:
            dependents[t["blocked_by"]].add(t["id"])

    projects = {}
    for name in dict.fromkeys(t["project"] for t in tasks):
        ts = [t for t in tasks if t["project"] == name]
        done = sum(not t["open"] for t in ts)
        overdue = [t for t in ts if t["overdue_days"] > 0]
        blocked = [t for t in ts if t["status"] == "blocked"]
        soon = [t for t in ts if t["status"] == "todo" and 0 <= (t["due"] - as_of).days <= SOON_DAYS]
        score = 2 * len(overdue) + len(blocked) + len(soon)
        health = "Off Track" if (len(overdue) >= 3 or score >= 6) else "At Risk" if score >= 1 else "On Track"
        nxt = min((t["due"] for t in ts if t["open"] and t["due"] >= as_of), default=None)
        alerts = []
        if overdue: alerts.append(f"Overdue ({len(overdue)})")
        if blocked: alerts.append(f"Blocked ({len(blocked)})")
        if soon: alerts.append(f"Due soon, not started ({len(soon)})")
        projects[name] = {
            "project": name, "health": health, "score": score, "done": done, "total": len(ts),
            "progress": round(100 * done / len(ts)), "overdue": len(overdue), "blocked": len(blocked),
            "next_due": nxt, "alerts": alerts,
        }

    bottlenecks = []
    for t in tasks:  # dependency bottlenecks
        n = len(downstream(t["id"], dependents))
        if t["open"] and n >= DEP_FANOUT and (t["overdue_days"] > 0 or t["status"] == "blocked"):
            bottlenecks.append({"type": "dependency", "ref": t["id"], "detail":
                f"{t['id']} '{t['task']}' ({t['project']}) is {t['overdue_days']}d overdue and blocks {n} downstream tasks"})
    by_owner = defaultdict(list)
    for t in tasks:
        if t["open"]:
            by_owner[t["owner"]].append(t)
    for owner, ts in sorted(by_owner.items()):  # capacity bottlenecks
        late = sum(1 for t in ts if t["overdue_days"] > 0 or t["status"] == "blocked")
        if len(ts) >= CAPACITY_OPEN and late:
            bottlenecks.append({"type": "capacity", "ref": owner, "detail":
                f"{owner} holds {len(ts)} open tasks across {len({t['project'] for t in ts})} project(s), {late} late/blocked"})

    counts = {h: sum(p["health"] == h for p in projects.values()) for h in ("On Track", "At Risk", "Off Track")}
    overdue_tasks = sorted((t for t in tasks if t["overdue_days"] > 0), key=lambda t: -t["overdue_days"])
    done_all = sum(not t["open"] for t in tasks)
    return {"as_of": as_of, "projects": list(projects.values()), "counts": counts, "bottlenecks": bottlenecks,
            "overdue_tasks": overdue_tasks, "progress": round(100 * done_all / len(tasks)), "total_tasks": len(tasks)}


def render(a):
    c = a["counts"]
    attention = [p for p in a["projects"] if p["health"] == "Off Track"]
    fallback = (f"{c['On Track']} project(s) on track, {c['At Risk']} at risk and {c['Off Track']} off track; "
                f"overall progress is {a['progress']}% with {len(a['overdue_tasks'])} overdue tasks and "
                f"{len(a['bottlenecks'])} bottleneck(s). "
                + (f"Immediate attention: {', '.join(p['project'] for p in attention)}." if attention else "No project needs escalation today."))
    facts = "\n".join(f"- {p['project']}: {p['health']}, {p['progress']}% done, alerts {p['alerts']}" for p in a["projects"])
    summary = llm.ai_text("You are a PMO analyst writing a 2-3 sentence daily project health summary. Use only the facts given.",
                          f"Facts:\n{facts}\nBottlenecks: {[b['detail'] for b in a['bottlenecks']]}", fallback, 300)
    icon = {"On Track": "🟢", "At Risk": "🟡", "Off Track": "🔴"}
    L = [f"# Daily Project Health Report - {a['as_of']}", "", f"**Overall progress:** {a['progress']}% `{bar(a['progress'])}`",
         f"**Projects:** 🟢 {c['On Track']} on track · 🟡 {c['At Risk']} at risk · 🔴 {c['Off Track']} off track", "",
         "## Summary", summary, "", "## Project tracker", "",
         "| Project | Health | Progress | Done | Overdue | Blocked | Next due | Alerts |", "|---|---|---|---|---|---|---|---|"]
    for p in a["projects"]:
        L.append(f"| {p['project']} | {icon[p['health']]} {p['health']} | {p['progress']}% | {p['done']}/{p['total']} | "
                 f"{p['overdue']} | {p['blocked']} | {p['next_due'] or '-'} | {', '.join(p['alerts']) or '-'} |")
    L += ["", "## Needs immediate attention"] + ([f"- **{p['project']}** - {', '.join(p['alerts'])}" for p in attention] or ["- None"])
    L += ["", "## Bottlenecks"] + ([f"- ({b['type']}) {b['detail']}" for b in a["bottlenecks"]] or ["- None detected"])
    L += ["", "## Overdue tasks", "", "| Task | Project | Owner | Due | Days late |", "|---|---|---|---|---|"]
    L += [f"| {t['id']} {t['task']} | {t['project']} | {t['owner']} | {t['due']} | {t['overdue_days']} |" for t in a["overdue_tasks"]]
    return "\n".join(L) + "\n"


def run(as_of=None, quiet=False, src=None, out=OUT / "2_project_health"):
    as_of = as_of or date.today()
    state = {}
    stages = [
        ("Project tracker loaded", lambda s: s.update(rows=read_csv(src or DATA / "tracker.csv"))),
        ("AI analysis (progress, overdue, blocked)", lambda s: s.update(analysis=analyse(s["rows"], as_of))),
        ("Risk detection (health + bottlenecks)", lambda s: s["analysis"]),   # computed inside analyse(); kept as a visible stage
        ("Daily project health report written", lambda s: (
            write_text(out / "health_report.md", render(s["analysis"])),
            write_json(out / "health.json", s["analysis"]))),
    ]
    run_pipeline("Automated Project Health Monitoring", stages, state, quiet)
    if not quiet:
        c = state["analysis"]["counts"]
        print(f"  {c['On Track']} on track / {c['At Risk']} at risk / {c['Off Track']} off track -> {out}")
    return state
