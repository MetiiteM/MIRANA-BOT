# Mirana Bot

Mirana Bot is a Telegram VPN storefront with a web admin panel. The current
phases provide the API, PostgreSQL schema, wallet ledger, worker queue,
panel driver and the Telegram bot's database-driven menu.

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
script runs Ruff, strict mypy, tests, and the Python dependency audit. The audit
needs network access. Frontend checks run once `web/package.json` exists.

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
includes language, profile, support, rules and connection guide. The purchase,
services and wallet buttons display their placeholder text in Phase 3.
Press Ctrl+C in the terminal to stop polling.

For the API process in webhook mode, set `TELEGRAM_MODE=webhook` and a random
`TELEGRAM_WEBHOOK_SECRET`. The API receives updates at `POST /tg/webhook` and
checks the Telegram secret header before reading the update. Register the URL
and matching secret on Telegram as part of deployment. The polling entry point
checks whether a webhook is already registered before starting.
