# n8n Workflow Automation

**Enquiries stop getting lost between inbox, sheet and chat.** This system
takes enquiries in by email and by web form, sorts them, logs them to a
sheet, notifies the owner on Slack, and creates a follow-up task. If an
external call fails, it retries, logs the error, and alerts instead of
silently dropping the enquiry.

Built for Warda Masood — AI Automation Expert (Python, n8n, GoHighLevel).
This is the project behind the Upwork catalog item
*n8n Workflow Automation Built with Error Handling and Handover*
($150 / $350 / $750).

> **No real accounts needed to try it.** A mock apps server is included,
> so every flow can be tested locally for free — see [Testing](#testing).

## What it does

| Flow | Trigger | Result |
|---|---|---|
| **Email intake triage** | Webhook `POST /email-intake` (Gmail trigger in production) | Classify by keyword rules into sales / support / billing / other → skip duplicates → Sheet log → Slack notify → owner task. A reply marks the enquiry handled. |
| **Form / API sync** | Webhook `POST /form-submit` | Validate → enrich from a public API → upsert into Sheet → confirmation message to the submitter |
| **Bad email / bad form** | Missing sender/subject or name/email | Rejected, written to the dead-letter sheet — nothing half-created |
| **API failure** | Enrichment API fails | Retried 3×, then dead-letter row + Slack alert |

## Architecture

```
  email ──────►│ Workflow 1 │──► Google Sheets (Enquiries log)
  (webhook /   │ Email Triage│──► Slack webhook (notifications)
   Gmail)      └──────┬──────┘──► Task API (owner follow-up task)
                      │
  web form ───►│ Workflow 2 │──► Public API (enrichment)
  (webhook)    │ Form / API │──► Google Sheets (upsert)
               │   Sync     │──► Confirmation message
                      │
  any failure ─► Workflow 3: Error Handler (Error Trigger)
                      └─────────► dead-letter sheet + Slack alert
```

Full diagram with node lists: [`docs/architecture.md`](docs/architecture.md).
Zapier-to-n8n migration proof: [`docs/zapier-migration.md`](docs/zapier-migration.md).

## Project layout

```
n8n-workflow-automation/
├── README.md                    # this file
├── .env.example                 # copy to .env, fill in your keys
├── workflows/
│   ├── email-intake-triage.json # Workflow 1 — email triage
│   ├── form-api-sync.json       # Workflow 2 — form / API sync
│   ├── error-handler.json       # Workflow 3 — error handler
│   └── generate_workflows.py    # regenerates the JSONs above
├── mock-server/
│   ├── mock_apps.py             # mock Sheets + Slack + tasks + enrich API
│   └── data/                    # CSV mirrors of the mock sheets
├── tests/
│   ├── run_tests.py             # validates workflows + simulates all flows
│   ├── test-report.md           # last test run
│   ├── test_payloads/           # good/bad emails and forms
│   └── output/                  # state snapshots + sheet CSVs from tests
├── docs/
│   ├── architecture.md          # diagrams, node tables, env vars
│   └── zapier-migration.md      # one Zap mapped to n8n, node by node
└── demo/
    ├── demo-script.md           # 5-minute walkthrough
    └── sample-output/           # real outputs from a test run
```

## Setup (production, with real accounts)

1. **n8n** — any n8n instance (self-hosted or n8n Cloud). Free tier works.
2. **Import the workflows** — in n8n: Workflows → ⋯ → Import from File, pick
   the three JSONs in `workflows/`.
3. **Environment variables** — in n8n (Settings → Variables, or your
   hosting env), copy `.env.example` and fill in:
   - `API_BASE_URL` — your CRM / task API base URL
   - `API_KEY` — your API key for that service
   - `GOOGLE_SHEET_ID` — the log spreadsheet (create 2 tabs: `enquiries`,
     `dead_letter` — headers are in `docs/architecture.md`)
   - `SLACK_WEBHOOK_URL` — incoming-webhook URL for notifications and alerts
4. **Google Sheets** — connect your Google account in the Sheets nodes.
   On first import, open each Sheets node once and re-select the spreadsheet
   and tab (n8n needs to fetch the sheet schema; the column mapping is
   already defined).
5. **Gmail trigger** — in Workflow 1, swap the Webhook node for a Gmail
   trigger (Gmail Trigger node, on new message). The rest of the flow is
   unchanged: the Code node reads the same fields.
6. **Error workflow** — in each of the two main workflows: Settings →
   Error Workflow → select *Error Handler — n8n Workflow Automation*.
7. **Activate** — toggle both main workflows Active, and point your email
   forwarder / web form at the webhook URLs n8n shows
   (`https://<your-n8n>/webhook/email-intake` and
   `.../webhook/form-submit`).

## Testing

Everything below runs locally with **no accounts and no cost**.

```bash
# 1. Generate the workflow JSONs (only needed after editing the generator)
python3 workflows/generate_workflows.py

# 2. Start the mock apps server (stdlib only — nothing to install)
python3 mock-server/mock_apps.py --port 8766

# 3. In another terminal, run the full test suite
python3 tests/run_tests.py
# → checks passed, report in tests/test-report.md
```

The suite validates the workflow JSONs (nodes, connections, webhooks,
retries, error workflow, no real secrets) and then simulates every path
against the mock: sales email → classified + logged + notified + task,
reply → handled, duplicate → ignored, invalid email → dead-letter,
form → enriched + synced + confirmation, transient API failure → retry
recovers, permanent failure → dead-letter + alert, bad form → dead-letter.

> All names, phone numbers and email addresses in the test payloads,
> demo outputs and docs are fictional test data (e.g. `sara@example.com`).
> No real person's contact details appear anywhere in this project.

Try it by hand:

```bash
# classify + log a sales email
curl -X POST http://localhost:8766/v1/enquiries/ \
  -H "Authorization: Bearer TEST" -H "Content-Type: application/json" \
  -d '{"messageId":"msg-001","senderName":"Sara","senderEmail":"sara@example.com","subject":"Pricing for your automation plan","category":"sales","source":"email","status":"new"}'

# enrich a form submitter (fake company info from the domain)
curl -s "http://localhost:8766/api/enrich?email=ayesha@example.com"

# make the next 2 enrich calls fail — watch the retry recover
curl -X POST http://localhost:8766/control/fail \
  -H "Content-Type: application/json" \
  -d '{"endpoint":"/api/enrich","times":2}'

# see everything that happened
curl -s http://localhost:8766/state | python3 -m json.tool
```

## Demo walkthrough

See [`demo/demo-script.md`](demo/demo-script.md) — a 5-minute script with
the exact commands and what to show on screen, plus real sample outputs in
`demo/sample-output/`.

## Error handling (the selling point)

- **Retries:** every HTTP/Sheets node retries 3 times, 5 seconds apart.
- **Validation:** emails without a sender or subject, and forms without a
  name or email, are rejected *before* any API call, and written to the
  dead-letter sheet.
- **Duplicates:** an email with a messageId already seen is skipped, so a
  re-delivered mail never creates a second task.
- **Failure branch:** if enrichment returns nothing, the workflow logs
  the failure to the dead-letter sheet and sends a Slack alert.
- **Error workflow:** anything that fails after retries lands in the
  Error Handler workflow (Error Trigger), which logs + alerts.
- **Dead-letter log:** every failure is a row in the `dead_letter` sheet
  with flow, reason, payload and error — so nothing is ever lost silently.
- **Handover:** every workflow has a READ ME note, and the test suite
  documents exactly what was verified, so a team can run it without the
  builder.

## What a client needs to provide

- Google Sheets access for the log spreadsheet (or a CRM to sync into)
- Their Slack webhook for notifications and alerts
- Their follow-up message text (defaults are included and editable)
- One or two example emails and a form to test with

## License

MIT — free to use and adapt.
