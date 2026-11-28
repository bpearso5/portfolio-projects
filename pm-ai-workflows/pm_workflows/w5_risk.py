"""Workflow 5 - Intelligent Risk Management.

Project updates -> risk identification -> probability & impact -> mitigation recommendations -> risk register.
(Post tools: ChatGPT + Google Sheets + Make.)  Register = CSV (a sheet); Make would run this on a schedule.
Re-running MERGES into the existing register so ids, first-seen dates and edited owners survive.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from . import llm
from .common import DATA, OUT, read_csv, run_pipeline, to_date, write_csv, write_text

# category -> (regex, base probability 1-5, base impact 1-5, suggested owner role, mitigations)
CATEGORIES = {
    "Resource Capacity Constraint": (r"\b(stretched|overallocated|over-allocated|capacity|understaffed|short[- ]staffed|on leave|attrition|resign\w*|bandwidth|burn ?out)\b", 3, 4, "Delivery Lead",
        ["Reallocate resources and adjust workload", "Approve a contractor or de-scope lowest-value items"]),
    "Third-party Delivery Delay": (r"\b(vendor|supplier|third[- ]party|contractor|sandbox|partner)\b", 3, 4, "Vendor Manager",
        ["Engage supplier and confirm revised timeline", "Agree an escalation contact and fallback option"]),
    "Scope Creep": (r"\b(new requirement|scope|change request|additional feature|new feature|nice[- ]to[- ]have)\b", 3, 3, "Product Owner",
        ["Reinforce scope control and change approval", "Run every request through impact analysis (Workflow 4)"]),
    "Budget Overrun": (r"\b(over budget|overrun|cost increase|overspend|burn rate|cloud spend)\b", 2, 4, "Finance Partner",
        ["Review budget and identify cost optimisation", "Re-forecast and agree a spending cap"]),
    "Technical Integration Issue": (r"\b(integration|api error|regression|compatib\w+|test failure|staging|latency|outage)\b", 3, 3, "Tech Lead",
        ["Run integration test and add contingency", "Add automated regression gate before release"]),
    "Schedule Slippage": (r"\b(slip\w*|behind schedule|delayed|missed (?:the )?deadline|late|pushed (?:out|back))\b", 3, 4, "Project Manager",
        ["Re-plan the critical path and protect the milestone", "Fast-track or parallelise blocked work"]),
    "Stakeholder Alignment": (r"\b(disagree\w*|unclear requirement|sign-off pending|no decision|awaiting approval|conflicting priorit\w+)\b", 2, 3, "Sponsor",
        ["Schedule a decision meeting with a named decider", "Document the decision and circulate it"]),
}
MITIGATING = re.compile(r"\b(resolved|mitigated|fixed|confirmed|signed|closed|unblocked|on track|completed|hired|approved|secured)\b", re.I)
WORSENING = re.compile(r"\b(again|still|another|second|repeated|expanding|escalat\w+)\b", re.I)
HIGH_STAKES = re.compile(r"\b(critical path|go/no-go|launch|go-live|customer|regulatory)\b", re.I)
FIELDS = ["id", "risk", "probability", "impact", "score", "severity", "status", "trend", "owner", "first_seen", "last_seen",
          "evidence_count", "mitigation", "latest_evidence"]


def severity(score):
    return "Critical" if score >= 20 else "High" if score >= 12 else "Medium" if score >= 6 else "Low"


def parse_updates(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        d, src, body = [p.strip() for p in line.split("|", 2)]
        out.append({"date": to_date(d), "source": src, "text": body})
    return sorted(out, key=lambda u: u["date"])


def identify(updates):
    """Tag each update with the risk categories it touches and whether it is bad news."""
    hits = {}
    for u in updates:
        for cat, (pat, *_rest) in CATEGORIES.items():
            if re.search(pat, u["text"], re.I):
                polarity = "mitigating" if MITIGATING.search(u["text"]) else "negative"
                hits.setdefault(cat, []).append({**u, "polarity": polarity})
    return hits


def assess(hits):
    risks = []
    for cat, ev in hits.items():
        _pat, bp, bi, role, mits = CATEGORIES[cat]
        neg = [e for e in ev if e["polarity"] == "negative"]
        if not neg:
            continue  # only good news seen -> nothing to register
        p = min(5, bp + (len(neg) - 1) + (1 if any(WORSENING.search(e["text"]) for e in neg) else 0))
        i = min(5, bi + (1 if any(HIGH_STAKES.search(e["text"]) for e in neg) else 0))
        score = p * i
        mitigated = ev[-1]["polarity"] == "mitigating"
        status = "Mitigated" if mitigated else "Active" if score >= 12 else "Monitoring"
        trend = "falling" if mitigated else "rising" if len(neg) >= 2 else "stable"
        risks.append({"risk": cat, "probability": p, "impact": i, "score": score, "severity": severity(score),
                      "status": status, "trend": trend, "owner": role, "first_seen": ev[0]["date"], "last_seen": ev[-1]["date"],
                      "evidence_count": len(neg), "mitigation": mits, "latest_evidence": ev[-1]["text"]})
    return sorted(risks, key=lambda r: -r["score"])


def merge_register(new, path):
    old = {r["risk"]: r for r in read_csv(path)} if Path(path).exists() else {}
    next_id = 1 + max([int(r["id"][1:]) for r in old.values()] + [0])
    for r in new:
        if r["risk"] in old:
            r["id"], r["first_seen"], r["owner"] = old[r["risk"]]["id"], old[r["risk"]]["first_seen"], old[r["risk"]]["owner"]
        else:
            r["id"] = f"R{next_id}"
            next_id += 1
    return new


def matrix(risks):
    cell = {(r["probability"], r["impact"]): [] for r in risks}
    for r in risks:
        cell[(r["probability"], r["impact"])].append(r["id"])
    rows = ["| P \\ I | 1 | 2 | 3 | 4 | 5 |", "|---|---|---|---|---|---|"]
    for p in range(5, 0, -1):
        rows.append(f"| **{p}** | " + " | ".join(", ".join(cell.get((p, i), [])) or "·" for i in range(1, 6)) + " |")
    return "\n".join(rows)


def render(risks, as_of):
    active = [r for r in risks if r["status"] != "Mitigated"]
    L = [f"# Risk Register - {as_of}", "", f"**{len(active)} open** · {sum(r['status']=='Mitigated' for r in risks)} mitigated · "
         f"{sum(r['severity'] in ('Critical','High') for r in active)} critical/high", "", "## Register", "",
         "| ID | Risk | P | I | Score | Severity | Status | Trend | Owner |", "|---|---|---|---|---|---|---|---|---|"]
    L += [f"| {r['id']} | {r['risk']} | {r['probability']} | {r['impact']} | {r['score']} | {r['severity']} | {r['status']} | {r['trend']} | {r['owner']} |" for r in risks]
    L += ["", "## Probability x Impact matrix", "", matrix(risks), "", "## Mitigation recommendations"]
    for r in risks:
        L += [f"", f"**{r['id']} {r['risk']}** ({r['severity']}, {r['status']})", f"_Evidence: {r['latest_evidence']}_"] + [f"- {m}" for m in r["mitigation"]]
    return "\n".join(L) + "\n"


def run(as_of=None, quiet=False, src=None, out=OUT / "5_risk_management"):
    as_of = as_of or date.today()
    state = {}
    reg = out / "risk_register.csv"

    def s_updates(s):
        s["updates"] = parse_updates(open(src or DATA / "project_updates.txt", encoding="utf-8").read())

    def s_identify(s):
        s["hits"] = identify(s["updates"])

    def s_assess(s):
        s["risks"] = assess(s["hits"])

    def s_mitigate(s):
        for r in s["risks"]:  # optionally let Claude tailor the generic mitigation list
            tailored = llm.ai_text("You are a risk manager. Return 2-3 short imperative mitigation actions, one per line, no numbering.",
                                   f"Risk: {r['risk']} (P{r['probability']} x I{r['impact']}). Evidence: {r['latest_evidence']}",
                                   "\n".join(r["mitigation"]), 200)
            r["mitigation"] = [x.strip("-• ").strip() for x in tailored.splitlines() if x.strip()]

    def s_register(s):
        s["risks"] = merge_register(s["risks"], reg)
        write_csv(reg, [{**r, "mitigation": " | ".join(r["mitigation"])} for r in s["risks"]], FIELDS)
        write_text(out / "risk_register.md", render(s["risks"], as_of))

    stages = [("Project updates ingested", s_updates), ("Risk identification", s_identify),
              ("Probability & impact assessment", s_assess), ("Mitigation recommendations", s_mitigate),
              ("Risk register updated (merge by risk)", s_register)]
    run_pipeline("Intelligent Risk Management", stages, state, quiet)
    if not quiet:
        top = state["risks"][0]
        print(f"  {len(state['risks'])} risks; top: {top['id']} {top['risk']} ({top['severity']}, score {top['score']}) -> {out}")
    return state
