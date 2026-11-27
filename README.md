# Mirana Bot

Mirana Bot is a Telegram VPN storefront with a Persian web admin panel.
The bot and panel share the PostgreSQL database, wallet ledger, worker queue,
panel driver and database-driven menus.

## Install and update on Ubuntu

The release bundle installs Mirana with Docker Compose under `/opt/mirana`
on Ubuntu 22.04 or 24.04 LTS. Use a dedicated host with at least 1 GiB of RAM
plus swap and 3 GiB of free disk.

```bash
sha256sum -c mirana-0.4.2.run.sha256
sudo bash mirana-0.4.2.run
```

For a later release, transfer its bundle and run
`sudo botctl update /path/to/mirana-NEW_VERSION.run`. See the
[operations runbook](docs/RUNBOOK.md) for admin setup, the SSH tunnel,
backups, and the source release workflow.

## Local setup

Use Python 3.12 or later and a local PostgreSQL instance. Run the commands from
the project root. Create a separate database for development.

On Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

On Linux:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

For a fresh checkout, copy `.env.example` to `.env` and set `DATABASE_URL` to a
`postgresql+asyncpg://` URL for the development database. URL-encode any special
characters in the database credentials. `.env` is local and ignored by Git.
Process environment variables override values from the file.

Set `TELEGRAM_BOT_TOKEN` to the development bot's token for an authenticated
`getMe` check. Without a token, the check reports HTTP reachability. The check
connects directly by default and uses `TELEGRAM_PROXY_URL` only when configured.
`TELEGRAM_API_BASE_URL` can point to a custom Bot API server.

```text
python scripts/doctor.py
botctl migrate
botctl seed
botctl telegram-test
python -m app.main
```

The API listens on `127.0.0.1:8000` by default. Set `API_PORT` in `.env` if the
default port is in use. Open `/healthz` for process liveness and
`/readyz` for the result of a PostgreSQL query. A missing or unreachable database
returns `503` from `/readyz`. Both endpoints include `X-Request-ID`.

In a separate terminal with the virtual environment active, run:

```text
python -m app.jobs.worker
python scripts/check.py
```

The worker polls PostgreSQL and recovers expired claims. Later phases register
the handlers for orders, provisioning, notifications, and other business jobs.
Press Ctrl+C for a graceful stop.

Set `TEST_DATABASE_URL` in `.env` to a separate PostgreSQL database before
running the integration tests. Its role needs permission to create schemas.
Each test creates and removes a temporary schema in that database. The check
script runs Ruff, strict mypy, pytest, frontend lint and unit tests, and
dependency audits. The audits need network access.

`botctl config get LOG_LEVEL` shows a non-secret setting. `botctl config get
TELEGRAM_BOT_TOKEN` reports whether the token is set. `botctl config set
TELEGRAM_BOT_TOKEN` prompts without echo and writes to `.env`. Start a new API
or worker process to load changes. Set a Fernet key as `APP_ENCRYPTION_KEY`
before storing encrypted credentials. Keep that key with the environment's
secrets. The integration suite verifies migration downgrade and upgrade in a
temporary schema. Downgrading `0002_core` drops the Phase 1 tables and their data.

The doctor also checks Node LTS, Git, and Tesseract with Persian language data.
Set `POSTGRES_BIN_DIR` or `TESSERACT_PATH` when those tools are outside `PATH`.
Tesseract is required for OCR in Phase 6. Its absence is reported by the doctor
and the Phase 0 API and worker can still run.

## Telegram bot

In `.env`, set the development bot's `TELEGRAM_BOT_TOKEN` and the existing
`APP_ENCRYPTION_KEY`. Start polling from the project root:

```text
botctl migrate
botctl seed
python -m app.bot
```

In a private chat with the development bot, send `/start` or `/menu`. The menu
includes subscription purchase, service management, language, profile, support
and rules. Press Ctrl+C in the terminal to stop polling.

For the API process in webhook mode, set `TELEGRAM_MODE=webhook` and a random
`TELEGRAM_WEBHOOK_SECRET`. The API receives updates at `POST /tg/webhook` and
checks the Telegram secret header before reading the update. Register the URL
and matching secret on Telegram as part of deployment. The polling entry point
checks whether a webhook is already registered before starting.

## Test a subscription purchase

Use a dedicated 3x-ui v2.9.4 staging instance with an enabled VLESS or VMess
inbound. Its subscription listener must be reachable from the client that
will import the link. Keep a synthetic baseline client in the inbound.
In the local `.env`, set `APP_ENVIRONMENT=development` and
`ENABLE_DEV_PAYMENTS=true`. Install the updated dependencies, then run:

```text
python -m pip install -e ".[dev]"
botctl migrate
botctl seed
botctl panel add Staging --staging
botctl panel inbounds Staging
botctl dev seed-catalog Staging <inbound-id>
```

Supply the subscription base URL when registering the staging panel. Start
`python -m app.bot` and `python -m app.jobs.worker` in separate terminals. In
the bot, choose **Buy subscription**, select the demo plan and location, then
run `botctl dev mark-paid <order-id>` using the order number shown in Telegram.
The worker provisions the service and delivers the link, QR and connection
guide. The same command can simulate payment for a renewal, traffic addition
or duration addition from **My services**.

The development command requires both an enabled simulation flag and a
selected panel registered with `--staging`. Set `APP_ENVIRONMENT=production`
in production. Set the runtime setting `trial_plan_id` to a published,
zero-price trial plan to show the free trial button. The default cooldown is
720 hours. Set `bot_alert_chat_ids` to the authorized administrator chat IDs
to receive dead-letter alerts. Both settings are in the database.

## Test card transfers and the wallet

Install the updated Python dependencies, run `botctl migrate` and
`botctl seed`, and use the development bot with an isolated panel. For a fresh
database, `botctl payments setup` enrolls the owner with a password, an
authenticator and a private Telegram ID. Use `botctl payments bind-reviewer
<admin-id> <telegram-id>` for an existing admin. The bound administrator needs
the `payments.review` permission and must start the bot in private chat.

Run `botctl cards add --daily-limit <rials>` to configure a destination card.
The command prompts for the card number and fresh administrator credentials.
`botctl cards list` shows masked card numbers and IDs. Use
`botctl cards set-active <card-id>` to change availability for new payments.

Start `python -m app.bot` and `python -m app.jobs.worker` in separate terminals.
As a customer, select **Card transfer** from an order quote or **Top up wallet**
from the wallet. The bot displays the exact payment amount, card details and
deadline. Sending an image in the same chat attaches it to the selected
payment. **Pending payments** lets the customer select their payment again.
The reviewer receives the receipt in private chat and can reopen pending
receipts with `/reviews`. Approval confirms an order or credits the wallet.
The order quote also offers direct payment from the wallet.

Use synthetic images and a dedicated test configuration when practicing this
flow. With real transfers, check the destination account transaction before
approving the receipt. Receipt images stay encrypted in the database and are
available through authorized review in the bot.

## Verify and evaluate receipt OCR

Install Tesseract 5 with the `fas` and `eng` language data. Set
`TESSERACT_PATH` in the local environment if the executable is outside the
system path. Start the worker with `python -m app.jobs.worker`. The worker
processes new receipt uploads using the local Tesseract executable.
[Tesseract installation](https://tesseract-ocr.github.io/tessdoc/Installation.html)

The default mode is assisted review. Use `/reviews` in the reviewer's private
chat to see amounts, masked card evidence and risk reasons.
`botctl payments review-mode` selects manual, assisted or eligible automatic
approval. `botctl payments risk-policy` displays the current limits.
`botctl payments risk-policy ./policy.json` applies a complete policy with
defaults for omitted fields. Both mutations require administrator
authentication. The automatic approval limit starts at zero Rial.

For local evaluation, put labeled photos in an ignored folder alongside
`labels.json`. Each label contains the relative `file`, expected
`amount_rial`, 16-digit `destination`, ISO 8601 `window_start` and
`window_end` with timezone, and boolean `should_accept`. Place replay
and duplicate cases after their originals. For example:

```json
[
  {
    "file": "synthetic.png",
    "amount_rial": 500001,
    "destination": "9999999999990001",
    "window_start": "2026-11-24T10:48:00Z",
    "window_end": "2026-11-24T10:57:00Z",
    "should_accept": true
  }
]
```

Run `python scripts/receipt_eval.py .local/receipt-samples`. The script reports
aggregate accuracy, false accepts over negative labels and analysis failures.
It simulates an otherwise eligible account and uses a nonzero approval limit
for evaluation. Pass `--policy` to evaluate different limits.

## Web admin panel

From the repository root, install the pinned frontend dependencies with Node.js
22.13 or newer and build the interface.

```powershell
npm --prefix web ci
npm --prefix web run build
.\.venv\Scripts\python.exe -m app.main
```

On the development host, open `http://localhost:<API_PORT>/` directly in your
browser. The default port is `8000`. The address used for sign-in must match
`ADMIN_ORIGIN` when configured. Use `botctl create-owner` if you need to create
the first owner. Choose a password of 12–128 characters. On the localhost
development panel, sign in with that username and password and turn on
two-step verification later from **امنیت حساب** if desired. Scan the setup QR
with your authenticator, or open the manual key option, then enter the current
six-digit code. The first time you enable a factor, sign in again using that
factor. With a hosted admin origin or in production, `create-owner` includes
TOTP enrollment.

The panel uses the same origin for the page, fonts, API and receipt images.
FastAPI serves the Vite build from `web/dist` by default. Set `WEB_DIST_DIR`
when the build is installed elsewhere. For frontend development,
`npm --prefix web run dev` rebuilds the served files when they change.
Refresh the page after each rebuild.

Changes to bot labels, order and translations take effect the next time the
Telegram bot reads the menu. In the panel, open **منوساز ربات**, edit a label,
save it and check the Telegram preview. Drag a row by its handle or use its
up/down buttons to change the order.

To regenerate the tracked API types after changing the REST contract, run the
generator in the project virtual environment.

```powershell
.\.venv\Scripts\python.exe scripts/generate_admin_types.py
```

To run the browser test on Windows, build the frontend and use installed
Microsoft Edge. The test creates a temporary schema in `TEST_DATABASE_URL`,
starts a loopback FastAPI server, and removes the schema after the run.

```powershell
$env:MIRANA_RUN_BROWSER_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest backend/tests/integration/test_admin_web.py
Remove-Item Env:MIRANA_RUN_BROWSER_TESTS
```

## Operations and support

Run migrations, then restart the local API, bot and worker with the existing
Windows commands. The operations page shows queue counts, panel latency,
manual and automatic maintenance, and reconciliation reports.
The worker probes panels every two minutes and reconciles issued services and
wallet balances daily. Three consecutive failures mark a panel down and two
successes confirm recovery. Automatic maintenance activates when every panel
serving an enabled location is down. The operator's manual setting is managed
separately. Set the alert chat IDs in the panel for Telegram alerts.

Customers open and follow tickets through the Telegram support menu or
`/support`. The command remains available during automatic maintenance.
Authorized staff reply and change ticket status in the panel.
For broadcasts, choose the audience and scheduled Tehran time in the panel.
The recipient count is an estimate until the scheduled job takes a snapshot.
The report shows successful, failed, uncertain and cancelled deliveries.

The worker clears private receipt images seven days after approval or rejection
by default. Reviewable receipts, hashes, extracted evidence, payments and audit
records are retained. The image retention period is editable in the panel.

Database backups include the encrypted receipt payloads stored in PostgreSQL
and are themselves encrypted. The development default is `.local/backups`.
Set `BACKUP_DIR` for the primary archive and `BACKUP_SECONDARY_DIR` for
a second encrypted copy. Set `POSTGRES_BIN_DIR` if PostgreSQL client tools
are outside PATH. The worker runs nightly backups and accepts requests from
the panel. Archive retention defaults to 14 days. Older snapshots can contain
receipt images until those archives expire.

Restore an archive to a separate empty PostgreSQL database. Use the same
`APP_ENCRYPTION_KEY` that encrypted the archive.

```powershell
.\.venv\Scripts\python.exe scripts/restore_backup.py path\to\archive.mbak
```

The command prompts for the target database URL without echo and asks for
confirmation. It authenticates the file before restoring in one transaction.
The integration test creates disposable databases with a role that can create
databases. It verifies the restored schema and receipt, rejects tampering
and removes its temporary databases.

## Admin API

Run `botctl migrate` and `botctl seed`. Create the first owner with
`botctl create-owner`. An owner created by `botctl payments setup` can also
sign in using the enrolled credentials. Start the API with `python -m app.main`.

The private API is under `/api/admin`. Use `http://localhost:<API_PORT>` as
the development origin. Set `ADMIN_ORIGIN` to the exact HTTPS origin for
production. `ADMIN_IP_ALLOWLIST` accepts a JSON list of CIDR ranges. It
uses the ASGI peer address, so production proxy configuration must specify
the trusted proxy before forwarding addresses or HTTPS scheme.

1. Send `POST /api/admin/auth/login/start` with `username` and `password`.
   Include the exact `Origin` header. For an enrolled account, the response
   offers the available second factors and a short-lived challenge token.
   For an unenrolled owner on loopback development, it returns the session
   and sets the session cookie.
2. Send `POST /api/admin/auth/login/finish` with that token, `method` and
   either a one-time `code` or a serialized WebAuthn `credential`.
   Keep the secure session cookie. Send the response's `csrf_token` as
   `X-CSRF-Token` on authenticated writes. `GET /api/admin/auth/session`
   restores the current CSRF token after reload.
3. Authenticate again through `/api/admin/auth/step-up/start` to enable
   sensitive changes for five minutes. If the response contains a challenge,
   complete it with `/api/admin/auth/step-up/finish`. This includes card
   changes, refunds, wallet adjustments, role changes and security settings.
4. Fetch the authenticated contract from `GET /api/admin/openapi.json`.
   List endpoints accept `offset`, `limit`, `sort=newest|oldest` and the
   resource-specific filters described in the contract.

Passkey registration requires an elevated session.
Send the options from `/api/admin/auth/passkeys/start` to
`navigator.credentials.create()`, then submit its response to the
`/finish` endpoint. Login uses the returned authentication options with
`navigator.credentials.get()`. [WebAuthn guide](https://developer.mozilla.org/en-US/docs/Web/API/Web_Authentication_API)

The API supports authenticated receipt images, review and refund routes,
catalog and menu updates, role management and private events at
`/api/admin/events`. Save recovery codes when they are generated. Each
is consumed once as a second factor after password verification.
