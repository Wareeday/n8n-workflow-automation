#!/usr/bin/env python3
"""Generate the three n8n workflow JSON files for the n8n Workflow Automation project.

Run:  python3 generate_workflows.py
Writes: workflows/email-intake-triage.json
        workflows/form-api-sync.json
        workflows/error-handler.json

Design notes (kept in sync with README.md):
- All external calls go through HTTP Request nodes with retryOnFail
  (maxTries 3, 5s between tries). A dedicated Error Trigger workflow
  catches anything that still fails.
- Webhooks answer immediately (responseMode "onReceived") so the caller
  never waits on downstream steps.
- Environment variables used inside the workflows (set in n8n):
  API_BASE_URL, GOOGLE_SHEET_ID, SLACK_WEBHOOK_URL.
  API_BASE_URL points at the client's CRM / task API in production, and
  at the mock server (http://localhost:8766) for local testing.
- Classification in Workflow 1 is keyword rules, not an LLM call, so the
  Starter and Standard tiers work with no AI cost. The Email Triage AI
  Agent is a separate catalog item and is not part of this build.
"""
import json
import os
import uuid

OUT = os.path.dirname(os.path.abspath(__file__))


def nid():
    return str(uuid.uuid4())


def webhook_id(workflow_key, path):
    """Deterministic webhookId so the production webhook URL is stable
    across regenerations."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL,
                          f"n8n-workflow-automation:{workflow_key}:{path}"))


def node(name, ntype, type_version, x, y, params, extra=None):
    n = {
        "parameters": params,
        "id": nid(),
        "name": name,
        "type": ntype,
        "typeVersion": type_version,
        "position": [x, y],
    }
    if extra:
        n.update(extra)
    return n


RETRY = {"retryOnFail": True, "maxTries": 3, "waitBetweenTries": 5000}


def http_node(name, x, y, method, url, json_body=None, auth=True):
    params = {
        "method": method,
        "url": url,
        "authentication": "none",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Content-Type", "value": "application/json"},
            ]
        },
        "options": {"timeout": 10000},
    }
    if auth:
        params["headerParameters"]["parameters"].insert(0, {
            "name": "Authorization",
            "value": "=Bearer {{ $env.API_KEY }}",
        })
    if json_body is not None:
        params["sendBody"] = True
        params["specifyBody"] = "json"
        params["jsonBody"] = json_body
    return node(name, "n8n-nodes-base.httpRequest", 4.2, x, y, params,
                extra=dict(RETRY))


def slack_node(name, x, y, text_expr):
    """Failure / info alert via a Slack incoming-webhook URL (no credentials).
    text_expr is plain text (may contain {{ }} templates); it is quoted
    into the JSON body here."""
    params = {
        "method": "POST",
        "url": "= {{ $env.SLACK_WEBHOOK_URL }}",
        "authentication": "none",
        "sendHeaders": True,
        "headerParameters": {
            "parameters": [
                {"name": "Content-Type", "value": "application/json"},
            ]
        },
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={\n  \"text\": \"" + text_expr.replace('"', '\\"') + "\"\n}",
        "options": {"timeout": 10000},
    }
    return node(name, "n8n-nodes-base.httpRequest", 4.2, x, y, params,
                extra=dict(RETRY))


SHEET_COLUMNS = {
    "enquiries": ["timestamp", "message_id", "sender_name", "sender_email",
                  "subject", "category", "source", "status", "notes"],
    "dead_letter": ["timestamp", "flow", "reason", "payload", "error"],
}


def sheet_node(name, x, y, sheet_name, values):
    cols = SHEET_COLUMNS[sheet_name]
    schema = [
        {"id": c, "displayName": c, "required": False,
         "defaultMatch": False, "display": True, "type": "string",
         "canBeUsedToMatch": True}
        for c in cols
    ]
    params = {
        "resource": "sheet",
        "operation": "append",
        "documentId": {
            "__rl": True,
            "value": "={{ $env.GOOGLE_SHEET_ID }}",
            "mode": "url",
            "cachedResultUrl": "",
            "cachedResultName": "",
        },
        "sheetName": {
            "__rl": True,
            "value": sheet_name,
            "mode": "list",
            "cachedResultUrl": "",
            "cachedResultName": "",
        },
        "columns": {
            "mappingMode": "defineBelow",
            "value": values,
            "matchingColumns": ["timestamp"],
            "schema": schema,
        },
        "options": {},
    }
    return node(name, "n8n-nodes-base.googleSheets", 4, x, y, params,
                extra=dict(RETRY))


def if_node(name, x, y, conditions, combinator="and"):
    params = {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "",
                        "typeValidation": "loose"},
            "conditions": conditions,
            "combinator": combinator,
        },
        "looseTypeValidation": True,
    }
    return node(name, "n8n-nodes-base.if", 2.2, x, y, params)


def bool_cond(left):
    return {"id": nid(), "leftValue": left, "rightValue": "",
            "operator": {"type": "boolean", "operation": "true",
                         "name": "filter.operator.boolean.true"}}


def str_cond(left, operation, right):
    return {"id": nid(), "leftValue": left, "rightValue": right,
            "operator": {"type": "string", "operation": operation,
                         "name": f"filter.operator.string.{operation}"}}


def conn(name, *outputs):
    return {name: {"main": [[{"node": n, "type": "main", "index": i}
                             for (n, i) in out] for out in outputs]}}


def workflow(name, nodes, connections):
    return {
        "name": name,
        "nodes": nodes,
        "connections": connections,
        "active": False,
        "settings": {"executionOrder": "v1"},
        "staticData": None,
        "pinData": {},
    }


def sticky(x, y, content):
    return node("READ ME", "n8n-nodes-base.stickyNote", 1, x, y,
                {"content": content, "height": 260, "width": 420,
                 "color": 4})


# ===========================================================================
# Workflow 1 — Email Intake Triage
# webhook -> classify (keyword rules) -> validate -> dedupe -> sheet ->
# Slack notify -> owner task. A reply marks the enquiry handled.
# ===========================================================================

w1 = []
w1.append(sticky(240, 20,
    "## n8n Workflow Automation — email intake triage\n"
    "Email in (webhook) -> classify by keyword rules into sales / support / "
    "billing / other -> validate -> skip duplicates -> Sheet log -> Slack "
    "notify -> owner task. A reply marks the enquiry handled.\n"
    "Set env vars in n8n first: API_BASE_URL, API_KEY, GOOGLE_SHEET_ID, "
    "SLACK_WEBHOOK_URL. In production, swap the Webhook node for a Gmail "
    "trigger; the rest of the flow is unchanged."))
w1.append(node("Webhook — Email Intake", "n8n-nodes-base.webhook", 2, 240, 300,
               {"httpMethod": "POST", "path": "email-intake",
                "responseMode": "onReceived", "responseCode": 200,
                "responseData": "firstEntryJson", "options": {}},
               extra={"webhookId": webhook_id("intake", "email-intake")}))
w1.append(node("Classify Email", "n8n-nodes-base.code", 2, 460, 300,
               {"mode": "runOnceForAllItems",
                "jsCode": """// Classify an incoming email with keyword rules and validate it.
// A mail is valid when it has a sender email AND a subject.
// Category: sales / support / billing / other, by keywords in the
// subject + body. A reply (inReplyTo set, or subject starting Re:)
// marks the enquiry handled instead of new.
// NOTE: the Webhook node nests the posted JSON under `body`.
const input = $input.first().json;
const mail = { ...input, ...(input.body || {}) };
const senderEmail = (mail.senderEmail || '').trim().toLowerCase();
const senderName = (mail.senderName || '').trim();
const subject = (mail.subject || '').trim();
const body = mail.bodyText || mail.body || '';
const text = (subject + ' ' + body).toLowerCase();
const valid = Boolean(senderEmail) && Boolean(subject);
const isReply = Boolean(mail.inReplyTo) || /^re:/i.test(subject);
const salesWords = ['price', 'pricing', 'quote', 'cost', 'buy', 'purchase', 'demo', 'trial', 'plan'];
const supportWords = ['help', 'broken', 'not working', 'error', 'bug', 'issue', 'problem', 'support', 'fix'];
const billingWords = ['invoice', 'payment', 'billing', 'refund', 'charge', 'receipt', 'subscription'];
let category = 'other';
if (salesWords.some(w => text.includes(w))) category = 'sales';
else if (supportWords.some(w => text.includes(w))) category = 'support';
else if (billingWords.some(w => text.includes(w))) category = 'billing';
return [{ json: {
  ...mail,
  senderEmail, senderName, subject,
  messageId: mail.messageId || '',
  category,
  status: isReply ? 'handled' : 'new',
  valid,
  reason: valid ? '' : 'missing senderEmail or subject',
} }];"""}))
w1.append(if_node("Is Email Valid?", 680, 300,
                  [bool_cond("={{ $json.valid }}")]))
w1.append(sheet_node("Log Invalid Email", 900, 60, "dead_letter", {
    "timestamp": "={{ $now.toISO() }}",
    "flow": "email-intake",
    "reason": "={{ $json.reason }}",
    "payload": "={{ JSON.stringify($json) }}",
    "error": "validation failed",
}))
w1.append(http_node(
    "Check Duplicate", 900, 300, "GET",
    "= {{ $env.API_BASE_URL + '/v1/enquiries/search?messageId=' + $json.messageId }}"))
w1.append(node("Already Seen?", "n8n-nodes-base.code", 2, 1120, 300,
               {"mode": "runOnceForAllItems",
                "jsCode": """// True when this messageId is already in the enquiries store.
// The GET returns { enquiry: {...} } or { enquiry: null }.
const data = $input.first().json;
const seen = Boolean(data.enquiry);
return [{ json: { seen } }];"""}))
w1.append(if_node("Is Duplicate?", 1340, 300,
                  [bool_cond("={{ $json.seen }}")]))
w1.append(sheet_node("Log Enquiry to Sheet", 1560, 300, "enquiries", {
    "timestamp": "={{ $now.toISO() }}",
    "message_id": "={{ $('Classify Email').first().json.messageId }}",
    "sender_name": "={{ $('Classify Email').first().json.senderName }}",
    "sender_email": "={{ $('Classify Email').first().json.senderEmail }}",
    "subject": "={{ $('Classify Email').first().json.subject }}",
    "category": "={{ $('Classify Email').first().json.category }}",
    "source": "email",
    "status": "={{ $('Classify Email').first().json.status }}",
    "notes": "={{ $('Classify Email').first().json.category + ' enquiry, ' + $('Classify Email').first().json.status }}",
}))
w1.append(slack_node("Send Slack Notification", 1780, 300,
                     "New {{ $('Classify Email').first().json.category }} enquiry from {{ $('Classify Email').first().json.senderName }} ({{ $('Classify Email').first().json.senderEmail }}): {{ $('Classify Email').first().json.subject }}"))
w1.append(http_node(
    "Create Owner Task", 2000, 300, "POST",
    "= {{ $env.API_BASE_URL + '/v1/tasks' }}",
    json_body="={\n"
              "  \"title\": \"Follow up: {{ $('Classify Email').first().json.subject }}\",\n"
              "  \"body\": \"{{ $('Classify Email').first().json.category }} enquiry from {{ $('Classify Email').first().json.senderName }} ({{ $('Classify Email').first().json.senderEmail }}). Reply within 1 business hour.\",\n"
              "  \"dueDate\": \"{{ $now.plus(1, 'hour').toISO() }}\"\n}"))

c1 = {}
c1.update(conn("Webhook — Email Intake", [("Classify Email", 0)]))
c1.update(conn("Classify Email", [("Is Email Valid?", 0)]))
c1.update(conn("Is Email Valid?", [("Check Duplicate", 0)],
              [("Log Invalid Email", 0)]))
c1.update(conn("Check Duplicate", [("Already Seen?", 0)]))
c1.update(conn("Already Seen?", [("Is Duplicate?", 0)]))
# Is Duplicate? true = already seen, flow ends (no node). false = new.
c1.update(conn("Is Duplicate?", [],
              [("Log Enquiry to Sheet", 0)]))
c1.update(conn("Log Enquiry to Sheet", [("Send Slack Notification", 0)]))
c1.update(conn("Send Slack Notification", [("Create Owner Task", 0)]))

wf1 = workflow("n8n Workflow Automation — Email Intake Triage", w1, c1)

# ===========================================================================
# Workflow 2 — Form / API Sync
# webhook -> validate -> enrich from a public API -> upsert to Sheet ->
# confirmation message. Enrichment failure goes to dead-letter + alert.
# ===========================================================================

w2 = []
w2.append(sticky(240, 20,
    "## n8n Workflow Automation — form / API sync\n"
    "Form in (webhook) -> validate -> enrich from a public API -> upsert "
    "into the Sheet -> confirmation message to the submitter.\n"
    "Env vars: API_BASE_URL, API_KEY, GOOGLE_SHEET_ID, SLACK_WEBHOOK_URL. "
    "The enrich step uses a public API (domain -> company info). Swap the "
    "URL for the client's real enrichment API; the flow is unchanged."))
w2.append(node("Webhook — Form Submit", "n8n-nodes-base.webhook", 2, 240, 300,
               {"httpMethod": "POST", "path": "form-submit",
                "responseMode": "onReceived", "responseCode": 200,
                "responseData": "firstEntryJson", "options": {}},
               extra={"webhookId": webhook_id("form", "form-submit")}))
w2.append(node("Validate Form", "n8n-nodes-base.code", 2, 460, 300,
               {"mode": "runOnceForAllItems",
                "jsCode": """// A form submission is valid when it has a name AND an email.
// NOTE: the Webhook node nests the posted JSON under `body`.
const input = $input.first().json;
const form = { ...input, ...(input.body || {}) };
const name = (form.name || '').trim();
const email = (form.email || '').trim().toLowerCase();
const valid = Boolean(name) && Boolean(email);
return [{ json: {
  ...form,
  name, email,
  phone: (form.phone || '').replace(/[\\s\\-()]/g, ''),
  message: (form.message || '').trim(),
  valid,
  reason: valid ? '' : 'missing name or email',
} }];"""}))
w2.append(if_node("Is Form Valid?", 680, 300,
                  [bool_cond("={{ $json.valid }}")]))
w2.append(sheet_node("Log Invalid Form", 900, 60, "dead_letter", {
    "timestamp": "={{ $now.toISO() }}",
    "flow": "form-sync",
    "reason": "={{ $json.reason }}",
    "payload": "={{ JSON.stringify($json) }}",
    "error": "validation failed",
}))
w2.append(http_node(
    "Enrich from API", 900, 300, "GET",
    "= {{ $env.API_BASE_URL + '/api/enrich?email=' + $json.email }}"))
w2.append(if_node("Enrichment OK?", 1120, 300,
                  [str_cond("= {{ $json.company }}", "notEmpty", "")]))
w2.append(sheet_node("Log Enrichment Failure", 1340, 60, "dead_letter", {
    "timestamp": "={{ $now.toISO() }}",
    "flow": "form-sync",
    "reason": "enrichment returned no company",
    "payload": "={{ JSON.stringify($('Validate Form').first().json) }}",
    "error": "enrichment failed",
}))
w2.append(slack_node("Send Enrichment Alert", 1560, 60,
                     "Form sync: enrichment failed for {{ $('Validate Form').first().json.email }}. Check the dead-letter sheet."))
w2.append(sheet_node("Upsert to Sheet", 1340, 300, "enquiries", {
    "timestamp": "={{ $now.toISO() }}",
    "message_id": "={{ 'form-' + $json.email }}",
    "sender_name": "={{ $('Validate Form').first().json.name }}",
    "sender_email": "={{ $('Validate Form').first().json.email }}",
    "subject": "={{ 'Form enquiry: ' + ($('Validate Form').first().json.message || '').slice(0, 80) }}",
    "category": "sales",
    "source": "web-form",
    "status": "synced",
    "notes": "={{ 'enriched: ' + $json.company + ' (' + $json.domain + ')' }}",
}))
w2.append(http_node(
    "Send Confirmation", 1560, 300, "POST",
    "= {{ $env.API_BASE_URL + '/v1/messages' }}",
    json_body="={\n"
              "  \"to\": \"{{ $('Validate Form').first().json.email }}\",\n"
              "  \"type\": \"email\",\n"
              "  \"message\": \"Hi {{ $('Validate Form').first().json.name }}, thanks for getting in touch. We got your message and will reply within 1 business day.\"\n}"))

c2 = {}
c2.update(conn("Webhook — Form Submit", [("Validate Form", 0)]))
c2.update(conn("Validate Form", [("Is Form Valid?", 0)]))
c2.update(conn("Is Form Valid?", [("Enrich from API", 0)],
              [("Log Invalid Form", 0)]))
c2.update(conn("Enrich from API", [("Enrichment OK?", 0)]))
c2.update(conn("Enrichment OK?", [("Upsert to Sheet", 0)],
              [("Log Enrichment Failure", 0)]))
c2.update(conn("Log Enrichment Failure", [("Send Enrichment Alert", 0)]))
c2.update(conn("Upsert to Sheet", [("Send Confirmation", 0)]))

wf2 = workflow("n8n Workflow Automation — Form / API Sync", w2, c2)

# ===========================================================================
# Workflow 3 — Error handler: catches failures from the other two workflows
# (set as the Error Workflow in each workflow's Settings in n8n)
# ===========================================================================

w3 = []
w3.append(sticky(240, 20,
    "## Error handler — n8n Workflow Automation\n"
    "Set this as the Error Workflow (Settings) of the two main workflows. "
    "Any node that fails after its 3 retries lands here: the error is "
    "logged to the dead-letter sheet and an alert is sent."))
w3.append(node("Error Trigger", "n8n-nodes-base.errorTrigger", 1, 240, 300,
               {}))
w3.append(node("Format Error", "n8n-nodes-base.code", 2, 460, 300,
               {"mode": "runOnceForAllItems",
                "jsCode": """// The Error Trigger gives us the failed execution's details.
const e = $input.first().json;
return [{ json: {
  workflow: e.workflow?.name || 'unknown workflow',
  node: e.execution?.lastNodeExecuted || 'unknown node',
  message: e.execution?.error?.message || e.message || 'unknown error',
  at: new Date().toISOString(),
} }];"""}))
w3.append(sheet_node("Log to Dead-Letter Sheet", 680, 300, "dead_letter", {
    "timestamp": "={{ $now.toISO() }}",
    "flow": "={{ $json.workflow }}",
    "reason": "={{ $json.node }} failed",
    "payload": "={{ JSON.stringify($json) }}",
    "error": "={{ $json.message }}",
}))
w3.append(slack_node("Send Failure Alert", 900, 300,
                     "n8n automation error in {{ $('Format Error').first().json.workflow }} at node {{ $('Format Error').first().json.node }}: {{ $('Format Error').first().json.message }}"))

c3 = {}
c3.update(conn("Error Trigger", [("Format Error", 0)]))
c3.update(conn("Format Error", [("Log to Dead-Letter Sheet", 0)]))
c3.update(conn("Log to Dead-Letter Sheet", [("Send Failure Alert", 0)]))

wf3 = workflow("Error Handler — n8n Workflow Automation", w3, c3)

# ===========================================================================
# Write files
# ===========================================================================

os.makedirs(OUT, exist_ok=True)
for fname, wf in [("email-intake-triage.json", wf1),
                  ("form-api-sync.json", wf2),
                  ("error-handler.json", wf3)]:
    path = os.path.join(OUT, fname)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(wf, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {path} ({len(wf['nodes'])} nodes)")

for fname in ["email-intake-triage.json", "form-api-sync.json",
              "error-handler.json"]:
    with open(os.path.join(OUT, fname), encoding="utf-8") as f:
        wf = json.load(f)
    names = {n["name"] for n in wf["nodes"]}
    for src, outs in wf["connections"].items():
        assert src in names, f"{fname}: connection from unknown node {src}"
        for out_list in outs["main"]:
            for link in out_list:
                assert link["node"] in names, (
                    f"{fname}: {src} -> unknown node {link['node']}")
    print(f"OK {fname}: {len(wf['nodes'])} nodes, "
          f"{len(wf['connections'])} connected, all links valid")
print("All workflow files valid.")
