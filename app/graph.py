"""LangGraph: shared state, routing, revision loop, escalation and teacher approval.

retrieve -> [missing evidence?] -> escalate_evidence (human)
         -> draft -> review (A2A) -> all supported ........ approval (human) -> finalize
                                  -> unsupported .......... revise -> review
                                  -> conflict / stuck ..... resolve (human) -> approval
"""
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import agents
from app.a2a_client import request_review
from app.config import MAX_REVISIONS, TOP_K, course_dir, state_dir
from app.rag import retrieve

MIN_COVERAGE = 0.6


class State(TypedDict, total=False):
    topic: str
    num_questions: int
    guidance: str
    passages: list
    coverage: float
    notes: list
    questions: list
    verdicts: dict
    revisions: int
    error: str
    overrides: list
    status: str
    approver: str
    comment: str
    log: list


def say(state: State, message: str) -> list:
    return state.get("log", []) + [message]


def n_retrieve(s: State):
    passages, coverage = retrieve(course_dir(), s["topic"], TOP_K)
    return {"passages": passages, "coverage": round(coverage, 2), "revisions": 0, "error": "",
            "log": say(s, f"retrieve: {len(passages)} passages, topic coverage {coverage:.0%}")}


def route_evidence(s: State):
    return "draft" if s["passages"] and s["coverage"] >= MIN_COVERAGE else "escalate_evidence"


def n_escalate_evidence(s: State):
    answer = interrupt({"type": "missing_evidence", "topic": s["topic"], "coverage": s["coverage"],
                        "reason": s.get("error") or "The course files do not cover this topic well enough.",
                        "actions": ["retry (give a new topic, or add files first)", "cancel"]})
    if answer.get("action") == "retry":
        return {"topic": answer.get("topic") or s["topic"], "guidance": answer.get("comment", ""),
                "log": say(s, "teacher: retry")}
    return {"status": "cancelled", "approver": answer.get("approver", ""), "comment": answer.get("comment", ""),
            "log": say(s, "teacher: cancelled")}


def route_after_evidence(s: State):
    return END if s.get("status") == "cancelled" else "retrieve"


def n_draft(s: State):
    try:
        notes, questions = agents.draft(s["topic"], s["passages"], s["num_questions"], s.get("guidance", ""))
        # Ids are assigned by code so they are unique whatever the model returns.
        notes = [{**n, "id": f"N{i}"} for i, n in enumerate(notes, 1)]
        questions = [{**q, "id": f"Q{i}"} for i, q in enumerate(questions, 1)]
        if not notes or not questions:
            raise ValueError("The agents produced no notes or no questions.")
    except Exception as exc:
        return {"error": f"Drafting failed: {exc}", "log": say(s, f"draft: FAILED {exc}")}
    return {"notes": notes, "questions": questions, "verdicts": {}, "error": "",
            "log": say(s, f"draft: {len(notes)} notes, {len(questions)} questions")}


def route_draft(s: State):
    return "escalate_evidence" if s.get("error") else "review"


def n_review(s: State):
    items = s["notes"] + s["questions"]
    try:
        verdicts = {v["id"]: v for v in request_review(items, s["passages"])}
        error = ""
    except Exception as exc:
        error = f"Reviewer unavailable: {exc}"
        verdicts = {i["id"]: {"id": i["id"], "verdict": "unsupported", "reason": error} for i in items}
    bad = [k for k, v in verdicts.items() if v["verdict"] != "supported"]
    return {"verdicts": verdicts, "error": error,
            "log": say(s, f"review (A2A): {len(items) - len(bad)} supported, flagged {bad or 'none'}")}


def route_review(s: State):
    flagged = [v for v in s["verdicts"].values() if v["verdict"] != "supported"]
    if not flagged:
        return "approval"
    if s.get("error") or s["revisions"] >= MAX_REVISIONS or any(v["verdict"] == "conflict" for v in flagged):
        return "resolve"
    return "revise"


def n_revise(s: State):
    update = {"revisions": s["revisions"] + 1}
    log = say(s, f"revise: round {s['revisions'] + 1}")
    for kind in ("notes", "questions"):
        rejected = [i for i in s[kind] if s["verdicts"][i["id"]]["verdict"] != "supported"]
        if not rejected:
            continue
        try:
            fixed = {i.get("id"): i for i in agents.revise(kind, rejected, s["verdicts"], s["passages"])}
        except Exception as exc:
            log.append(f"revise: {kind} failed: {exc}")
            continue
        wanted = {i["id"] for i in rejected}
        update[kind] = [fixed[i["id"]] if i["id"] in wanted and i["id"] in fixed else i for i in s[kind]]
    update["log"] = log
    return update


def n_resolve(s: State):
    """Author and reviewer still disagree (or sources conflict): the teacher decides each item."""
    items = {i["id"]: i for i in s["notes"] + s["questions"]}
    disputed = [{"item": items[k], "reviewer": v} for k, v in s["verdicts"].items()
                if v["verdict"] != "supported"]
    answer = interrupt({"type": "unresolved_conflict", "disputed": disputed,
                        "reason": s.get("error") or "Reviewer and author could not agree.",
                        "actions": ["resolve (list ids in 'keep'; all other disputed items are dropped)",
                                    "reject"]})
    if answer.get("action") != "resolve":
        return {"status": "rejected", "approver": answer.get("approver", ""), "comment": answer.get("comment", ""),
                "log": say(s, "teacher: rejected at conflict stage")}
    keep = set(answer.get("keep", []))
    flagged = {d["item"]["id"] for d in disputed}
    drop = flagged - keep
    return {"notes": [i for i in s["notes"] if i["id"] not in drop],
            "questions": [i for i in s["questions"] if i["id"] not in drop],
            "overrides": sorted(flagged & keep),
            "log": say(s, f"teacher: kept {sorted(flagged & keep)}, dropped {sorted(drop)}")}


def route_resolve(s: State):
    if s.get("status") == "rejected":
        return END
    return "approval"


def render(s: State) -> str:
    """The exact text the teacher approves and the email carries."""
    src = {p["id"]: f"{p['source']}, {p['location']}" for p in s["passages"]}
    cite = lambda i: src.get(i.get("citation"), "NO VALID SOURCE")
    flag = lambda i: " (kept by teacher override)" if i["id"] in s.get("overrides", []) else ""
    lines = [f"STUDY NOTES: {s['topic']}", ""]
    lines += [f"- {n.get('text', '')} [{cite(n)}]{flag(n)}" for n in s["notes"]]
    lines += ["", "QUIZ"]
    key = ["", "ANSWER KEY"]
    for number, q in enumerate(s["questions"], 1):
        lines += ["", f"{number}. {q.get('question', '')}{flag(q)}"]
        lines += [f"   {chr(65 + j)}) {o}" for j, o in enumerate(q.get("options", []))]
        key.append(f"{number}. {q.get('answer', '')} [{cite(q)}]")
    return "\n".join(lines + key)


def n_approval(s: State):
    if not s["notes"] and not s["questions"]:
        return {"status": "rejected", "log": say(s, "nothing left to approve")}
    answer = interrupt({"type": "teacher_approval", "preview": render(s),
                        "actions": ["approve", "reject"]})
    approved = answer.get("action") == "approve" and bool(answer.get("approver", "").strip())
    return {"status": "approved" if approved else "rejected",
            "approver": answer.get("approver", ""), "comment": answer.get("comment", ""),
            "log": say(s, f"teacher: {'approved' if approved else 'rejected'}")}


def build():
    g = StateGraph(State)
    for name, fn in [("retrieve", n_retrieve), ("escalate_evidence", n_escalate_evidence), ("draft", n_draft),
                     ("review", n_review), ("revise", n_revise), ("resolve", n_resolve),
                     ("approval", n_approval)]:
        g.add_node(name, fn)
    g.add_edge(START, "retrieve")
    g.add_conditional_edges("retrieve", route_evidence, ["draft", "escalate_evidence"])
    g.add_conditional_edges("escalate_evidence", route_after_evidence, ["retrieve", END])
    g.add_conditional_edges("draft", route_draft, ["review", "escalate_evidence"])
    g.add_conditional_edges("review", route_review, ["approval", "revise", "resolve"])
    g.add_edge("revise", "review")
    g.add_conditional_edges("resolve", route_resolve, ["approval", END])
    g.add_edge("approval", END)
    conn = sqlite3.connect(state_dir() / "checkpoints.sqlite", check_same_thread=False)
    return g.compile(checkpointer=SqliteSaver(conn))
