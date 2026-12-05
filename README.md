# Study Material and Quiz Generator 

Creates cited study notes and a quiz from course files. Nothing is emailed until a named teacher approves it.

## Architecture
```
n8n webhook -> POST /runs -> LangGraph (shared state, SQLite checkpoints)
   retrieve (BM25 RAG) -- weak evidence --> HUMAN: retry / cancel
   draft: CrewAI crew [Content Analyst -> Quiz Creator]
   review --A2A (JSON-RPC)--> Accuracy Reviewer (separate process, :9001)
      unsupported --> revise (max 2 rounds) --> review
      source conflict / still disputed / reviewer down --> HUMAN: keep or drop each item
   HUMAN: teacher approval --> app calls n8n resume URL
n8n: store approved file -> send email (SMTP) -> verify in inbox (IMAP) -> record delivery
```

| Requirement | Where |
|---|---|
| Agent roles (3) | `app/agents.py`, `app/reviewer.py` |
| CrewAI collaboration (Quiz Creator uses the Analyst's output) | `app/agents.py`, `app/llm.py` |
| LangGraph routing and shared state | `app/graph.py` |
| A2A specialist in a separate process | `reviewer_service.py`, `app/a2a_client.py` |
| RAG with source and page/slide/section | `app/rag.py` |
| Conflict resolution (fix or defend, then teacher decides) | `app/graph.py` |
| Human approval | `app/graph.py`, `ui.py`, `POST /runs/{id}/decision` |
| n8n trigger, record, email, verified receipt | `n8n/workflow.json`, `app/verify.py` |

## Setup
Needs Python 3.10-3.13, Node.js (for n8n; tested with n8n 2.35.7 on Node 22) and a Groq API key.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```
**LLM (Groq):** create a key at https://console.groq.com/keys and put it in `.env` as `LLM_API_KEY`.
Never share or commit `.env`. Retrieved passages from your files are sent to Groq.
Free limits are tight (tokens per minute), so a run may pause while it waits.

**Course material:** none is preloaded. Upload your own in the dashboard; generation is refused until you do.
`data/sample/` holds example files for tests and practice.

**Email (Gmail example):** use a test account, turn on 2-step verification, create an app password.
Put the *recipient* inbox's IMAP login in `.env` (the sender and recipient can be the same account).

## Run (each in its own terminal, from this folder)
```bash
python reviewer_service.py
uvicorn app.api:app --port 8000
streamlit run ui.py
npx n8n                            # http://localhost:5678
```
If email fails with `self-signed certificate in certificate chain` (antivirus or network inspection),
start n8n with the system certificates (Node 22.19+ or 24.6+). PowerShell:
`$env:NODE_USE_SYSTEM_CA="1"; npx n8n`

The API has no login, so keep it on localhost.

## n8n (once)
1. Import `n8n/workflow.json`.
2. In **Settings** node set `fromEmail`, `toEmail`, and `outputDir`: the full path of the `.n8n-files`
   folder in your home directory (create it first). n8n only writes inside allowed folders.
3. In **Send Email** create an SMTP credential: `smtp.gmail.com`, port 465, SSL on, app password.
4. Publish (activate) the workflow.

## Demo
Open the dashboard (http://localhost:8501), upload your files, type a topic from them, and click
**Generate notes and quiz**. This calls the n8n webhook. Press **Refresh** after about a minute.

Then review the result, enter your name and approve. Check the n8n execution, the stored `.txt` and
`.delivery.json` files, and the email in the inbox. Screenshot all of these for your submission.

| Scenario | How to show it |
|---|---|
| Happy path | upload `data/sample/photosynthesis_notes.md`, topic `Calvin cycle` |
| Missing evidence | topic `French Revolution` |
| Source conflict | also upload `data/demo_conflict/old_revision_sheet.md`, run `Calvin cycle`; remove it afterwards |
| Unsupported question revised | open "Agent activity log"; depends on what the model gets wrong |
| Rejection | click Reject: no email is sent |
| Reviewer down | stop `reviewer_service.py`: the run escalates instead of approving |

## Tests
`pytest` covers retrieval, reviewer checks and the graph routes without a model.

For an offline rehearsal, `tests/stub_llm.py` (scripted fake model) and `tests/local_mail.py`
(local SMTP+IMAP) stand in for the LLM and Gmail.

## What has been verified
- Automated: the `pytest` suite, and end-to-end runs with a scripted fake model and a local mail server.
- By hand on Windows with Groq (`openai/gpt-oss-120b`), n8n 2.50.7 and Gmail: generation with citations,
  teacher approval, stored output, email found in the inbox (`.delivery.json`), missing evidence,
  rejection, and detection of conflicting source files.
- Not demonstrated with the real model: the automatic revision loop and the reviewer-down case.

## Limitations
- Retrieval is keyword based (BM25), so synonyms can be missed and trigger a false "missing evidence".
- Scanned PDFs need OCR first.
- The quote check proves the quote exists, not that it supports the claim; the reviewer model and teacher judge that.
- The model may return invalid JSON; the run then escalates to the teacher.
- A drafting failure is shown under the same "missing evidence" screen, with the actual error as the reason.