# Demo walkthrough — n8n Workflow Automation (5 minutes)

## 0. Start the mock server (30 seconds)

```bash
python3 mock-server/mock_apps.py --port 8766
python3 tests/run_tests.py
```

Show the test report: all checks passed.

## 1. A sales email arrives (1 minute)

Post the good sales email payload to the mock state, or show the test
run: Sara asks for pricing and a demo. The flow classifies it as
"sales", logs it to the enquiries sheet, sends a Slack notification,
and creates an owner task. Show the sheet row in
`tests/output/enquiries.csv` and the task in `tests/output/final-state-t8.json`.

## 2. A reply is handled, a duplicate is ignored (1 minute)

A reply from the same sender gets status "handled" instead of "new".
Sending the same messageId again creates nothing new: still 1 sheet
row, 1 task, 1 alert. Show test T2 and T3 in `tests/test-report.md`.

## 3. A web form syncs with enrichment (1 minute)

Ayesha submits the form. The flow enriches her email domain to a
company name, upserts the row to the sheet with status "synced", and
sends her a confirmation message. Show test T5.

## 4. Failure does not lose the enquiry (1.5 minutes)

Set the enrich API to fail twice: the retry recovers on the 3rd
attempt (test T6). Set it to fail always: after 3 attempts the flow
writes a dead-letter row and sends a Slack alert, and sends no
confirmation (test T7). Nothing is half-created.

## 5. Handover (30 seconds)

Point at the READ ME notes in each workflow, the architecture doc, and
the Zapier migration doc. A team can import the three JSONs, set four
env vars, and run it.
