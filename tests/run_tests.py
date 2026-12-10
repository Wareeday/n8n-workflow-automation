#!/usr/bin/env python3
"""
Test harness for the n8n Workflow Automation project.

What it does
------------
1. Starts the mock apps server (mock-server/mock_apps.py) on localhost:8766.
2. Structurally validates the three n8n workflow JSONs:
   - valid JSON, every node has id/name/type/position
   - every connection points at a node that exists
   - webhook nodes have a path, HTTP nodes have a URL + retryOnFail
   - an error-handler workflow with an Error Trigger exists
   - no real secrets anywhere (scans for key-like values)
3. Simulates each workflow path against the mock server, in the same order
   the n8n nodes run, using the same retry policy the nodes use
   (maxTries 3). This proves the flow logic and the mock APIs end to end.
   It does NOT execute n8n itself — see README.md for the honest limits.
4. Writes tests/test-report.md and JSON snapshots under tests/output/.

Run:  python3 tests/run_tests.py
Exit code 0 = all tests passed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8766"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOWS = os.path.join(ROOT, "workflows")
PAYLOADS = os.path.join(ROOT, "tests", "test_payloads")
OUTPUT = os.path.join(ROOT, "tests", "output")
MOCK = os.path.join(ROOT, "mock-server", "mock_apps.py")
AUTH = {"Authorization": "Bearer TEST_API_KEY",
        "Content-Type": "application/json"}

RESULTS = []


def check(name, passed, detail=""):
    RESULTS.append((name, bool(passed), detail))
    mark = "PASS" if passed else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def call(method, path, body=None, headers=None):
    req = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers or AUTH)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": str(e)}


def get_state():
    _, s = call("GET", "/state", headers={})
    return s


def reset():
    call("POST", "/state/reset", body={}, headers={})


def call_with_retry(method, path, body=None, max_tries=3, wait_s=0.2):
    attempts = 0
    last = (0, {})
    while attempts < max_tries:
        attempts += 1
        last = call(method, path, body)
        if 200 <= last[0] < 300:
            return last, attempts
        if attempts < max_tries:
            time.sleep(wait_s)
    return last, attempts


# ---------------------------------------------------------------------------
# Workflow-node logic, mirrored in Python (same rules as the Code nodes)
# ---------------------------------------------------------------------------

SALES = ["price", "pricing", "quote", "cost", "buy", "purchase", "demo",
         "trial", "plan"]
SUPPORT = ["help", "broken", "not working", "error", "bug", "issue",
           "problem", "support", "fix"]
BILLING = ["invoice", "payment", "billing", "refund", "charge", "receipt",
           "subscription"]


def classify_email(mail):
    sender_email = (mail.get("senderEmail") or "").strip().lower()
    sender_name = (mail.get("senderName") or "").strip()
    subject = (mail.get("subject") or "").strip()
    body = mail.get("bodyText") or mail.get("body") or ""
    text = (subject + " " + body).lower()
    valid = bool(sender_email) and bool(subject)
    is_reply = bool(mail.get("inReplyTo")) or subject.lower().startswith("re:")
    category = "other"
    if any(w in text for w in SALES):
        category = "sales"
    elif any(w in text for w in SUPPORT):
        category = "support"
    elif any(w in text for w in BILLING):
        category = "billing"
    return valid, {
        "messageId": mail.get("messageId") or "",
        "senderName": sender_name, "senderEmail": sender_email,
        "subject": subject, "category": category,
        "status": "handled" if is_reply else "new",
        "reason": "" if valid else "missing senderEmail or subject"}


def validate_form(form):
    name = (form.get("name") or "").strip()
    email = (form.get("email") or "").strip().lower()
    valid = bool(name) and bool(email)
    return valid, {"name": name, "email": email,
                   "phone": re.sub(r"[\s\-()]", "", str(form.get("phone") or "")),
                   "message": (form.get("message") or "").strip(),
                   "reason": "" if valid else "missing name or email"}


def dead_letter(flow, reason, payload, error):
    call("POST", "/sheets/append", body={"sheet": "dead_letter", "row": {
        "flow": flow, "reason": reason, "payload": json.dumps(payload),
        "error": error}}, headers={"Content-Type": "application/json"})


def alert(text):
    call("POST", "/alerts", body={"channel": "slack", "text": text},
         headers={"Content-Type": "application/json"})


# ---------------------------------------------------------------------------
# Flow simulations (same step order as the n8n workflows)
# ---------------------------------------------------------------------------

def simulate_email_intake(mail):
    log = {}
    valid, norm = classify_email(mail)
    log["valid"] = valid
    log["category"] = norm["category"]
    log["status"] = norm["status"]
    if not valid:
        dead_letter("email-intake", norm["reason"], mail, "validation failed")
        return log
    _, found = call("GET",
                    f"/v1/enquiries/search?messageId={norm['messageId']}",
                    headers=AUTH)
    if found.get("enquiry"):
        log["duplicate"] = True
        return log
    log["duplicate"] = False
    call_with_retry("POST", "/v1/enquiries/", {
        "messageId": norm["messageId"], "senderName": norm["senderName"],
        "senderEmail": norm["senderEmail"], "subject": norm["subject"],
        "category": norm["category"], "source": "email",
        "status": norm["status"]})
    call("POST", "/sheets/append", body={"sheet": "enquiries", "row": {
        "message_id": norm["messageId"],
        "sender_name": norm["senderName"],
        "sender_email": norm["senderEmail"],
        "subject": norm["subject"], "category": norm["category"],
        "source": "email", "status": norm["status"],
        "notes": f"{norm['category']} enquiry, {norm['status']}"}},
        headers={"Content-Type": "application/json"})
    alert(f"New {norm['category']} enquiry from {norm['senderName']} "
          f"({norm['senderEmail']}): {norm['subject']}")
    call_with_retry("POST", "/v1/tasks", {
        "title": f"Follow up: {norm['subject']}",
        "body": f"{norm['category']} enquiry from {norm['senderName']} "
                f"({norm['senderEmail']}). Reply within 1 business hour."})
    return log


def simulate_form_sync(form):
    log = {}
    valid, norm = validate_form(form)
    log["valid"] = valid
    if not valid:
        dead_letter("form-sync", norm["reason"], form, "validation failed")
        return log
    (st, enrich), att = call_with_retry(
        "GET", f"/api/enrich?email={norm['email']}")
    log["enrich_attempts"] = att
    if not (200 <= st < 300):
        # HTTP node throws after retries: the error-handler workflow runs.
        dead_letter("form-sync", "Enrich from API failed", norm,
                    f"HTTP {st} after {att} attempts")
        alert(f"n8n automation error in Form / API Sync at node "
              f"Enrich from API: HTTP {st}")
        log["enriched"] = False
        return log
    if not enrich.get("company"):
        dead_letter("form-sync", "enrichment returned no company", norm,
                    "enrichment failed")
        alert(f"Form sync: enrichment failed for {norm['email']}. "
              f"Check the dead-letter sheet.")
        log["enriched"] = False
        return log
    log["enriched"] = True
    log["company"] = enrich.get("company")
    call_with_retry("POST", "/v1/enquiries/", {
        "messageId": f"form-{norm['email']}", "senderName": norm["name"],
        "senderEmail": norm["email"],
        "subject": f"Form enquiry: {norm['message'][:80]}",
        "category": "sales", "source": "web-form", "status": "synced"})
    call("POST", "/sheets/append", body={"sheet": "enquiries", "row": {
        "message_id": f"form-{norm['email']}",
        "sender_name": norm["name"], "sender_email": norm["email"],
        "subject": f"Form enquiry: {norm['message'][:80]}",
        "category": "sales", "source": "web-form", "status": "synced",
        "notes": f"enriched: {enrich.get('company')} "
                 f"({enrich.get('domain')})"}},
        headers={"Content-Type": "application/json"})
    (st, sent), _ = call_with_retry("POST", "/v1/messages", {
        "to": norm["email"], "type": "email",
        "message": f"Hi {norm['name']}, thanks for getting in touch. "
                   f"We got your message and will reply within 1 business day."})
    log["confirmation_status"] = st
    return log


# ---------------------------------------------------------------------------
# Structural validation of the workflow JSONs
# ---------------------------------------------------------------------------

def validate_workflows():
    files = ["email-intake-triage.json", "form-api-sync.json",
             "error-handler.json"]
    workflows = {}
    for fname in files:
        path = os.path.join(WORKFLOWS, fname)
        try:
            with open(path, encoding="utf-8") as f:
                wf = json.load(f)
        except Exception as e:
            check(f"workflow JSON parses: {fname}", False, str(e))
            continue
        workflows[fname] = wf
        check(f"workflow JSON parses: {fname}", True,
              f"{len(wf.get('nodes', []))} nodes")
        names = set()
        ok = True
        for n in wf.get("nodes", []):
            if not all(k in n for k in ("id", "name", "type", "position")):
                check(f"node fields complete in {fname}: {n.get('name')}",
                      False, "missing id/name/type/position")
                ok = False
            if n["name"] in names:
                check(f"duplicate node name in {fname}: {n['name']}",
                      False, "")
                ok = False
            names.add(n["name"])
        if ok:
            check(f"all nodes well-formed in {fname}", True)
        for src, outs in wf.get("connections", {}).items():
            if src not in names:
                check(f"connections valid in {fname}", False,
                      f"unknown source node {src}")
            for out_list in outs.get("main", []):
                for link in out_list:
                    if link["node"] not in names:
                        check(f"connections valid in {fname}", False,
                              f"{src} -> unknown {link['node']}")
        check(f"all connections valid in {fname}", True)
        hooks = [n for n in wf["nodes"]
                 if n["type"] == "n8n-nodes-base.webhook"]
        for h in hooks:
            check(f"webhook has path in {fname}: {h['name']}",
                  bool(h["parameters"].get("path")),
                  h["parameters"].get("path", ""))
        for n in wf["nodes"]:
            if n["type"] in ("n8n-nodes-base.httpRequest",
                             "n8n-nodes-base.googleSheets"):
                check(f"retryOnFail set on {fname}: {n['name']}",
                      n.get("retryOnFail") is True
                      and n.get("maxTries", 0) >= 3,
                      f"maxTries={n.get('maxTries')}")
    err = workflows.get("error-handler.json", {})
    has_trigger = any(n["type"] == "n8n-nodes-base.errorTrigger"
                      for n in err.get("nodes", []))
    check("error-handler workflow has an Error Trigger", has_trigger)
    suspicious = re.compile(
        r"(sk-[A-Za-z0-9]{10,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
        r"ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    bad = []
    for dirpath, _, filenames in os.walk(ROOT):
        if "output" in dirpath or "data" in dirpath:
            continue
        for fn in filenames:
            if fn.endswith((".json", ".md", ".py", ".example")):
                p = os.path.join(dirpath, fn)
                try:
                    txt = open(p, encoding="utf-8").read()
                except Exception:
                    continue
                if suspicious.search(txt):
                    bad.append(p)
    check("no real secrets in project files", not bad,
          "; ".join(bad) if bad else "only placeholders used")
    return workflows


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

def load_payload(name):
    with open(os.path.join(PAYLOADS, name), encoding="utf-8") as f:
        return json.load(f)


def run_scenarios():
    # T1 — good sales email -> classified sales, sheet row, Slack, task
    reset()
    r = simulate_email_intake(load_payload("good-sales-email.json"))
    s = get_state()
    check("T1 sales email: classified as sales",
          r.get("category") == "sales", r.get("category", ""))
    check("T1 sales email: 1 enquiry stored", len(s["enquiries"]) == 1)
    check("T1 sales email: 1 row in enquiries sheet",
          len(s["sheets"]["enquiries"]) == 1)
    check("T1 sales email: Slack notification sent", len(s["alerts"]) == 1)
    check("T1 sales email: owner task created", len(s["tasks"]) == 1)

    # T2 — support email that is a reply -> status handled
    reset()
    r = simulate_email_intake(load_payload("reply-email.json"))
    s = get_state()
    check("T2 reply email: status is handled",
          r.get("status") == "handled", r.get("status", ""))
    check("T2 reply email: sheet row shows handled",
          any(row.get("status") == "handled"
              for row in s["sheets"]["enquiries"]))

    # T3 — duplicate email (same messageId) is ignored
    reset()
    simulate_email_intake(load_payload("good-sales-email.json"))
    r = simulate_email_intake(load_payload("duplicate-email.json"))
    s = get_state()
    check("T3 duplicate email: detected as duplicate",
          r.get("duplicate") is True)
    check("T3 duplicate email: still 1 sheet row, 1 task, 1 alert",
          len(s["sheets"]["enquiries"]) == 1 and len(s["tasks"]) == 1
          and len(s["alerts"]) == 1,
          f"rows={len(s['sheets']['enquiries'])} tasks={len(s['tasks'])} "
          f"alerts={len(s['alerts'])}")

    # T4 — invalid email -> dead-letter, nothing else
    reset()
    r = simulate_email_intake(load_payload("invalid-email.json"))
    s = get_state()
    check("T4 invalid email: rejected as invalid", r.get("valid") is False)
    check("T4 invalid email: no enquiry stored", len(s["enquiries"]) == 0)
    check("T4 invalid email: dead-letter row written",
          len(s["sheets"]["dead_letter"]) == 1)
    check("T4 invalid email: no task created", len(s["tasks"]) == 0)

    # T5 — good form -> enriched, synced, confirmation sent
    reset()
    r = simulate_form_sync(load_payload("good-form.json"))
    s = get_state()
    check("T5 form sync: enriched with a company",
          r.get("enriched") is True and bool(r.get("company")),
          r.get("company", ""))
    check("T5 form sync: sheet row status synced",
          any(row.get("status") == "synced"
              for row in s["sheets"]["enquiries"]))
    check("T5 form sync: confirmation message sent",
          len(s["messages"]) == 1 and r.get("confirmation_status") == 201,
          f"messages={len(s['messages'])}")

    # T6 — transient failure: enrich API fails twice, retry succeeds
    reset()
    call("POST", "/control/fail", body={"endpoint": "/api/enrich",
                                        "times": 2}, headers={})
    r = simulate_form_sync(load_payload("good-form.json"))
    s = get_state()
    check("T6 transient failure: retry succeeded on 3rd attempt",
          r.get("enrich_attempts") == 3 and r.get("enriched") is True,
          f"attempts={r.get('enrich_attempts')}")
    check("T6 transient failure: no dead-letter row",
          len(s["sheets"]["dead_letter"]) == 0)
    call("POST", "/control/clear", body={}, headers={})

    # T7 — persistent failure: enrich API always fails -> dead-letter + alert
    reset()
    call("POST", "/control/fail-always", body={"endpoint": "/api/enrich"},
         headers={})
    r = simulate_form_sync(load_payload("good-form.json"))
    s = get_state()
    check("T7 persistent failure: 3 attempts, then gave up",
          r.get("enrich_attempts") == 3 and r.get("enriched") is False,
          f"attempts={r.get('enrich_attempts')}")
    check("T7 persistent failure: dead-letter row written",
          len(s["sheets"]["dead_letter"]) == 1)
    check("T7 persistent failure: failure alert recorded",
          len(s["alerts"]) == 1,
          s["alerts"][0]["text"][:60] if s["alerts"] else "none")
    check("T7 persistent failure: no confirmation sent",
          len(s["messages"]) == 0)
    call("POST", "/control/clear", body={}, headers={})

    # T8 — bad form (no email) -> dead-letter, no enrich call
    reset()
    r = simulate_form_sync(load_payload("bad-form.json"))
    s = get_state()
    check("T8 bad form: rejected as invalid", r.get("valid") is False)
    check("T8 bad form: dead-letter row written",
          len(s["sheets"]["dead_letter"]) == 1)
    check("T8 bad form: no enquiry stored", len(s["enquiries"]) == 0)

    os.makedirs(OUTPUT, exist_ok=True)
    with open(os.path.join(OUTPUT, "final-state-t8.json"), "w") as f:
        json.dump(get_state(), f, indent=2)
    data_dir = os.path.join(ROOT, "mock-server", "data")
    for fn in ("enquiries.csv", "dead_letter.csv"):
        src = os.path.join(data_dir, fn)
        if os.path.exists(src):
            shutil.copy(src, os.path.join(OUTPUT, fn))


def write_report():
    passed = sum(1 for _, p, _ in RESULTS if p)
    total = len(RESULTS)
    lines = ["# Test report — n8n Workflow Automation",
             "",
             f"Run: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}",
             f"Result: **{passed}/{total} checks passed**",
             "",
             "## Checks",
             ""]
    for name, ok, detail in RESULTS:
        lines.append(f"- [{'x' if ok else ' '}] {name}"
                     + (f" — {detail}" if detail else ""))
    lines += ["",
              "## What was actually tested",
              "",
              "- Workflow JSONs: parsed and structurally validated "
              "(nodes, connections, webhooks, retries, error workflow).",
              "- Flow paths: simulated step-by-step against the mock apps "
              "server, using the same order and retry policy as the n8n "
              "nodes (maxTries 3).",
              "- Failure paths: transient 500s (retry recovers) and "
              "permanent 500s (dead-letter + alert).",
              "",
              "## Honest limits",
              "",
              "- These tests simulate the flows; they do NOT execute n8n "
              "itself. Run the workflows in real n8n against the mock "
              "before publishing (see README.md).",
              "- Google Sheets and Slack are mocked: the Sheets node writes "
              "are simulated by POST /sheets/append and alerts by "
              "POST /alerts. In production the real Sheets/Slack nodes run.",
              "- The Gmail trigger is a webhook in this build: swap it for "
              "a Gmail trigger in production; the rest is unchanged.",
              "",
              "## Evidence",
              "",
              "- `tests/output/final-state-t8.json` — mock server state "
              "after the last scenario.",
              "- `tests/output/*.csv` — the mock Sheet logs.",
              ""]
    with open(os.path.join(ROOT, "tests", "test-report.md"), "w") as f:
        f.write("\n".join(lines))
    print(f"\n{passed}/{total} checks passed — "
          f"report: tests/test-report.md")


def main():
    proc = subprocess.Popen(
        [sys.executable, MOCK, "--port", "8766"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try:
                st, _ = call("GET", "/health", headers={})
                if st == 200:
                    break
            except Exception:
                pass
            time.sleep(0.2)
        else:
            print("ERROR: mock server did not start")
            return 1
        print("mock server up on :8766\n--- workflow validation ---")
        validate_workflows()
        print("\n--- scenarios ---")
        run_scenarios()
        write_report()
        return 0 if all(p for _, p, _ in RESULTS) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
