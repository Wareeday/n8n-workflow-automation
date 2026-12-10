# Zapier to n8n migration — worked example

This is the Advanced-tier proof for the catalog: one real Zapier Zap,
mapped to its n8n equivalent, node by node. No Zapier account is needed
to follow it.

## The Zap (Zapier)

**"New Gmail → Add row to Sheets"**

| Zapier step | What it does |
|---|---|
| Trigger: New Email in Gmail | Fires when a mail arrives in the inbox |
| Filter: only continue if Subject exists | Skips mails with no subject |
| Action: Create Spreadsheet Row in Google Sheets | Appends the mail to a sheet |

What the Zap does NOT do: no classification, no duplicate check, no
notification, no task, no error handling. If Sheets is down, the Zap
fails silently and the mail is never logged.

## The n8n equivalent (Workflow 1 in this project)

| Zapier step | n8n node | What changes |
|---|---|---|
| Trigger: New Email in Gmail | Webhook — Email Intake (swap for a Gmail Trigger in production) | Same trigger, plus a webhook URL any form or forwarder can call |
| Filter: Subject exists | Classify Email (Code) + Is Email Valid? (If) | Also checks the sender, and classifies sales / support / billing / other in the same step |
| (nothing) | Check Duplicate + Already Seen? + Is Duplicate? | New: a re-delivered mail is skipped, so no second task |
| Action: Create Spreadsheet Row | Log Enquiry to Sheet (Google Sheets) | Same append, with category, source and status columns added |
| (nothing) | Send Slack Notification | New: the owner hears about it at once |
| (nothing) | Create Owner Task | New: a follow-up task with a 1-hour due time |
| (nothing) | Log Invalid Email (dead-letter) | New: bad mail is recorded, not lost |
| (nothing) | Error Handler workflow | New: any node that fails after 3 retries is logged + alerted |

## Cost and control

- Zapier: the trigger + filter + action use 2-3 tasks per mail, on a
  paid plan once the free tasks run out. The logic lives in Zapier.
- n8n: the same flow runs on n8n self-hosted or n8n Cloud free tier,
  the workflow JSON is in this repo, and every step is visible and
  editable. No per-mail task counting.

## How to migrate a Zap

1. List the Zap's trigger, filters and actions in a table like the one
   above.
2. Map each step to an n8n node. Triggers become Webhook / app Trigger
   nodes, filters become Code or If nodes, actions become HTTP / Sheets /
   Slack nodes.
3. Add the three things Zapier Zaps usually miss: validation before
   any write, a duplicate check, and an error handler with a
   dead-letter log.
4. Test with the mock server in this repo before pointing the flow at
   real accounts: `python3 tests/run_tests.py`.
