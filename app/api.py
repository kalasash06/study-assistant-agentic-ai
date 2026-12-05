"""HTTP API used by n8n and the teacher UI:  uvicorn app.api:app --port 8000"""
import json
import re
import threading
import uuid

import httpx
from fastapi import FastAPI, HTTPException, UploadFile
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.config import course_dir, state_dir
from app.graph import build, render
from app.rag import SUPPORTED, load_chunks
from app.verify import find_email

app = FastAPI(title="Study Material and Quiz Generator")
graph = build()
lock = threading.Lock()  # one workflow step at a time: simple and safe for a single teacher


class StartRequest(BaseModel):
    topic: str = Field(min_length=2)
    num_questions: int = Field(default=4, ge=1, le=10)
    callback_url: str = ""  # n8n Wait-node resume URL


class Decision(BaseModel):
    action: str
    approver: str = ""
    comment: str = ""
    topic: str = ""
    keep: list[str] = []


def cfg(run_id):
    return {"configurable": {"thread_id": run_id}}


def meta_path(run_id):
    if not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise HTTPException(404, "Unknown run")
    return state_dir() / f"{run_id}.json"


def read_meta(run_id) -> dict:
    p = meta_path(run_id)
    if not p.exists():
        raise HTTPException(404, "Unknown run")
    return json.loads(p.read_text())


def write_meta(run_id, meta):
    meta_path(run_id).write_text(json.dumps(meta, indent=2))


def view(run_id) -> dict:
    snap = graph.get_state(cfg(run_id))
    s = snap.values
    pending = [i.value for t in snap.tasks for i in t.interrupts]
    status = f"waiting_{pending[0]['type']}" if pending else s.get("status", "incomplete")
    return {"run_id": run_id, "status": status, "topic": s.get("topic"), "pending": pending[0] if pending else None,
            "log": s.get("log", []), "approver": s.get("approver", ""), "comment": s.get("comment", ""),
            "content": render(s) if status == "approved" else None}


def notify_n8n(run_id, result):
    """Wake the waiting n8n execution once the run reaches a final state."""
    meta = read_meta(run_id)
    if result["status"] not in ("approved", "rejected", "cancelled") or not meta.get("callback_url"):
        return None
    try:
        httpx.post(meta["callback_url"], json=result, timeout=30).raise_for_status()
        meta["callback"] = "delivered"
    except httpx.HTTPError as exc:
        meta["callback"] = f"failed: {exc}"
    write_meta(run_id, meta)
    return meta["callback"]


@app.get("/files")
def files():
    return sorted(p.name for p in course_dir().glob("*") if p.suffix.lower() in SUPPORTED)


@app.delete("/files/{name}")
def delete_file(name: str):
    if name not in files():
        raise HTTPException(404, "No such file")
    (course_dir() / name).unlink()
    return {"deleted": name}


@app.post("/runs")
def start(req: StartRequest):
    if not load_chunks(course_dir()):
        raise HTTPException(409, "Upload course material first (no readable text found).")
    run_id = uuid.uuid4().hex[:12]
    write_meta(run_id, {"callback_url": req.callback_url, "topic": req.topic})
    with lock:
        graph.invoke({"topic": req.topic, "num_questions": req.num_questions, "log": []}, cfg(run_id))
        return view(run_id)


@app.get("/runs")
def runs():
    return [view(p.stem) for p in sorted(state_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    read_meta(run_id)
    return {**view(run_id), "meta": {k: v for k, v in read_meta(run_id).items() if k != "callback_url"}}


@app.post("/runs/{run_id}/decision")
def decide(run_id: str, d: Decision):
    read_meta(run_id)
    with lock:
        pending = view(run_id)["pending"]
        if not pending:
            raise HTTPException(409, "This run is not waiting for a decision")
        allowed = {"teacher_approval": {"approve", "reject"}, "unresolved_conflict": {"resolve", "reject"},
                   "missing_evidence": {"retry", "cancel"}}[pending["type"]]
        if d.action not in allowed:
            raise HTTPException(422, f"action must be one of {sorted(allowed)}")
        if d.action == "approve" and not d.approver.strip():
            raise HTTPException(422, "Approval needs the teacher's name in 'approver'")
        graph.invoke(Command(resume=d.model_dump()), cfg(run_id))
        result = view(run_id)
    return {**result, "n8n_callback": notify_n8n(run_id, result)}


@app.post("/runs/{run_id}/verify-email")
def verify_email(run_id: str):
    read_meta(run_id)
    if view(run_id)["status"] != "approved":
        raise HTTPException(409, "Only approved runs are emailed")
    outcome = find_email(f"STUDY-{run_id}")
    meta = read_meta(run_id)
    meta["email_verification"] = outcome
    write_meta(run_id, meta)
    return outcome


@app.post("/upload")
async def upload(file: UploadFile):
    name = re.sub(r"[^\w. -]", "_", (file.filename or "").split("/")[-1].split("\\")[-1])
    if not any(name.lower().endswith(e) for e in SUPPORTED) or name.startswith("."):
        raise HTTPException(422, f"Supported types: {sorted(SUPPORTED)}")
    course_dir().mkdir(parents=True, exist_ok=True)
    (course_dir() / name).write_bytes(await file.read())
    return {"saved": name}
