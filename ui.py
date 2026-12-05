"""Teacher dashboard:  streamlit run ui.py"""
import httpx
import streamlit as st

from app.config import env

API = f"http://localhost:{env('APP_PORT', '8000')}"

st.title("Study Material and Quiz Generator")
st.sidebar.header("1. Course material")
for f in st.sidebar.file_uploader("PDF, DOCX, PPTX, TXT or MD", accept_multiple_files=True) or []:
    r = httpx.post(f"{API}/upload", files={"file": (f.name, f.getvalue())}, timeout=60)
    st.sidebar.write(f"Saved {f.name}" if r.is_success else r.text)

uploaded = httpx.get(f"{API}/files", timeout=600).json()
for name in uploaded:
    left, right = st.sidebar.columns([4, 1])
    left.write(name)
    if right.button("X", key=f"del-{name}", help="Remove this file"):
        httpx.delete(f"{API}/files/{name}", timeout=60)
        st.rerun()

st.header("Generate")
if not uploaded:
    st.warning("Upload your course material in the sidebar before generating.")
wanted = st.text_input("Topic from your material")
count = st.number_input("Number of questions", 1, 10, 4)
if st.button("Generate notes and quiz", disabled=not uploaded or len(wanted.strip()) < 2):
    # Goes through n8n so the approved result is stored, emailed and verified.
    try:
        httpx.post(env("N8N_WEBHOOK_URL", "http://localhost:5678/webhook/study-start"),
                   json={"topic": wanted.strip(), "num_questions": int(count)}, timeout=30).raise_for_status()
        st.success("Started. Wait about a minute, then press Refresh.")
    except httpx.HTTPError as exc:
        st.error(f"Could not reach n8n. Is it running and the workflow published? {exc}")
st.button("Refresh")

st.header("2. Teacher review")
runs = httpx.get(f"{API}/runs", timeout=600).json()
if not runs:
    st.write("No runs yet.")
    st.stop()
run = st.selectbox("Run", runs, format_func=lambda r: f"{r['run_id']} | {r['topic']} | {r['status']}")
with st.expander("Agent activity log"):
    st.text("\n".join(run["log"]))

pending = run["pending"]
if not pending:
    st.success(f"Final status: {run['status']}")
    if run["content"]:
        st.text(run["content"])
    st.stop()

name = st.text_input("Teacher name")
comment = st.text_input("Comment")


def send(**body):
    r = httpx.post(f"{API}/runs/{run['run_id']}/decision",
                   json={"approver": name, "comment": comment, **body}, timeout=600)
    if r.is_success:
        st.rerun()
    st.error(r.text)


if pending["type"] == "teacher_approval":
    st.text(pending["preview"])
    if st.button("Approve and send"):
        send(action="approve")
    if st.button("Reject"):
        send(action="reject")
elif pending["type"] == "unresolved_conflict":
    st.warning(pending["reason"])
    keep = []
    for d in pending["disputed"]:
        st.json(d)
        if st.checkbox(f"Keep {d['item']['id']} despite the reviewer"):
            keep.append(d["item"]["id"])
    if st.button("Apply decisions"):
        send(action="resolve", keep=keep)
    if st.button("Reject everything"):
        send(action="reject")
else:
    st.warning(pending["reason"])
    topic = st.text_input("New topic", pending["topic"])
    if st.button("Retry"):
        send(action="retry", topic=topic)
    if st.button("Cancel run"):
        send(action="cancel")
