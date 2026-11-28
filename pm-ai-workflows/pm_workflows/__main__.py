"""CLI:  python -m pm_workflows <command> [--as-of YYYY-MM-DD]

Commands: meeting | health | report | scope | risk | accountability | kb | ask "question" | all
"""
from __future__ import annotations

import argparse
import sys
from datetime import date

from . import llm, w1_meeting, w2_health, w3_stakeholder, w4_scope_change, w5_risk, w6_accountability, w7_knowledge

DEMO_DATE = date(2026, 1, 20)  # the date the sample data was written for


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pm_workflows", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["meeting", "health", "report", "scope", "risk", "accountability", "kb", "ask", "all"])
    ap.add_argument("question", nargs="?", help="question for `ask`")
    ap.add_argument("--as-of", type=date.fromisoformat, default=DEMO_DATE, help="'today' for the run (default: sample-data date 2026-01-20)")
    ap.add_argument("--approve", metavar="NAME", help="report: name of the human reviewer approving distribution")
    a = ap.parse_args(argv)

    print(f"AI mode: {llm.mode()}   |   as-of: {a.as_of}")
    cmd = a.command
    if cmd in ("meeting", "all"): w1_meeting.run(a.as_of)
    if cmd in ("health", "all"): w2_health.run(a.as_of)
    if cmd in ("report", "all"): w3_stakeholder.run(a.as_of, approve=a.approve)
    if cmd in ("scope", "all"): w4_scope_change.run(a.as_of)
    if cmd in ("risk", "all"): w5_risk.run(a.as_of)
    if cmd in ("accountability", "all"): w6_accountability.run(a.as_of)
    if cmd in ("kb", "all"): w7_knowledge.run(a.as_of)
    if cmd == "ask":
        if not a.question:
            ap.error("ask needs a question")
        text, hits = w7_knowledge.ask(a.question)
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
