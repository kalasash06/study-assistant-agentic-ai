"""TEST DOUBLE ONLY: a tiny OpenAI-compatible server with scripted replies, so the plumbing can be
tested without a model. It says nothing about the quality of real model output.
    python tests/stub_llm.py 11434
It deliberately gets one quiz answer wrong on the first draft so the revision loop runs."""
import json
import re
import sys
import time

from fastapi import FastAPI, Request
import uvicorn

app = FastAPI()


def passages(prompt):
    block = prompt.split("PASSAGES:\n")[-1]
    return re.findall(r"\[(C\d+)\] \([^\n]*\)\n([^\n]+)", block)


def sentence(text):
    return re.split(r"(?<=\.)\s", text)[0]


def reply(prompt):
    ps = passages(prompt)
    pid, text = ps[0]
    good = {"citation": pid, "quote": sentence(text)}
    question = {"question": "Which statement is in the course material?",
                "options": [sentence(text), "Option B", "Option C", "Option D"], "answer": sentence(text)}
    if "Judge each item" in prompt:
        items = json.loads(prompt.split("ITEMS:\n")[1].split("\n\nPASSAGES:")[0])
        return {"verdicts": [{"id": i["id"], "verdict": "supported", "reason": "stub"} for i in items]}
    if "rejected these" in prompt:
        old = json.loads(prompt.split("REJECTED:\n")[1].split("\n\nPASSAGES:")[0])
        key = "questions" if "rejected these questions" in prompt else "notes"
        return {key: [{"id": o["id"], **good, **(question if key == "questions" else {"text": sentence(text)})}
                      for o in old]}
    if "multiple-choice questions on" in prompt:
        bad = {**question, "citation": pid, "quote": "This sentence is invented and not in any file."}
        return {"questions": [{**question, **good}, bad]}
    return {"notes": [{"text": sentence(t), "citation": i, "quote": sentence(t)} for i, t in ps[:3]]}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    prompt = "\n".join(str(m.get("content", "")) for m in body["messages"] if m["role"] == "user")
    # CrewAI appends context and instructions after our text; keep the passage list parseable.
    prompt = prompt.split("\n\nThis is the context you're working with")[0]
    content = json.dumps(reply(prompt))
    if "Thought:" in json.dumps(body["messages"]):
        content = "Thought: I now know the final answer\nFinal Answer: " + content
    return {"id": "stub", "object": "chat.completion", "created": int(time.time()), "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
