#!/usr/bin/env python3
"""
Mock apps server for the n8n Workflow Automation project.

Lets you run and test the n8n workflows WITHOUT real Gmail, Google Sheets,
Slack, CRM or enrichment accounts. The workflows point at this server by
setting API_BASE_URL to http://localhost:8766 (see .env.example).

Only the Python standard library is used — no pip installs needed:
    python3 mock-server/mock_apps.py --port 8766

Endpoints (all JSON)
--------------------
  GET  /health                                   -> {"status": "ok", ...}
  GET  /v1/enquiries/search?messageId=...        -> {"enquiry": {...}|null}
  POST /v1/enquiries/                            -> upsert enquiry (by messageId)
  POST /v1/tasks                                 -> create a follow-up task
  POST /v1/messages                              -> record a sent message
  GET  /api/enrich?email=...                     -> fake company info for a domain
  POST /sheets/append                            -> append a row (mock Google Sheets)
  GET  /sheets/<name>                            -> rows of a sheet
  POST /alerts                                   -> record an alert (mock Slack)
  GET  /alerts
  POST /control/fail                             -> {"endpoint": "/api/enrich", "times": 2}
  POST /control/fail-always                      -> permanent 500 until cleared
  POST /control/clear                            -> clear all failure rules
  GET  /state                                    -> full server state (for tests)
  POST /state/reset                              -> wipe all state

Auth: every /v1/* endpoint expects an `Authorization: Bearer <token>` header.
Any non-empty token is accepted; a missing one gets HTTP 401. Use a
placeholder such as YOUR_API_KEY.

Sheet rows are also written to CSV files under mock-server/data/ so you can
inspect them like a real spreadsheet: enquiries.csv, dead_letter.csv.
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

STATE = {
    "enquiries": {},     # messageId -> enquiry dict
    "messages": [],      # sent messages (confirmations)
    "tasks": [],         # follow-up tasks
    "sheets": {"enquiries": [], "dead_letter": []},
    "alerts": [],
    "fail_rules": [],    # [{"endpoint": str, "times": int|None}]
    "counters": {"enquiry": 0, "message": 0},
}

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SHEET_COLUMNS = {
    "enquiries": ["timestamp", "message_id", "sender_name", "sender_email",
                  "subject", "category", "source", "status", "notes"],
    "dead_letter": ["timestamp", "flow", "reason", "payload", "error"],
}


def new_id(prefix):
    STATE["counters"][prefix] = STATE["counters"].get(prefix, 0) + 1
    return f"{prefix}_{STATE['counters'][prefix]:04d}_{uuid.uuid4().hex[:6]}"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def append_sheet(name, row):
    sheet = STATE["sheets"].setdefault(name, [])
    full = {"timestamp": now_iso()}
    for col in SHEET_COLUMNS.get(name, []):
        if col != "timestamp":
            full[col] = row.get(col, "")
    for k, v in row.items():
        if k not in full:
            full[k] = v
    sheet.append(full)
    path = os.path.join(DATA_DIR, f"{name}.csv")
    os.makedirs(DATA_DIR, exist_ok=True)
    write_header = not os.path.exists(path)
    cols = SHEET_COLUMNS.get(name, list(full.keys()))
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if write_header:
            w.writeheader()
        w.writerow({c: full.get(c, "") for c in cols})
    return full


def should_fail(path):
    for rule in list(STATE["fail_rules"]):
        if path.startswith(rule["endpoint"]):
            if rule.get("times") is None:
                return True
            if rule["times"] > 0:
                rule["times"] -= 1
                return True
    return False


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[mock-apps] %s %s\n" % (self.command, self.path))

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {"_raw": raw.decode("utf-8", "replace")}

    def _auth_ok(self):
        auth = self.headers.get("Authorization", "")
        return auth.startswith("Bearer ") and len(auth) > 7

    def _check_failure(self, path):
        if should_fail(path):
            self._send(500, {"error": "Simulated upstream failure",
                             "message": "Mock apps server is failing this "
                                        "endpoint on purpose (see POST "
                                        "/control/fail)."})
            return True
        return False

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/health":
            return self._send(200, {"status": "ok", "service": "mock-apps",
                                    "time": now_iso()})

        if path == "/state":
            return self._send(200, {
                "enquiries": list(STATE["enquiries"].values()),
                "messages": STATE["messages"],
                "tasks": STATE["tasks"],
                "sheets": STATE["sheets"],
                "alerts": STATE["alerts"],
            })

        if path == "/alerts":
            return self._send(200, {"alerts": STATE["alerts"]})

        if path.startswith("/v1/enquiries/search"):
            mid = (query.get("messageId") or [""])[0]
            return self._send(200, {"enquiry": STATE["enquiries"].get(mid)})

        if path == "/api/enrich":
            if self._check_failure(path):
                return None
            email = (query.get("email") or [""])[0].strip().lower()
            domain = email.split("@")[-1] if "@" in email else ""
            if not domain:
                return self._send(400, {"error": "email is required"})
            # Deterministic fake company info, derived from the domain.
            company = domain.split(".")[0].replace("-", " ").title() + " Ltd"
            return self._send(200, {
                "email": email, "domain": domain, "company": company,
                "industry": "Small business", "employees": "11-50",
            })

        m = re.match(r"^/sheets/([^/]+)$", path)
        if m:
            name = m.group(1)
            return self._send(200, {"sheet": name,
                                    "rows": STATE["sheets"].get(name, [])})

        return self._send(404, {"error": "Unknown endpoint", "path": path})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        if path == "/control/fail":
            STATE["fail_rules"].append({
                "endpoint": body.get("endpoint", ""),
                "times": body.get("times", 1),
            })
            return self._send(200, {"ok": True, "fail_rules": STATE["fail_rules"]})

        if path == "/control/fail-always":
            STATE["fail_rules"].append({
                "endpoint": body.get("endpoint", ""), "times": None})
            return self._send(200, {"ok": True, "fail_rules": STATE["fail_rules"]})

        if path == "/control/clear":
            STATE["fail_rules"] = []
            return self._send(200, {"ok": True})

        if path == "/state/reset":
            STATE["enquiries"] = {}
            STATE["messages"] = []
            STATE["tasks"] = []
            STATE["sheets"] = {"enquiries": [], "dead_letter": []}
            STATE["alerts"] = []
            STATE["fail_rules"] = []
            STATE["counters"] = {"enquiry": 0, "message": 0}
            for name in SHEET_COLUMNS:
                p = os.path.join(DATA_DIR, f"{name}.csv")
                if os.path.exists(p):
                    os.remove(p)
            return self._send(200, {"ok": True, "state": "reset"})

        if path.startswith("/v1/") and not self._auth_ok():
            return self._send(401, {"error": "Unauthorized",
                                    "message": "Missing or invalid Bearer token."})

        if self._check_failure(path):
            return None

        if path == "/v1/enquiries/":
            mid = (body.get("messageId") or "").strip()
            if not mid:
                return self._send(400, {"error": "messageId is required"})
            existing = STATE["enquiries"].get(mid)
            if existing:
                existing.update(body)
                existing["updatedAt"] = now_iso()
                return self._send(200, {"enquiry": existing, "created": False})
            enquiry = dict(body)
            enquiry["id"] = new_id("enquiry")
            enquiry["createdAt"] = now_iso()
            enquiry["updatedAt"] = now_iso()
            STATE["enquiries"][mid] = enquiry
            return self._send(201, {"enquiry": enquiry, "created": True})

        if path == "/v1/tasks":
            if not body.get("title"):
                return self._send(400, {"error": "title is required"})
            task = {
                "id": f"task_{uuid.uuid4().hex[:8]}",
                "title": body.get("title", ""),
                "body": body.get("body", ""),
                "dueDate": body.get("dueDate", ""),
                "completed": False,
                "createdAt": now_iso(),
            }
            STATE["tasks"].append(task)
            return self._send(201, {"task": task})

        if path == "/v1/messages":
            if not body.get("message"):
                return self._send(400, {"error": "message text is required"})
            msg = {
                "id": new_id("message"),
                "to": body.get("to", ""),
                "type": body.get("type", "email"),
                "message": body["message"],
                "status": "delivered",
                "createdAt": now_iso(),
            }
            STATE["messages"].append(msg)
            return self._send(201, {"messageId": msg["id"], "message": msg})

        if path == "/sheets/append":
            name = (body.get("sheet") or "").strip().lower()
            row = body.get("row") or {}
            if name not in SHEET_COLUMNS:
                return self._send(400, {"error": f"Unknown sheet {name}",
                                        "known": list(SHEET_COLUMNS)})
            saved = append_sheet(name, row)
            return self._send(201, {"row": saved})

        if path == "/alerts":
            alert = {"id": f"alert_{uuid.uuid4().hex[:8]}",
                     "channel": body.get("channel", "slack"),
                     "text": body.get("text", ""),
                     "createdAt": now_iso()}
            STATE["alerts"].append(alert)
            return self._send(201, {"alert": alert})

        return self._send(404, {"error": "Unknown endpoint", "path": path})


def main():
    parser = argparse.ArgumentParser(description="Mock apps server")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    os.makedirs(DATA_DIR, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[mock-apps] listening on http://{args.host}:{args.port} "
          f"(data dir: {DATA_DIR})", flush=True)
    print("[mock-apps] GET /health to check, POST /state/reset to wipe state.",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[mock-apps] stopped.", flush=True)


if __name__ == "__main__":
    main()
