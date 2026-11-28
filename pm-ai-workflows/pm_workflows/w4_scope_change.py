"""Workflow 4 - Scope Change Impact Analysis.

Change request -> impact analysis -> risk assessment -> recommendation -> approval record.
(Post tools: ChatGPT + Google Forms + Notion.)  Form responses = the change_request.json;
output is a Notion-ready page. The workflow RECOMMENDS; a human approver decides.
"""
from __future__ import annotations

from datetime import date

from . import llm
from .common import DATA, OUT, bar, read_json, run_pipeline, to_date, write_json, write_text

WEIGHTS = {"scope": 0.30, "budget": 0.30, "resources": 0.20, "timeline": 0.20}
SEVERITY_PER_PCT = 3          # every 1% of impact = 3 severity points (capped at 100)
CRITICAL_PATH_PENALTY = 5
BANDS = [(30, "Approve"), (70, "Approve with Conditions"), (85, "Defer - Re-baseline First"), (101, "Reject / Escalate to Sponsor")]


def impact(base, cr, as_of):
    remaining_days = max(1, (to_date(base["end_date"]) - as_of).days)
    pct = {
        "scope": 100 * cr["added_work_packages"] / base["work_packages"],
        "budget": 100 * cr["estimated_cost"] / base["budget"],
        "resources": 100 * cr["estimated_effort_days"] / base["remaining_effort_days"],
        "timeline": 100 * cr["estimated_delay_days"] / remaining_days,
    }
    scores = {k: min(100, round(v * SEVERITY_PER_PCT)) for k, v in pct.items()}
    overall = round(sum(scores[k] * w for k, w in WEIGHTS.items()) + (CRITICAL_PATH_PENALTY if cr["touches_critical_path"] else 0))
    overall = min(100, overall)
    return {"pct": {k: round(v, 1) for k, v in pct.items()}, "scores": scores, "overall": overall,
            "delay_days": cr["estimated_delay_days"], "remaining_days": remaining_days}


def level(score):
    return "High" if score >= 60 else "Medium" if score >= 35 else "Low"


def assess_risk(base, cr, imp):
    over_contingency = cr["estimated_cost"] - base["contingency_remaining"]
    s = imp["scores"]
    items = {
        "Delivery Risk": min(100, s["timeline"] + (20 if cr["touches_critical_path"] else 0)),
        "Cost Risk": min(100, s["budget"] + (15 if over_contingency > 0 else 0)),
        "Resource Risk": s["resources"],
        "Scope Risk": min(100, s["scope"] + 5 * len(cr["new_dependencies"])),
    }
    return {k: {"score": v, "level": level(v)} for k, v in items.items()}, over_contingency


def recommend(base, cr, imp, risks, over_contingency):
    decision = next(label for limit, label in BANDS if imp["overall"] < limit)
    cond = []
    if over_contingency > 0:
        cond.append(f"Secure additional funding of ${over_contingency:,} (cost ${cr['estimated_cost']:,} exceeds remaining contingency ${base['contingency_remaining']:,}) before work starts.")
    if cr["touches_critical_path"]:
        cond.append(f"Re-baseline the schedule (+{cr['estimated_delay_days']} days) and confirm the new go/no-go date with the sponsor.")
    if imp["pct"]["resources"] >= 15:
        cond.append("Name the extra capacity (contractor, or de-scope lower-value work); do not assume overtime.")
    if cr["new_dependencies"]:
        cond.append("Get written commitments for new dependencies: " + ", ".join(cr["new_dependencies"]) + ".")
    if imp["pct"]["scope"] >= 20:
        cond.append("Phase the delivery - ship an MVP slice first and defer the remainder.")
    if decision == "Approve":
        cond = []  # low-impact change: nothing to condition on
    return decision, cond


def render(base, cr, imp, risks, decision, cond, rationale):
    P, S = imp["pct"], imp["scores"]
    L = [f"# {cr['id']}: {cr['title']}", "",
         "| Property | Value |", "|---|---|", f"| Type | {cr['type']} |", f"| Requested by | {cr['requested_by']} |",
         f"| Date | {cr['date']} |", f"| Business value | {cr['business_value']} |", f"| Status | **Recommendation pending approval** |", "",
         "## Impact analysis", "", "| Dimension | Impact | Severity (0-100) | |", "|---|---|---|---|",
         f"| Scope | +{P['scope']}% work packages | {S['scope']} | `{bar(S['scope'], 10)}` |",
         f"| Budget | +{P['budget']}% (${cr['estimated_cost']:,}) | {S['budget']} | `{bar(S['budget'], 10)}` |",
         f"| Resources | +{P['resources']}% effort ({cr['estimated_effort_days']} days) | {S['resources']} | `{bar(S['resources'], 10)}` |",
         f"| Timeline | +{imp['delay_days']} days ({P['timeline']}% of remaining) | {S['timeline']} | `{bar(S['timeline'], 10)}` |", "",
         f"**Overall impact score: {imp['overall']}/100**", "", "## Risk assessment", "", "| Risk | Score | Level |", "|---|---|---|"]
    L += [f"| {k} | {v['score']} | {v['level']} |" for k, v in risks.items()]
    L += ["", f"## Recommendation: {decision}", "", rationale, "", "**Conditions**"] + ([f"- [ ] {c}" for c in cond] or ["- None"])
    L += ["", "## Approval", "", "- Approver: ________  Decision: ☐ Approve ☐ Approve with conditions ☐ Reject ☐ Defer", "- Date: ________"]
    return "\n".join(L) + "\n"


def run(as_of=None, quiet=False, base_src=None, cr_src=None, out=OUT / "4_scope_change"):
    state = {}
    base_p, cr_p = base_src or DATA / "baseline.json", cr_src or DATA / "change_request.json"

    def s_cr(s):
        s["base"], s["cr"] = read_json(base_p), read_json(cr_p)
        s["as_of"] = as_of or to_date(s["base"]["as_of"])

    def s_imp(s):
        s["impact"] = impact(s["base"], s["cr"], s["as_of"])

    def s_risk(s):
        s["risks"], s["over"] = assess_risk(s["base"], s["cr"], s["impact"])

    def s_rec(s):
        s["decision"], s["conditions"] = recommend(s["base"], s["cr"], s["impact"], s["risks"], s["over"])
        fallback = (f"Overall impact is {s['impact']['overall']}/100 ({level(s['impact']['overall'])}). "
                    f"The request adds {s['impact']['pct']['scope']}% scope, {s['impact']['pct']['budget']}% cost and "
                    f"{s['impact']['delay_days']} days. Highest risk: {max(s['risks'], key=lambda k: s['risks'][k]['score'])}. "
                    f"Recommended path: {s['decision']}.")
        s["rationale"] = llm.ai_text("You are a PMO analyst justifying a change-request recommendation in <=4 sentences. Use only the numbers given.",
                                     f"Request: {s['cr']}\nImpact: {s['impact']}\nRisks: {s['risks']}\nDecision: {s['decision']}", fallback, 350)

    def s_approval(s):
        write_text(out / f"{s['cr']['id']}_analysis.md", render(s["base"], s["cr"], s["impact"], s["risks"], s["decision"], s["conditions"], s["rationale"]))
        write_json(out / f"{s['cr']['id']}_analysis.json", {k: s[k] for k in ("impact", "risks", "decision", "conditions")})

    stages = [("Change request received (form response)", s_cr), ("Impact analysis (scope/budget/resources/timeline)", s_imp),
              ("Risk assessment", s_risk), ("Recommendation generated", s_rec), ("Approval record written (human decides)", s_approval)]
    run_pipeline("Scope Change Impact Analysis", stages, state, quiet)
    if not quiet:
        print(f"  impact {state['impact']['overall']}/100 -> {state['decision']}  ({len(state['conditions'])} conditions) -> {out}")
    return state
