"""Writes n8n/workflow.json (kept as code so node wiring is easy to review)."""
import json
from pathlib import Path

nodes, connections = [], {}


def node(name, kind, version, params, x, y=0, **extra):
    nodes.append({"id": f"n{len(nodes) + 1}", "name": name, "type": f"n8n-nodes-base.{kind}",
                  "typeVersion": version, "position": [x, y], "parameters": params, **extra})


def link(src, dst, output=0):
    outs = connections.setdefault(src, {"main": []})["main"]
    while len(outs) <= output:
        outs.append([])
    outs[output].append({"node": dst, "type": "main", "index": 0})


def condition(left, right, op):
    return {"conditions": {"options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
                           "combinator": "and",
                           "conditions": [{"id": "c1", "leftValue": left, "rightValue": right, "operator": op}]},
            "options": {}}


def http(url, body=None):
    p = {"method": "POST", "url": url, "options": {"timeout": 1800000}}
    if body:
        p |= {"sendBody": True, "specifyBody": "json", "jsonBody": body}
    return p


def settings(field):
    return "$('Settings').first().json." + field


RESULT = "$('Wait for Teacher').first().json.body"
RUN = RESULT + ".run_id"


def save(name, filename, text, x, y):
    """Turn a string into a file and write it to disk."""
    node(f"{name} (file)", "convertToFile", 1.1,
         {"operation": "toText", "sourceProperty": "text", "options": {}}, x + 220, y)
    node(f"{name} (prepare)", "set", 3.4,
         {"assignments": {"assignments": [{"id": "a", "name": "text", "type": "string", "value": text}]},
          "options": {}}, x, y)
    node(name, "readWriteFile", 1,
         {"operation": "write", "fileName": f"={{{{ {settings('outputDir')} }}}}/{{{{ {RUN} }}}}{filename}",
          "options": {}}, x + 440, y)
    link(f"{name} (prepare)", f"{name} (file)")
    link(f"{name} (file)", name)


node("Start Webhook", "webhook", 2, {"httpMethod": "POST", "path": "study-start", "options": {}}, 0,
     webhookId="study-start")
node("Settings", "set", 3.4, {"assignments": {"assignments": [
    {"id": k, "name": k, "type": "string", "value": v} for k, v in [
        ("apiUrl", "http://127.0.0.1:8000"),
        ("fromEmail", "sender@example.com"),
        ("toEmail", "test.inbox@example.com"),
        ("outputDir", "/home/YOUR_USER/.n8n-files")]]}, "options": {}}, 220)
node("Generate Material", "httpRequest", 4.2, http(
    f"={{{{ {settings('apiUrl')} }}}}/runs",
    "={{ JSON.stringify({ topic: $('Start Webhook').first().json.body.topic, "
    "num_questions: $('Start Webhook').first().json.body.num_questions || 4, "
    "callback_url: $execution.resumeUrl }) }}"), 440)
node("Wait for Teacher", "wait", 1.1, {"resume": "webhook", "httpMethod": "POST", "options": {}}, 660,
     webhookId="study-wait")
node("Approved?", "if", 2.2, condition("={{ $json.body.status }}", "approved",
                                       {"type": "string", "operation": "equals"}), 880)
save("Store Approved Output", ".txt",
     f"={{{{ {RESULT}.content }}}}\n\nApproved by: {{{{ {RESULT}.approver }}}}", 1100, -120)
node("Send Email", "emailSend", 2.1, {
    "fromEmail": f"={{{{ {settings('fromEmail')} }}}}",
    "toEmail": f"={{{{ {settings('toEmail')} }}}}",
    "subject": f"=Study material: {{{{ {RESULT}.topic }}}} [STUDY-{{{{ {RUN} }}}}]",
    "emailFormat": "text",
    "text": f"={{{{ {RESULT}.content }}}}\n\nApproved by: {{{{ {RESULT}.approver }}}}\n"
            f"Reference: STUDY-{{{{ {RUN} }}}}",
    "options": {"appendAttribution": False}}, 1760, -120,
    credentials={"smtp": {"id": "studySmtp", "name": "Study SMTP"}})
node("Verify Receipt", "httpRequest", 4.2,
     http(f"={{{{ {settings('apiUrl')} }}}}/runs/{{{{ {RUN} }}}}/verify-email"), 1980, -120)
node("Received?", "if", 2.2, condition("={{ $json.received }}", "",
                                       {"type": "boolean", "operation": "true", "singleValue": True}), 2200, -120)
save("Record Delivery", ".delivery.json", "={{ JSON.stringify($json) }}", 2420, -200)
node("Delivery Failed", "stopAndError", 1,
     {"errorMessage": "Email was sent but not found in the test inbox"}, 2420, 0)
save("Record Rejection", ".rejected.json", "={{ JSON.stringify($json.body) }}", 1100, 220)

for a, b in [("Start Webhook", "Settings"), ("Settings", "Generate Material"),
             ("Generate Material", "Wait for Teacher"), ("Wait for Teacher", "Approved?"),
             ("Store Approved Output", "Send Email"), ("Send Email", "Verify Receipt"),
             ("Verify Receipt", "Received?")]:
    link(a, "Store Approved Output (prepare)" if b == "Store Approved Output" else b)
link("Approved?", "Store Approved Output (prepare)", 0)
link("Approved?", "Record Rejection (prepare)", 1)
link("Received?", "Record Delivery (prepare)", 0)
link("Received?", "Delivery Failed", 1)

out = Path(__file__).resolve().parent.parent / "n8n" / "workflow.json"
out.write_text(json.dumps({"id": "studyAssistant01", "name": "Study Material Generator", "nodes": nodes,
                           "connections": connections, "active": False,
                           "settings": {"executionOrder": "v1"}}, indent=2))
print(out)
