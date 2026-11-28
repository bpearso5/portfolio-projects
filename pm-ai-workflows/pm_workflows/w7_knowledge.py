"""Workflow 7 - Project Knowledge Management.

Project documentation -> AI categorisation -> knowledge base -> intelligent retrieval.
(Post tools: ChatGPT + Google Drive + Notion.)  Docs folder = Drive; the catalog is a Notion-ready page.
Retrieval is BM25 over paragraph chunks (no vector DB needed at this scale); Claude, when available,
turns the retrieved passages into a cited answer.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from . import llm
from .common import DATA, OUT, read_json, run_pipeline, write_json, write_text

CATEGORY_KEYWORDS = {
    "Decisions": ["decision", "decided", "selected", "approved", "rationale", "alternatives considered"],
    "Lessons Learned": ["lessons", "learned", "went well", "went wrong", "retrospective", "retro"],
    "Risks & Issues": ["risk", "issue", "mitigation", "likelihood", "severity", "incident"],
    "Processes & Templates": ["template", "checklist", "process", "steps to", "agenda"],
    "Project Docs": ["charter", "objectives", "scope", "stakeholders", "requirements"],
}
STOP = set("a an the and or of to in on for with is are was were be by it this that as at from we our what why how who when do does did which".split())
HEADER = re.compile(r"^(Project|Date|Author|Type):\s*(.+)$", re.I)


def stem(w):
    """Very light suffix stripping so 'launching'/'launch' and 'learned'/'learn' match."""
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def tokens(text):
    return [stem(w) for w in re.findall(r"[a-z0-9][a-z0-9\-']*", text.lower()) if w not in STOP]


# ----------------------------- ingest + categorise ------------------------- #
def load_docs(folder):
    docs = []
    for p in sorted(Path(folder).glob("*.md")):
        lines = p.read_text(encoding="utf-8").splitlines()
        title = next((l.lstrip("# ").strip() for l in lines if l.startswith("# ")), p.stem)
        meta = {m.group(1).lower(): m.group(2).strip() for l in lines[:8] if (m := HEADER.match(l))}
        body = "\n".join(l for l in lines if not l.startswith("# ") and not HEADER.match(l)).strip()
        docs.append({"file": p.name, "title": title, "project": meta.get("project", "Unassigned"),
                     "date": meta.get("date"), "type": meta.get("type"), "body": body})
    return docs


def categorise(doc):
    if doc["type"]:
        return doc["type"]
    head = (doc["title"] + " " + doc["file"]).lower()
    body = doc["body"].lower()
    scores = {c: sum(3 * head.count(k) + body.count(k) for k in kws) for c, kws in CATEGORY_KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "Project Docs"


def tag(doc, n=5):
    """Most frequent meaningful words (unstemmed, so tags stay readable)."""
    words = re.findall(r"[a-z][a-z\-']+", (doc["title"] + " " + doc["body"]).lower())
    freq = Counter(w for w in words if len(w) > 3 and w not in STOP)
    return [w for w, _ in freq.most_common(n)]


def chunk(doc):
    paras = [p.strip() for p in re.split(r"\n\s*\n", doc["body"]) if p.strip()]
    return [{"file": doc["file"], "title": doc["title"], "category": doc["category"], "project": doc["project"],
             "date": doc["date"], "text": f"{doc['title']}. {p}"} for p in paras]


# ----------------------------- retrieval (BM25) ---------------------------- #
class Index:
    def __init__(self, chunks, k1=1.5, b=0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.tf = [Counter(tokens(c["text"])) for c in chunks]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / max(1, len(self.len))
        df = Counter(w for t in self.tf for w in t)
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def search(self, query, k=3):
        q = tokens(query)
        scored = []
        for i, tf in enumerate(self.tf):
            s = sum(self.idf.get(w, 0) * tf[w] * (self.k1 + 1) / (tf[w] + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
                    for w in q if w in tf)
            if s > 0:
                scored.append((s, i))
        seen, hits = set(), []
        for s, i in sorted(scored, reverse=True):       # best chunk per document
            c = self.chunks[i]
            if c["file"] not in seen:
                seen.add(c["file"])
                hits.append({**c, "score": round(s, 3)})
            if len(hits) == k:
                break
        return hits


def answer(question, hits):
    if not hits:
        return "No relevant material found in the knowledge base."
    cites = "\n".join(f"- ({h['category']}) {h['text']} [{h['file']}]" for h in hits)
    fallback = f"Top matches for “{question}”:\n{cites}"
    return llm.ai_text("You answer project questions ONLY from the supplied passages and cite the file name in [brackets]. "
                       "If the passages do not answer the question, say so.",
                       f"Question: {question}\n\nPassages:\n{cites}", fallback, 500)


# ----------------------------- orchestration ------------------------------- #
def build(folder=None, out=OUT / "7_knowledge_management"):
    docs = load_docs(folder or DATA / "project_docs")
    for d in docs:
        d["category"], d["tags"] = categorise(d), tag(d)
    chunks = [c for d in docs for c in chunk(d)]
    write_json(out / "index.json", {"docs": [{k: v for k, v in d.items() if k != "body"} for d in docs], "chunks": chunks})
    by_cat = Counter(d["category"] for d in docs)
    L = ["# Project Knowledge Base", "", f"**{len(docs)} documents · {len(chunks)} searchable passages**", "",
         "| Category | Documents |", "|---|---|"] + [f"| {c} | {n} |" for c, n in by_cat.most_common()]
    for cat in CATEGORY_KEYWORDS:
        items = [d for d in docs if d["category"] == cat]
        if items:
            L += ["", f"## {cat}", "", "| Title | Project | Date | Tags |", "|---|---|---|---|"]
            L += [f"| {d['title']} | {d['project']} | {d['date'] or '-'} | {', '.join(d['tags'])} |" for d in items]
    write_text(out / "knowledge_base.md", "\n".join(L) + "\n")
    return docs, chunks


def ask(question, out=OUT / "7_knowledge_management", k=3):
    idx_path = out / "index.json"
    if not idx_path.exists():
        build(out=out)
    index = Index(read_json(idx_path)["chunks"])
    hits = index.search(question, k)
    return answer(question, hits), hits


def run(as_of=None, quiet=False, src=None, out=OUT / "7_knowledge_management", demo_questions=None):
    state = {}
    demo_questions = demo_questions or ["Why did we choose PayCo for payments?", "What lessons did we learn about launching?",
                                         "Show me the project closure checklist"]

    def s_docs(s):
        s["docs"], s["chunks"] = build(src, out)

    def s_demo(s):
        s["qa"] = []
        for q in demo_questions:
            a, hits = ask(q, out)
            s["qa"].append({"question": q, "answer": a, "sources": [h["file"] for h in hits]})
        write_json(out / "demo_qa.json", s["qa"])

    stages = [("Project documentation ingested", lambda s: None), ("AI categorisation + tagging", s_docs),
              ("Knowledge base catalog written", lambda s: None), ("Intelligent retrieval (BM25) demo", s_demo)]
    run_pipeline("Project Knowledge Management", stages, state, quiet)
    if not quiet:
        for qa in state["qa"]:
            print(f"  Q: {qa['question']}\n     -> {qa['sources'][0] if qa['sources'] else 'no match'}")
    return state
