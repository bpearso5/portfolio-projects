# PM AI Workflows - 7 automations for project managers

Seven end-to-end workflows (meeting → tasks, health monitoring, stakeholder reports, scope-change analysis,
risk register, accountability follow-up, knowledge base), each built as a small pipeline you can run, test
and show in a portfolio. Inspired by the @thepmtribe "projects for your portfolio" series.

```bash
python -m pm_workflows all                       # run everything on the sample data
python -m pm_workflows report --approve "Dana"   # release stakeholder emails after human review
python -m pm_workflows ask "Why did we choose PayCo?"
python -m pytest -q                              # 12 tests
```
Zero dependencies (stdlib only). Set `ANTHROPIC_API_KEY` (and `pip install anthropic`) to route the *writing*
steps through Claude; everything else is deterministic code. Results land in `output/`. A curated copy of the sample results is committed so you can read them without running anything; regenerate with `python -m pm_workflows all` after changing code or data.

---

## How it is built (the design in 6 decisions)

1. **The post's pattern is a pipeline.** Every workflow is `input → AI step → structured data → action → output`.
   `common.run_pipeline` runs a list of `(label, stage_fn)` over a shared `state` dict and prints a ✓ per stage -
   the same stages the post shows in each dashboard header, so the code maps 1:1 to the diagram.
2. **The "tools" are swappable edges, the logic is the core.** The post names tools (Fireflies, ChatGPT, Trello,
   Sheets, Gmail, Notion, Asana, Slack, ClickUp, Make). Each workflow reads/writes plain files at its edges
   (txt/CSV/JSON/Markdown/.eml) - exactly what those tools export or import. Swap an edge for the tool's API
   without touching the logic (see "Going live" below).
3. **Hybrid AI: code for decisions, LLM for language.** Extraction rules, scoring, thresholds and retrieval are
   plain, testable Python, so the same input gives the same answer and you can explain *why*. Claude is used only
   for wording (email polish, executive narrative, mitigation phrasing, KB answers) via `llm.ai_text(system, prompt, fallback)`.
   If there is no key or the call fails, the deterministic `fallback` is used - the project always runs offline.
4. **Humans stay in the loop on anything outward-facing.** Emails are `.eml` drafts, Slack messages go to a
   dry-run outbox, scope changes end in an *unsigned* approval block, and stakeholder reports are held until a
   named reviewer passes `--approve`. The workflows recommend; people decide.
5. **Reproducible demo.** Sample data is written for `2026-01-20`, and `--as-of` makes "today" an input, so
   outputs are stable and tests don't depend on the clock.
6. **Tested on behaviour, not implementation.** `tests/test_workflows.py` asserts the outcomes a PM cares about
   (Priya gets "by Friday" = Jan 23; CRM project is Off Track; unapproved reports send nothing; a re-run keeps risk IDs).

```
pm_workflows/
  common.py            pipeline runner, IO, natural-language date finder
  llm.py               optional Claude layer with offline fallback
  w1_meeting.py … w7_knowledge.py
  __main__.py          CLI
data/                  sample inputs (transcript, tracker, change request, docs …)
output/                sample results of each workflow (regenerated on every run)
```

---

## 1. Meeting-to-Execution  (`w1_meeting.py`) - Fireflies + ChatGPT + Trello
**Flow:** transcript → AI extraction → action items → task creation → follow-up.

* **Parse** `[mm:ss] Speaker: text` lines plus `Meeting/Date/Attendees` headers (Fireflies exports this shape).
* **Extract** per sentence with four commitment patterns, in priority order: explicit `Action: …`, assignment
  (`Priya, can you …` / `Marcus, please …` - the name must be an attendee), `Name will …`, and self-commitment
  (`I'll / I will / I can / Let me …` → owner is the speaker). Sentences like *"We decided…"* are captured as **decisions**, not tasks.
* **Deadlines:** `common.find_date` resolves "by Friday", "next Tuesday", "Jan 24", "end of week", "in 3 days"
  relative to the *meeting* date, and returns the matched span so the phrase is removed from the task title.
* **Cards:** owner, due, priority (High if "urgent/asap/critical" in the utterance or due within 3 days), source
  timestamp for traceability, and a ⚠ flag when no deadline was stated (the email then asks the owner for one).
* **Output:** `board.json` / `board.md` (Trello-style lists), `followup_email.md/.eml` (decisions + owner/task/due table).

## 2. Automated Project Health Monitoring  (`w2_health.py`) - ChatGPT + Sheets + Asana
**Flow:** tracker → analysis → risk detection → daily report.

* Per project: progress (done/total), overdue (open and past due), blocked, and "due soon but not started".
* **Health score** = `2×overdue + blocked + due_soon`. `Off Track` if ≥3 overdue or score ≥6; `At Risk` if score ≥1; else `On Track`.
* **Bottlenecks** two ways: *dependency* (an overdue/blocked task with ≥2 transitive dependents - computed by walking
  `blocked_by` links), and *capacity* (an owner with ≥3 open tasks, at least one late/blocked).
* Output: `health_report.md` (summary, tracker table with alerts, immediate attention, bottlenecks, overdue list) + JSON.

## 3. Automated Stakeholder Reporting  (`w3_stakeholder.py`) - ChatGPT + Sheets + Gmail
**Flow:** project data → AI analysis → audience-specific reports → review → email.

* **Metrics once, narrative three times.** One metrics pass (progress, budget used, forecast overrun, schedule variance)
  and a RAG rule (Red if schedule < -10 pts or overrun > 10%; Amber if < -3 / > 3%).
* **Audience rules are the product:** executive = status + one decision + numbers; client = milestones only, no internal
  budget/risk/people (a test enforces this); team = task-level by person, blockers, next steps.
* **Review gate:** writes `review.json` = `pending_review`. Only `--approve NAME` unlocks `distribute()`, which writes one `.eml` per stakeholder.

## 4. Scope Change Impact Analysis  (`w4_scope_change.py`) - ChatGPT + Google Forms + Notion
**Flow:** change request → impact analysis → risk assessment → recommendation → approval.

* Impact %: scope = added/baseline work packages; budget = cost/budget; resources = effort/remaining effort; timeline = delay/remaining days.
* **Severity** = impact% × 3 (cap 100); **overall** = weighted (scope 30, budget 30, resources 20, timeline 20) +5 if on the critical path.
* **Bands:** <30 Approve · <70 Approve with Conditions · <85 Defer & re-baseline · else Reject/Escalate.
* **Conditions are generated from rules**, not boilerplate: cost above remaining contingency → "secure $X more funding";
  critical path → re-baseline; ≥15% extra effort → name the capacity; new dependencies → written vendor commitments; ≥20% scope → phase it.
* Output is a Notion-ready page (properties, impact table, risks, conditions checklist, blank approval line). Sample CR-017 scores **68/100 → Approve with Conditions**.

## 5. Intelligent Risk Management  (`w5_risk.py`) - ChatGPT + Sheets + Make
**Flow:** updates → risk identification → probability & impact → mitigations → risk register.

* A category library (resource, third-party, scope creep, budget, integration, schedule, stakeholder) maps keywords to a base probability/impact.
* **Evidence adjusts the score:** each additional negative mention +1 probability; worsening words ("again/still/another") +1;
  high-stakes words ("go/no-go", "critical path", "launch") +1 impact. Score = P×I → Low/Medium/High/Critical.
* **Polarity:** a later "confirmed/resolved/signed" mention marks the risk *Mitigated* (the vendor-sandbox risk in the sample).
* **Idempotent register:** re-runs *merge* by risk name, keeping the ID, first-seen date and any owner you edited - so it can run on a schedule (Make) without churning the register.
* Output: CSV register, Markdown report with a 5×5 probability/impact matrix and mitigations.

## 6. Team Accountability & Follow-up  (`w6_accountability.py`) - ChatGPT + Slack + ClickUp
**Flow:** tracker → deadline monitoring → reminders → escalation → accountability report.

* Rules (all constants at the top): reminder at ≤2 days before due; "due today"; nudge when 1-2 days late; **escalate to the manager** at ≥3 days late *or* blocked ≥2 days.
* Output: `slack_outbox.json` in Slack `chat.postMessage` shape (**dry run**), and a report with per-owner on-time rate, completion rate, overdue, reminders and escalations.

## 7. Project Knowledge Management  (`w7_knowledge.py`) - ChatGPT + Google Drive + Notion
**Flow:** documents → AI categorisation → knowledge base → intelligent retrieval.

* Categorise into Decisions / Lessons Learned / Risks & Issues / Processes & Templates / Project Docs by weighted keyword score (title & filename ×3), plus auto-tags.
* Split into paragraph chunks; retrieve with **BM25** (with light stemming) and return the best chunk per document with citations.
  At this scale BM25 beats a vector DB on simplicity, cost and explainability; with a key, Claude turns the cited passages into an answer.
* Output: `knowledge_base.md` catalog (Notion-ready) and `index.json`.

---

## Going live (replacing the file edges)
| Workflow | Replace this | With |
|---|---|---|
| 1 | `data/meeting_transcript.txt` | Fireflies transcript export/API; `board.json` → Trello `POST /1/cards` |
| 2, 6 | `tracker.csv` / `commitments.csv` | Sheets/Asana/ClickUp API read; Slack outbox → `chat.postMessage` |
| 3 | `.eml` drafts | Gmail drafts (create draft, keep the review gate before send) |
| 4 | `change_request.json` | Google Forms response; report → Notion page create |
| 5 | `project_updates.txt` | Weekly status feed; run on a Make schedule |
| 7 | `data/project_docs/` | Drive folder sync; catalog → Notion database |

## Honest limitations
* Extraction and risk detection are rule-based: great for explicit phrasing, weaker on implied commitments or sarcasm.
  The Claude layer (or an LLM-extraction stage returning JSON) is the natural upgrade; the surrounding code would not change.
* Thresholds/weights are sensible defaults, not calibrated to your organisation - tune the constants at the top of each module.
* Sample data is fictional; no real accounts or APIs are contacted.
