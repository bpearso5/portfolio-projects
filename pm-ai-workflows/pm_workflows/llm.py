"""Optional Claude layer.

Every workflow has a deterministic, offline implementation so the project runs
(and is testable) with no API key. If ANTHROPIC_API_KEY is set, the *writing*
steps (email drafts, executive narrative, mitigation rationale, KB answers)
are routed through Claude instead; the structured/scoring logic stays in plain
code so results are reproducible and auditable.
"""
from __future__ import annotations

import os


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def mode() -> str:
    return "Claude (live)" if available() else "offline heuristics (set ANTHROPIC_API_KEY for Claude)"


def ai_text(system: str, prompt: str, fallback: str, max_tokens: int = 900) -> str:
    """Return Claude's answer, or `fallback` when no key / SDK / call fails."""
    if not available():
        return fallback
    try:
        import anthropic  # optional dependency

        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=os.environ.get("PM_WORKFLOWS_MODEL", "claude-sonnet-5-5"),
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        return text or fallback
    except Exception as exc:  # network, auth, missing SDK ...
        print(f"  (AI call failed, using offline fallback: {exc})")
        return fallback
