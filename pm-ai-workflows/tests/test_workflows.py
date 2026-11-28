"""Behavioural tests. Run: python -m pytest -q   (or: python -m unittest discover tests)

All tests are offline/deterministic - ANTHROPIC_API_KEY is removed so the heuristic path is exercised.
"""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("ANTHROPIC_API_KEY", None)

from pm_workflows import (w1_meeting, w2_health, w3_stakeholder, w4_scope_change, w5_risk,  # noqa: E402
                          w6_accountability, w7_knowledge)
from pm_workflows.common import find_date  # noqa: E402

AS_OF = date(2026, 1, 20)  # a Tuesday


def tmp():
    return Path(tempfile.mkdtemp())


class DateParsing(unittest.TestCase):
    def test_expressions(self):
        cases = {
            "by Friday": date(2026, 1, 23), "by next Tuesday": date(2026, 1, 27), "due Jan 24": date(2026, 1, 24),
            "January 27th": date(2026, 1, 27), "tomorrow": date(2026, 1, 21), "end of the week": date(2026, 1, 23),
            "in 3 days": date(2026, 1, 23), "2026-02-03": date(2026, 2, 3), "end of month": date(2026, 1, 31),
        }
        for text, want in cases.items():
            with self.subTest(text):
                self.assertEqual(find_date(text, AS_OF)[0], want)

    def test_no_false_positive_on_decided(self):
        self.assertIsNone(find_date("we decided 5 things", AS_OF))


class Meeting(unittest.TestCase):
    def test_extraction(self):
        s = w1_meeting.run(quiet=True, out=tmp())
        got = {(c["owner"], c["due"]) for c in s["cards"]}
        self.assertIn(("Priya", "2026-01-23"), got)      # "by Friday"
        self.assertIn(("Marcus", "2026-01-24"), got)     # "I'll ... by Jan 24"
        self.assertIn(("Lena", "2026-01-27"), got)       # "Let me ... by next Tuesday"
        self.assertEqual(len(s["decisions"]), 2)
        urgent = next(c for c in s["cards"] if "monitoring" in c["name"])
        self.assertEqual(urgent["priority"], "High")
        self.assertFalse(any(c["name"].endswith("?") for c in s["cards"]))

    def test_missing_deadline_flagged_and_email_not_sent(self):
        out = tmp()
        s = w1_meeting.run(quiet=True, out=out)
        self.assertTrue(any(c["due"] is None for c in s["cards"]))
        self.assertIn("TBC", s["email"]["body"])
        self.assertTrue((out / "followup_email.eml").exists())  # a draft file, not a send


class Health(unittest.TestCase):
    def test_classification(self):
        a = w2_health.run(AS_OF, quiet=True, out=tmp())["analysis"]
        health = {p["project"]: p["health"] for p in a["projects"]}
        self.assertEqual(health["Website Redesign"], "On Track")
        self.assertEqual(health["CRM Integration"], "Off Track")
        self.assertEqual(health["Mobile App Launch"], "At Risk")
        self.assertTrue(any(b["ref"] == "C2" for b in a["bottlenecks"]))  # blocks C3, C5, C6
        self.assertEqual(len(a["overdue_tasks"]), 5)


class Stakeholder(unittest.TestCase):
    def test_review_gate(self):
        held = w3_stakeholder.run(quiet=True, out=tmp())
        self.assertEqual(held["sent"], [])
        out = tmp()
        ok = w3_stakeholder.run(quiet=True, approve="Dana", out=out)
        self.assertEqual(len(ok["sent"]), 3)
        self.assertEqual(len(list((out / "outbox").glob("*.eml"))), 3)

    def test_client_report_hides_internal_info(self):
        r = w3_stakeholder.run(quiet=True, out=tmp())["reports"]["client"]
        for secret in ("budget", "Marcus", "contractor"):
            self.assertNotIn(secret, r)
        self.assertEqual(w3_stakeholder.run(quiet=True, out=tmp())["metrics"]["rag"], "Amber")


class ScopeChange(unittest.TestCase):
    def test_sample_cr(self):
        s = w4_scope_change.run(AS_OF, quiet=True, out=tmp())
        self.assertEqual(s["impact"]["pct"]["scope"], 25.0)
        self.assertEqual(s["impact"]["pct"]["budget"], 18.0)
        self.assertEqual(s["decision"], "Approve with Conditions")
        self.assertTrue(any("$25,000" in c for c in s["conditions"]))  # 45k cost - 20k contingency

    def test_small_change_approved(self):
        base = {"work_packages": 40, "budget": 250000, "contingency_remaining": 20000, "remaining_effort_days": 150, "end_date": "2026-03-31"}
        cr = {"added_work_packages": 1, "estimated_cost": 2000, "estimated_effort_days": 2, "estimated_delay_days": 0,
              "touches_critical_path": False, "new_dependencies": []}
        imp = w4_scope_change.impact(base, cr, AS_OF)
        risks, over = w4_scope_change.assess_risk(base, cr, imp)
        decision, cond = w4_scope_change.recommend(base, cr, imp, risks, over)
        self.assertEqual((decision, cond), ("Approve", []))


class Risk(unittest.TestCase):
    def test_register_and_merge(self):
        out = tmp()
        s = w5_risk.run(AS_OF, quiet=True, out=out)
        by = {r["risk"]: r for r in s["risks"]}
        self.assertEqual(by["Third-party Delivery Delay"]["status"], "Mitigated")  # "sandbox access confirmed"
        self.assertEqual(by["Resource Capacity Constraint"]["severity"], "Critical")
        ids = {r["risk"]: r["id"] for r in s["risks"]}
        again = w5_risk.run(AS_OF, quiet=True, out=out)  # idempotent: ids survive a re-run
        self.assertEqual(ids, {r["risk"]: r["id"] for r in again["risks"]})


class Accountability(unittest.TestCase):
    def test_rules(self):
        s = w6_accountability.run(AS_OF, quiet=True, out=tmp())
        kinds = {a["id"]: a["kind"] for a in s["actions"]}
        self.assertEqual(kinds["A4"], "escalate")      # 4 days late
        self.assertEqual(kinds["A6"], "escalate")      # blocked 5 days
        self.assertEqual(kinds["A5"], "due_today")
        self.assertEqual(kinds["A7"], "reminder")      # due in 2 days
        self.assertNotIn("A1", kinds)                  # due in 4 days -> too early to nag
        self.assertEqual(next(a for a in s["actions"] if a["id"] == "A4")["payload"]["channel"], "@dana")
        self.assertEqual(s["report"]["on_time_rate"], 75)


class Knowledge(unittest.TestCase):
    def test_categorise_and_retrieve(self):
        out = tmp()
        docs, _ = w7_knowledge.build(out=out)
        cats = {d["file"]: d["category"] for d in docs}
        self.assertEqual(cats["2025-11-22_payment-provider-decision.md"], "Decisions")
        self.assertEqual(cats["project-closure-checklist-template.md"], "Processes & Templates")
        _, hits = w7_knowledge.ask("Why did we choose PayCo for payments?", out)
        self.assertEqual(hits[0]["file"], "2025-11-22_payment-provider-decision.md")
        _, hits = w7_knowledge.ask("lessons about launching", out)
        self.assertEqual(hits[0]["file"], "2025-10-30_product-launch-retro.md")


if __name__ == "__main__":
    unittest.main()
