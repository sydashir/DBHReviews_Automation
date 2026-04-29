# DBH Review Payout Automation

Automates the monthly review payout pipeline for District Behavioral Health (DBH). Replaces a 4–6 hour manual process with a fully automated system that runs unattended on a schedule.

**Client:** District Behavioral Health
**Agency:** Hybrid Media Works
**Project Code:** DBH-RPA

---

## What It Does

Every month, ~60 DBH staff members send Google and Yelp review screenshots via SMS to a Google Voice number. This system:

1. Pulls all Voice-forwarded emails from Gmail for a given month
2. Classifies each message (image review / text review / new staff / noise / spam)
3. Runs Claude Vision on every screenshot to extract reviewer name, star rating, review text, and platform
4. Maps each sender phone number to a staff member via the staff registry
5. Applies qualification rules ($25 / $5 / $0) and enforces the 15-review monthly cap
6. Writes a structured row into each staff member's individual Google Sheet
7. The master sheet auto-updates via existing `IMPORTRANGE` formulas — no changes to master structure
8. Surfaces the top 3 review candidates to Jake via email for the $100 best review selection
9. On the 5th of each month: freezes completed tabs as static values and emails a PDF summary to Accounts Payable

New staff (unknown phone numbers) trigger an automated onboarding flow: sheet created from template, IMPORTRANGE added to master, operator notified for approval before any message is sent.

---

## Architecture

```
Google Voice (SMS Inbox)
        │  Native SMS → Email forwarding
        ▼
Gmail Inbox  [voice-noreply@google.com]
        │  Gmail API (OAuth 2.0)
        ▼
┌─────────────────────────┐
│     Gmail Puller        │  Fetch messages, download attachments,
│     (FR-1)              │  extract sender phone + timestamp
└────────────┬────────────┘
             │
             ▼
┌─────────────────────────┐
│  Message Classifier     │  image_review / text_review /
│  (FR-2)                 │  onboarding / noise / spam
└──────┬──────────────────┘
       │
   ┌───┴───────────────┐
   ▼                   ▼
Claude Vision      Text Parser
(FR-3)             (FR-4)
   └───────────────────┘
             │
             ▼ Unified ReviewEntry JSON
┌─────────────────────────┐
│   Staff Registry        │  Phone → StaffMember
│   Matcher (FR-5)        │  Unknown → Onboarding flow
└────────────┬────────────┘
             │
             ▼
┌─────────────────────────┐
│  Review Qualifier       │  $25 / $5 / $0 rules
│  + Facility Validator   │  Cap check, facility cross-match
│  (FR-6, FR-7)           │
└────────────┬────────────┘
             │
             ▼
┌─────────────────────────┐
│  Google Sheets Writer   │  Idempotent row append
│  (FR-8)                 │  Auto-creates month tabs
└────────────┬────────────┘
             │ IMPORTRANGE auto-pulls
             ▼
     Master Sheet (unchanged)
             │
             ▼
┌─────────────────────────┐
│  Best Review Emailer    │  Top 3 to Jake, waits for reply
│  (FR-10)                │  Auto-selects after 3 days
└─────────────────────────┘

[5th of month]
┌─────────────────────────┐
│  End-of-Month Finalizer │  Freeze tabs as values-only
│  (FR-11)                │  Create next month tab
└─────────────────────────┘  Email PDF to AP
```

---

## Prerequisites

- Python 3.11+
- A Google Cloud project with these APIs enabled:
  - Gmail API
  - Google Sheets API
  - Google Drive API
- OAuth 2.0 credentials for `integrations@districtbehavioralhealth.com`
- Anthropic API key

---

## Setup

### 1. Clone and create virtual environment

```bash
git clone https://github.com/sydashir/Reviews_Automation.git
cd Reviews_Automation

python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Open `.env` and fill in:

| Variable | Description |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key |
| `GOOGLE_CREDENTIALS_PATH` | Path to `credentials/credentials.json` (generated in step 3) |
| `MASTER_SHEET_ID` | `1Uci-g26Pv9KwGuAIH9XUKHGSjhnupMCslCAoRPoRYjA` (already set) |
| `JAKE_EMAIL` | jake@districtbehavioralhealth.com |
| `OPERATOR_EMAIL` | Your email for alerts and approvals |
| `TEMPLATE_SHEET_ID` | **Pending from Jake** — required for new staff onboarding |
| `AP_EMAIL` | **Pending from Jake** — required for end-of-month email |

### 3. Google OAuth (one-time)

1. Go to [Google Cloud Console](https://console.cloud.google.com) → your project → APIs & Services → Credentials
2. Create an **OAuth 2.0 Client ID** (type: Desktop app)
3. Download `client_secret.json` → place it in `credentials/`
4. Run the auth setup:

```bash
python scripts/setup_auth.py
```

This opens a browser for consent on `integrations@districtbehavioralhealth.com`. On completion, `credentials/credentials.json` is saved with a long-lived refresh token.

> **Never commit `credentials.json` or `client_secret.json` to git.** Both are in `.gitignore`.

### 4. Verify access

```bash
python -m src.main auth-check
```

Expected output:
```
✓ Gmail API
✓ Sheets API — master sheet accessible
✓ Anthropic API
```

### 5. Sync staff registry

```bash
python -m src.main sync-registry
```

This reads the master sheet and updates `config/staff_registry.json` with current staff names, sheet URLs, and sheet IDs.

**After syncing**, open `config/staff_registry.json` and manually add `phone_numbers` for each staff member. Look up their phone numbers in the Google Voice contacts for `integrations@districtbehavioralhealth.com`.

---

## Usage

### Run monthly pipeline

```bash
# Dry run — processes everything but writes nothing to sheets
python -m src.main run --month "Apr 2026"

# Live run — writes to all staff sheets
python -m src.main run --month "Apr 2026" --live
```

Dry run output is saved to `/tmp/dbh_dry_run_Apr_2026.json` for review.

### End-of-month finalization

Run on the 5th of each month:

```bash
# Dry run first
python -m src.main end-of-month --month "Apr 2026"

# Live
python -m src.main end-of-month --month "Apr 2026" --live
```

This freezes all completed month tabs as static values, creates the next month tab in the master sheet, and emails a PDF to Accounts Payable.

### Launch the dashboard

The dashboard is the primary interface for the accounts team. Start it with:

```bash
source venv/bin/activate
python3 dashboard.py
```

Or use the convenience script:

```bash
./start.sh
```

The dashboard opens automatically at **http://localhost:8000**.

**Dashboard tabs:**
- **Home** — Last run stats, API health (Gmail / Sheets / Anthropic)
- **Run Automation** — Trigger monthly run with dry-run toggle + live log stream
- **Review Viewer** — Browse extracted reviews for any month
- **Best Review** — AI-selected winner with accounts team override
- **Staff Registry** — Full staff table, editable phone numbers and sheet links
- **Logs** — Run history, CSV export, and **Unmatched Senders** (phone numbers that texted in but aren't in the registry, with "Assign to Staff" button)
- **Settings** — Payout rules, notification email

The sidebar **Test Mode** toggle controls whether writes go to the real sheets or the sandbox sheet. Keep it ON during testing; flip it OFF only for live month-end commits.

---

### Backfill historical months

```bash
python scripts/backfill_historical.py --month "Jan 2026" --dry-run
python scripts/backfill_historical.py --month "Feb 2026" --dry-run
python scripts/backfill_historical.py --month "Mar 2026" --dry-run
```

Use this to validate accuracy against Rashid's existing manual entries before going live.

---

## Configuration Files

### `config/staff_registry.json`

Maps each staff member to their phone numbers, facility, individual sheet ID, and master sheet row. Auto-populated by `sync-registry` but phone numbers must be added manually.

```json
{
  "name": "Marcus Harper",
  "display_name_master": "Marcus Harper (RR FV)",
  "facility": "RR FV",
  "facility_code": "RR_FV",
  "phone_numbers": ["+17145551234"],
  "individual_sheet_id": "SHEET_ID_HERE",
  "individual_sheet_url": "https://docs.google.com/spreadsheets/d/...",
  "master_sheet_row": 9,
  "status": "active"
}
```

### `config/facility_codes.json`

Maps facility short names to full names and codes. Update if new facilities are added.

### `config/spam_patterns.json`

Toll-free prefixes (833, 844, 855, 866, 877, 888), known spam numbers, and body keywords that trigger spam filtering before any Claude API call.

### `config/prompts/`

System prompts for Claude:
- `vision_extraction.txt` — instructions for extracting review data from screenshots
- `text_extraction.txt` — instructions for parsing plain text review messages
- `best_review_ranking.txt` — instructions for ranking top 3 candidates for Jake

---

## Payout Rules

| Condition | Payout |
|---|---|
| 5 stars + more than one sentence of review text | **$25** |
| 4 or 5 stars + blank / minimal text | **$5** |
| Under 4 stars | **$0** |
| Best review of the month (Jake confirms) | **+$100 bonus** |
| Reviews over the 15/month cap | Flagged, $0 |
| Family/friend reviews | Operator judgment — flagged |
| Not live (removed from Google/Yelp) | Operator judgment — flagged |

**Date rule:** The date recorded is always the date the staff member's text was received in Google Voice — never the date on the Google/Yelp review itself.

---

## Google Sheet Structure

### Master Sheet
Each row uses an `IMPORTRANGE` formula to pull the monthly payout total from the staff's individual sheet. This system **never writes directly to the master sheet** except when adding new staff rows.

### Individual Staff Sheet
Each staff member has their own sheet with one tab per month (e.g., `Mar 2026`):

| Column | Field |
|---|---|
| A | Review Name |
| B | Date (Notified) — MM/DD/YYYY |
| C | BU (e.g. GBP, Yelp) |
| D | Platform |
| E | Family Friend or Not |
| F | Not Live |
| G | Note |
| H | Sub-Total Payout |
| I | Best Review Award |
| J | Total Payout (formula) |
| K | Best Contender |

The `Review Counts` tab at cell `J8` holds the monthly total — this is what IMPORTRANGE pulls into the master.

---

## New Staff Onboarding

When a text arrives from an unknown phone number:

1. A new payout tracker sheet is created from the template
2. The sheet is added to the master with an IMPORTRANGE formula
3. The operator receives an email with the new sheet URL and the unknown phone number
4. The operator identifies the staff member, updates `staff_registry.json` with their name and facility, and sends them their facility review link + QR codes

Requires `TEMPLATE_SHEET_ID` and `HUMAN_IN_LOOP=true` in `.env`.

---

## Best Review Selection ($100 Bonus)

After monthly processing:

1. All 5-star reviews with text are ranked by `quality_score` (1–10, assigned by Claude Vision)
2. Top 3 candidates are emailed to Jake with full review text
3. Jake replies with `1`, `2`, or `3`
4. The winning staff member's sheet is updated with `$100` in the Best Review Award column
5. If Jake doesn't reply within `BEST_REVIEW_AUTO_SELECT_DAYS` days (default: 3), option 1 is auto-selected and the operator is notified

---

## Go-Live Sequence

| Month | Action |
|---|---|
| May 2026 | `DRY_RUN=true` — review JSON report, compare with Rashid's manual entries |
| June 2026 | `DRY_RUN=true` — confirm accuracy across all edge cases |
| July 2026 | `DRY_RUN=false` — go live |

Switch to live by setting `DRY_RUN=false` in `.env` or passing `--live` to the CLI.

---

## Deployment (Google Cloud)

```bash
# Build and push Docker image
docker build -t gcr.io/PROJECT_ID/dbh-review-automation:latest .
docker push gcr.io/PROJECT_ID/dbh-review-automation:latest

# Deploy to Cloud Run
gcloud run services replace deploy/cloud_run.yaml --region us-central1

# Create Cloud Scheduler jobs
gcloud scheduler jobs create http dbh-monthly-run \
  --schedule="0 9 1 * *" \
  --time-zone="America/Los_Angeles" \
  --uri="https://YOUR_CLOUD_RUN_URL/run-monthly" \
  --oidc-service-account-email="dbh-automation@PROJECT_ID.iam.gserviceaccount.com"
```

Store secrets in Google Secret Manager:
```bash
gcloud secrets create anthropic-api-key --data-file=<(echo $ANTHROPIC_API_KEY)
gcloud secrets create google-credentials --data-file=credentials/credentials.json
```

Update `deploy/cloud_run.yaml` with your actual `PROJECT_ID` before deploying.

---

## Monthly Cost Estimate

| Item | Cost |
|---|---|
| Google Cloud Run | ~$2–5 |
| Google Cloud Scheduler | ~$0.10 |
| Google APIs (Gmail, Sheets, Drive) | Free |
| Claude API (Vision + text) | ~$12–20 |
| **Total** | **~$15–25/month** |

---

## Pending Items from Jake

These must be resolved before certain features go live:

| Item | Blocks |
|---|---|
| Template sheet ID | New staff onboarding |
| Accounts Payable email | End-of-month finalization |
| Facility → Google review URL mapping | Welcome messages to new staff |
| QR code files per facility | Welcome messages to new staff |
| Google Cloud billing owner | Deployment |

---

## Known Edge Cases Handled

- Staff sends a photo of their phone screen (not a clean screenshot) — Claude flags confidence as `medium`
- Multiple reviews in one screenshot — Vision returns an array, each item processed independently
- 6 attachments in one thread (Jeffrey Robbins pattern) — all processed
- Review mentions wrong facility (Renaissance Recovery attribution error) — flagged with `facility_match=false`, still recorded
- Staff sends reviewer name only without screenshot — recorded with note, $0 payout until screenshot provided
- Re-running the same month — idempotency check by reviewer name + date prevents duplicates
- Staff at the 15-review cap — flagged, $0, included in run report
- Toll-free spam numbers (833/844/855/866/877/888) — filtered before any Claude API call
