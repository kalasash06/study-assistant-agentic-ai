"""Fast tests with no model: retrieval, reviewer guard rails and every graph route."""
from pathlib import Path

import pytest
from langgraph.types import Command

from app import graph as g
from app.rag import retrieve
from app.reviewer import structural_problem

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample"


@pytest.fixture(autouse=True)
def sample_course(monkeypatch):
    monkeypatch.setenv("COURSE_DIR", str(SAMPLE))

PASSAGE = {"id": "C1", "source": "a.md", "location": "section 'X'",
           "text": "Stomata are small pores on the leaf surface."}
NOTE = {"text": "Stomata are pores.", "citation": "C1", "quote": "Stomata are small pores on the leaf"}


def test_retrieval_cites_section():
    hits, coverage = retrieve(SAMPLE, "Calvin cycle", 3)
    assert coverage == 1 and "Calvin" in hits[0]["location"]


def test_off_topic_has_low_coverage():
    assert retrieve(SAMPLE, "French Revolution causes", 6)[1] < g.MIN_COVERAGE


def test_reviewer_guard_rails():
    by_id = {"C1": PASSAGE}
    assert structural_problem(NOTE, by_id) == ""
    assert structural_problem({**NOTE, "quote": "stomata are huge round openings"}, by_id)
    assert structural_problem({**NOTE, "citation": "C9"}, by_id)


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    monkeypatch.setattr(g.agents, "draft", lambda *a: ([dict(NOTE)], [
        {"question": "Q?", "options": ["a", "b", "c", "d"], "answer": "a", "citation": "C1", "quote": "x"}]))
    monkeypatch.setattr(g.agents, "revise", lambda kind, items, *a: items)

    def start(verdict_for_q1="supported", topic="stomata"):
        monkeypatch.setattr(g, "request_review", lambda items, p: [
            {"id": i["id"], "verdict": verdict_for_q1 if i["id"] == "Q1" else "supported", "reason": "r"}
            for i in items])
        graph = g.build()
        cfg = {"configurable": {"thread_id": "t"}}
        graph.invoke({"topic": topic, "num_questions": 1, "log": []}, cfg)

        def state():
            snap = graph.get_state(cfg)
            waiting = [i.value["type"] for t in snap.tasks for i in t.interrupts]
            return (waiting[0] if waiting else None), snap.values

        return state, lambda **answer: graph.invoke(Command(resume=answer), cfg)
    return start


def test_happy_path_needs_teacher(run):
    state, answer = run()
    assert state()[0] == "teacher_approval" and "status" not in state()[1]
    answer(action="approve", approver="Ms Rao")
    assert state()[1]["status"] == "approved"


def test_anonymous_approval_is_not_approval(run):
    state, answer = run()
    answer(action="approve", approver=" ")
    assert state()[1]["status"] == "rejected"


def test_unsupported_revises_then_escalates_and_teacher_drops(run):
    state, answer = run("unsupported")
    waiting, values = state()
    assert waiting == "unresolved_conflict" and values["revisions"] == g.MAX_REVISIONS
    answer(action="resolve", keep=[])
    assert state()[1]["questions"] == [] and state()[0] == "teacher_approval"


def test_source_conflict_escalates_immediately(run):
    state, _ = run("conflict")
    assert state()[0] == "unresolved_conflict" and state()[1]["revisions"] == 0


def test_missing_evidence_goes_to_human(run):
    state, answer = run(topic="French Revolution")
    assert state()[0] == "missing_evidence"
    answer(action="cancel")
    assert state()[1]["status"] == "cancelled"


def test_reviewer_down_never_reaches_approval(run, monkeypatch):
    state, answer = run()
    answer(action="reject")

    def boom(*a):
        raise ConnectionError("down")
    monkeypatch.setattr(g, "request_review", boom)
    graph = g.build()
    cfg = {"configurable": {"thread_id": "down"}}
    graph.invoke({"topic": "stomata", "num_questions": 1, "log": []}, cfg)
    assert graph.get_state(cfg).tasks[0].interrupts[0].value["type"] == "unresolved_conflict"


def test_no_generation_without_upload(monkeypatch, tmp_path):
    from fastapi import HTTPException

    from app import api
    monkeypatch.setenv("COURSE_DIR", str(tmp_path))
    with pytest.raises(HTTPException) as err:
        api.start(api.StartRequest(topic="stomata"))
    assert err.value.status_code == 409
