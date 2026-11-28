"""Workflow 3 - Automated Stakeholder Reporting.

Project data -> metrics -> audience-specific reports -> HUMAN REVIEW GATE -> email distribution.
(Post tools: ChatGPT + Google Sheets + Gmail.)  Emails are written as .eml drafts and are
only produced once a named reviewer approves.
"""
from __future__ import annotations

from email.message import EmailMessage

from . import llm
from .common import DATA, OUT, bar, read_json, run_pipeline, to_date, write_json, write_text

AUDIENCE_RULES = {
    "executive": "Max ~150 words. Lead with overall RAG status and the single decision needed. Include budget and schedule numbers. No task-level detail.",
    "client": "Reassuring and factual. Milestones and deliverables only. Never mention internal budget, internal risks or individual names.",
    "team": "Practical. Who is doing what, what is blocked, what is due next. Task-level detail is welcome.",
}


def compute_metrics(d):
    t, b, s = d["tasks"], d["budget"], d["schedule"]
    overrun = round(100 * (b["forecast_at_completion"] - b["planned"]) / b["planned"], 1)
    variance = s["actual_pct"] - s["planned_pct"]
    if variance < -10 or overrun > 10:
        rag = "Red"
    elif variance < -3 or overrun > 3:
        rag = "Amber"
    else:
        rag = "Green"
    return {
        "progress_pct": round(100 * t["completed"] / t["total"]),
        "tasks_done": f"{t['completed']}/{t['total']}",
        "budget_used_pct": round(100 * b["spent"] / b["planned"]),
        "forecast_overrun_pct": overrun,
        "schedule_variance_pts": variance,
        "on_time_pct": d["on_time_delivery_pct"],
        "rag": rag,
    }


def _facts(d, m):
    return (f"Project {d['project']}, period {d['period']}. RAG {m['rag']}. Progress {m['progress_pct']}% "
            f"({m['tasks_done']} tasks). Budget used {m['budget_used_pct']}%, forecast {m['forecast_overrun_pct']:+}% vs plan. "
            f"Schedule {m['schedule_variance_pts']:+} pts vs plan. On-time delivery {m['on_time_pct']}%.")


def report_executive(d, m):
    top = d["risks"][0]
    L = [f"# Executive Update - {d['project']}", f"_{d['period']}_", "",
         f"**Status: {m['rag']}** - {m['progress_pct']}% complete, {m['schedule_variance_pts']:+} pts vs plan; "
         f"{m['budget_used_pct']}% of budget used (forecast {m['forecast_overrun_pct']:+}% at completion).", "",
         "**Headlines**"] + [f"- {x}" for x in d["accomplishments"][:3]]
    L += ["", f"**Top risk:** {top['title']} ({top['severity']}) - {top['mitigation']}.", "", "**Decision needed**"]
    L += [f"- {x}" for x in d["decisions_needed"]] or ["- None this week"]
    return "\n".join(L) + "\n"


def report_client(d, m):
    L = [f"# Project Update - {d['project']}", f"_{d['period']}_", "",
         f"We are **{m['progress_pct']}% complete** and delivering on {m['on_time_pct']}% of commitments on time.", "",
         "## Milestones", "", "| Milestone | Date | Status |", "|---|---|---|"]
    label = {"done": "✅ Complete", "at_risk": "⚠ Watching closely", "planned": "Planned"}
    L += [f"| {x['name']} | {x['date']} | {label.get(x['status'], x['status'])} |" for x in d["milestones"]]
    L += ["", "## Recently delivered"] + [f"- {x}" for x in d["accomplishments"]]
    L += ["", "## Coming up"] + [f"- {x}" for x in d["next_steps"]]
    return "\n".join(L) + "\n"


def report_team(d, m):
    L = [f"# Team Update - {d['project']}", f"_{d['period']}_", "", _facts(d, m), "", "## By person"]
    for p in d["team_focus"]:
        L += [f"**{p['owner']}**"] + [f"- {i}" for i in p["items"]]
    L += ["", "## Blockers"] + [f"- {x}" for x in d["blockers"]]
    L += ["", "## Next steps"] + [f"- {x}" for x in d["next_steps"]]
    return "\n".join(L) + "\n"


BUILDERS = {"executive": report_executive, "client": report_client, "team": report_team}


def build_reports(d, m):
    reports = {}
    for aud, fn in BUILDERS.items():
        base = fn(d, m)
        reports[aud] = llm.ai_text(
            f"You write {aud} project status reports. Rules: {AUDIENCE_RULES[aud]} Do not add facts that are not in the draft.",
            f"Rewrite this draft for the {aud} audience, keeping all numbers identical:\n\n{base}", base)
    return reports


def distribute(d, reports, review, outbox):
    sent, held = [], []
    for sh in d["stakeholders"]:
        if not review.get("approved"):
            held.append(sh["name"])
            continue
        msg = EmailMessage()
        msg["To"] = f"{sh['name']} <{sh['email']}>"
        msg["Subject"] = f"{d['project']} - {sh['audience'].title()} update ({d['period']})"
        msg.set_content(reports[sh["audience"]])
        write_text(outbox / f"{sh['audience']}_{sh['email']}.eml", msg.as_string())
        sent.append(sh["name"])
    return sent, held


def run(as_of=None, quiet=False, src=None, approve=None, out=OUT / "3_stakeholder_reporting"):
    state = {}

    def s_data(s):
        s["data"] = read_json(src or DATA / "project_status.json")

    def s_analysis(s):
        s["metrics"] = compute_metrics(s["data"])

    def s_reports(s):
        s["reports"] = build_reports(s["data"], s["metrics"])
        for aud, txt in s["reports"].items():
            write_text(out / "reports" / f"{aud}.md", txt)

    def s_review(s):  # the human-in-the-loop gate
        s["review"] = {"status": "approved" if approve else "pending_review", "approved": bool(approve), "approved_by": approve}
        write_json(out / "review.json", s["review"])

    def s_dist(s):
        s["sent"], s["held"] = distribute(s["data"], s["reports"], s["review"], out / "outbox")
        write_json(out / "metrics.json", s["metrics"])

    stages = [("Project data pulled", s_data), ("AI analysis (RAG, variance, forecast)", s_analysis),
              ("Audience-specific reports generated", s_reports), ("Review gate", s_review),
              ("Email distribution (.eml drafts)", s_dist)]
    run_pipeline("Automated Stakeholder Reporting", stages, state, quiet)
    if not quiet:
        m = state["metrics"]
        print(f"  RAG={m['rag']}  progress={m['progress_pct']}%  budget used={m['budget_used_pct']}%")
        print(f"  review: {state['review']['status']}  drafted for: {state['sent'] or 'none'}  held: {state['held'] or 'none'}")
    return state
