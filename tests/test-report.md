# Test report — n8n Workflow Automation

Run: 2026-12-08 11:40 UTC
Result: **51/51 checks passed**

## Checks

- [x] workflow JSON parses: email-intake-triage.json — 11 nodes
- [x] all nodes well-formed in email-intake-triage.json
- [x] all connections valid in email-intake-triage.json
- [x] webhook has path in email-intake-triage.json: Webhook — Email Intake — email-intake
- [x] retryOnFail set on email-intake-triage.json: Log Invalid Email — maxTries=3
- [x] retryOnFail set on email-intake-triage.json: Check Duplicate — maxTries=3
- [x] retryOnFail set on email-intake-triage.json: Log Enquiry to Sheet — maxTries=3
- [x] retryOnFail set on email-intake-triage.json: Send Slack Notification — maxTries=3
- [x] retryOnFail set on email-intake-triage.json: Create Owner Task — maxTries=3
- [x] workflow JSON parses: form-api-sync.json — 11 nodes
- [x] all nodes well-formed in form-api-sync.json
- [x] all connections valid in form-api-sync.json
- [x] webhook has path in form-api-sync.json: Webhook — Form Submit — form-submit
- [x] retryOnFail set on form-api-sync.json: Log Invalid Form — maxTries=3
- [x] retryOnFail set on form-api-sync.json: Enrich from API — maxTries=3
- [x] retryOnFail set on form-api-sync.json: Log Enrichment Failure — maxTries=3
- [x] retryOnFail set on form-api-sync.json: Send Enrichment Alert — maxTries=3
- [x] retryOnFail set on form-api-sync.json: Upsert to Sheet — maxTries=3
- [x] retryOnFail set on form-api-sync.json: Send Confirmation — maxTries=3
- [x] workflow JSON parses: error-handler.json — 5 nodes
- [x] all nodes well-formed in error-handler.json
- [x] all connections valid in error-handler.json
- [x] retryOnFail set on error-handler.json: Log to Dead-Letter Sheet — maxTries=3
- [x] retryOnFail set on error-handler.json: Send Failure Alert — maxTries=3
- [x] error-handler workflow has an Error Trigger
- [x] no real secrets in project files — only placeholders used
- [x] T1 sales email: classified as sales — sales
- [x] T1 sales email: 1 enquiry stored
- [x] T1 sales email: 1 row in enquiries sheet
- [x] T1 sales email: Slack notification sent
- [x] T1 sales email: owner task created
- [x] T2 reply email: status is handled — handled
- [x] T2 reply email: sheet row shows handled
- [x] T3 duplicate email: detected as duplicate
- [x] T3 duplicate email: still 1 sheet row, 1 task, 1 alert — rows=1 tasks=1 alerts=1
- [x] T4 invalid email: rejected as invalid
- [x] T4 invalid email: no enquiry stored
- [x] T4 invalid email: dead-letter row written
- [x] T4 invalid email: no task created
- [x] T5 form sync: enriched with a company — Example Ltd
- [x] T5 form sync: sheet row status synced
- [x] T5 form sync: confirmation message sent — messages=1
- [x] T6 transient failure: retry succeeded on 3rd attempt — attempts=3
- [x] T6 transient failure: no dead-letter row
- [x] T7 persistent failure: 3 attempts, then gave up — attempts=3
- [x] T7 persistent failure: dead-letter row written
- [x] T7 persistent failure: failure alert recorded — n8n automation error in Form / API Sync at node Enrich from 
- [x] T7 persistent failure: no confirmation sent
- [x] T8 bad form: rejected as invalid
- [x] T8 bad form: dead-letter row written
- [x] T8 bad form: no enquiry stored

## What was actually tested

- Workflow JSONs: parsed and structurally validated (nodes, connections, webhooks, retries, error workflow).
- Flow paths: simulated step-by-step against the mock apps server, using the same order and retry policy as the n8n nodes (maxTries 3).
- Failure paths: transient 500s (retry recovers) and permanent 500s (dead-letter + alert).

## Honest limits

- These tests simulate the flows; they do NOT execute n8n itself. Run the workflows in real n8n against the mock before publishing (see README.md).
- Google Sheets and Slack are mocked: the Sheets node writes are simulated by POST /sheets/append and alerts by POST /alerts. In production the real Sheets/Slack nodes run.
- The Gmail trigger is a webhook in this build: swap it for a Gmail trigger in production; the rest is unchanged.

## Evidence

- `tests/output/final-state-t8.json` — mock server state after the last scenario.
- `tests/output/*.csv` — the mock Sheet logs.
