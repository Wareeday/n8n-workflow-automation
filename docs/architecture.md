# Architecture — n8n Workflow Automation

## Flows

```
  email ──────►│ Workflow 1 │──► Google Sheets (enquiries)
  (webhook /   │ Email Triage│──► Slack webhook (notify)
   Gmail)      └──────┬──────┘──► Task API (owner task)
                      │
  web form ───►│ Workflow 2 │──► Public API (enrich)
  (webhook)    │ Form / API │──► Google Sheets (upsert)
               │   Sync     │──► Confirmation message
                      │
  any failure ─► Workflow 3: Error Handler (Error Trigger)
                      └─────────► dead-letter sheet + Slack alert
```

## Workflow 1 — Email Intake Triage

| Step | Node | Type |
|---|---|---|
| 1 | Webhook — Email Intake | Webhook, POST /email-intake |
| 2 | Classify Email | Code — keyword rules, validation, reply detection |
| 3 | Is Email Valid? | If — senderEmail + subject present |
| 4a | Log Invalid Email | Google Sheets — dead_letter |
| 4b | Check Duplicate | HTTP GET /v1/enquiries/search?messageId= |
| 5 | Already Seen? | Code — enquiry found or not |
| 6 | Is Duplicate? | If — true ends the flow, false continues |
| 7 | Log Enquiry to Sheet | Google Sheets — enquiries |
| 8 | Send Slack Notification | HTTP POST Slack webhook |
| 9 | Create Owner Task | HTTP POST /v1/tasks |

Classification keywords: sales (price, pricing, quote, cost, buy,
purchase, demo, trial, plan), support (help, broken, not working, error,
bug, issue, problem, support, fix), billing (invoice, payment, billing,
refund, charge, receipt, subscription). Anything else is "other".
A reply (inReplyTo set, or subject starting "Re:") gets status "handled".

## Workflow 2 — Form / API Sync

| Step | Node | Type |
|---|---|---|
| 1 | Webhook — Form Submit | Webhook, POST /form-submit |
| 2 | Validate Form | Code — name + email required |
| 3 | Is Form Valid? | If |
| 4a | Log Invalid Form | Google Sheets — dead_letter |
| 4b | Enrich from API | HTTP GET /api/enrich?email= |
| 5 | Enrichment OK? | If — company present |
| 6a | Log Enrichment Failure | Google Sheets — dead_letter |
| 6b | Send Enrichment Alert | HTTP POST Slack webhook |
| 7 | Upsert to Sheet | Google Sheets — enquiries, status synced |
| 8 | Send Confirmation | HTTP POST /v1/messages |

## Workflow 3 — Error Handler

| Step | Node | Type |
|---|---|---|
| 1 | Error Trigger | Error Trigger |
| 2 | Format Error | Code — workflow, node, message |
| 3 | Log to Dead-Letter Sheet | Google Sheets — dead_letter |
| 4 | Send Failure Alert | HTTP POST Slack webhook |

Set this as the Error Workflow in the Settings of Workflows 1 and 2.

## Environment variables

| Variable | Used for |
|---|---|
| API_BASE_URL | CRM / task API base URL (mock: http://localhost:8766) |
| API_KEY | Bearer token for the API |
| GOOGLE_SHEET_ID | Log spreadsheet id |
| SLACK_WEBHOOK_URL | Slack incoming-webhook URL |

## Sheets

Tabs: `enquiries` and `dead_letter`.

enquiries columns: timestamp, message_id, sender_name, sender_email,
subject, category, source, status, notes.

dead_letter columns: timestamp, flow, reason, payload, error.
