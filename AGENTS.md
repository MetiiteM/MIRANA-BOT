# AGENTS.md: Working Agreement for Codex

This file is loaded at the start of every task. Follow it strictly. If a rule here conflicts with a prompt, stop and ask.

## 1. Project in one paragraph
A Telegram bot that sells VPN subscriptions automatically, plus a full web admin panel that manages the bot (plans, users, orders, payments, menus, texts, settings). It talks to VPN panels through a driver layer. The first driver is **3x-ui (MHSanaei) v2.9.4**. Owner uses it personally and may later let 1-2 other people use it, so: single-tenant now, but never hardcode personal data and always keep admins, roles and permissions separated.

Read `docs/SPEC.md` (what and why) and `docs/ROADMAP.md` (order of work) before changing anything. Work **only on the phase/task the user names**.

## 2. Environments and distribution
- **Dev host:** Windows Server located in Iran (Codex runs here through VS Code). Everything must run **natively** here: Python, PostgreSQL, Node. No Docker needed in dev.
- **Production host:** a **foreign Linux server running Ubuntu** (22.04, 24.04, or 26.04 LTS, or 26.10). Deployed with **Docker Compose** from a private tagged Git checkout. The self-extracting bundle remains an offline option (see SPEC section 16).
- Because dev is Windows and prod is Linux, all code must be **cross-platform**: `pathlib` only, LF line endings (`.gitattributes`), no OS-specific commands inside app code, no `uvloop` on Windows. Dev tooling is **Python scripts** (`scripts/*.py`) so it runs everywhere. The only shell script is the Linux `install.sh` inside the bundle.
- **Networking:** the dev host reaches Telegram directly. Still keep an optional outbound proxy (`TELEGRAM_PROXY_URL`, SOCKS5/HTTP) and an optional Telegram API base URL setting, off by default. Never hardcode network assumptions.
- **No Redis.** Queue, locks and rate limits use PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED`, advisory locks) or in-process structures.
- **Private project:** release tags may be published to an owner-approved private Git remote. The server uses read-only checkout credentials. Source installs fetch the selected tag and build dependencies. Bundle installs need only package and image downloads.
- Reverse proxy and automatic HTTPS: **Caddy** (a container in production).
- The host operator manages firewall rules. The installer and domain commands must leave host and provider firewalls under operator control.
- Timestamps: store **UTC**, display `Asia/Tehran`, show Jalali dates in UI and bot.
- **Production access rule:** the owner may have given Codex SSH access to the production server. **Never connect to, deploy to, or change production unless the current prompt explicitly says so.** Never run destructive remote commands.

## 3. Stack (fixed; do not swap without asking)
- Python 3.12+, `uv` or `pip` + `venv`, `ruff`, `mypy` (strict on `app/`), `pytest`, `pytest-asyncio`
- Bot: **aiogram 3** (webhook mode in prod, polling in dev)
- API: **FastAPI** + Pydantic v2
- DB: **PostgreSQL** with **SQLAlchemy 2 (async, `asyncpg` driver)** and **Alembic**. (psycopg async is problematic on Windows event loops; use asyncpg.)
- HTTP client: `httpx`
- Auth: `argon2-cffi`, `pyotp` (TOTP), `webauthn` (passkeys)
- Image/OCR: Pillow, OpenCV (headless), Tesseract (`fas`+`eng`) behind an `OcrProvider` interface
- CLI/TUI: `typer` + `rich` + `textual` for the `miranabot` terminal tool (also the admin recovery path)
- Web UI: **React + Vite + TypeScript**, TanStack Query, Tailwind, shadcn/ui, RTL-first, self-hosted fonts (Vazirmatn). No external CDNs at runtime.

## 4. Repo layout
```
AGENTS.md
docs/            SPEC.md, ROADMAP.md, DECISIONS.md, CHANGELOG.md
backend/
  app/
    core/        config, logging, db, security, clock, errors
    models/      SQLAlchemy models
    schemas/     Pydantic schemas
    services/    business logic (orders, ledger, provisioning, receipts, audit, settings, notifications)
    panels/      base.py, registry.py, xui/, (marzban/, remnawave/ later)
    payments/    base.py, card_to_card/, (crypto/ later)
    bot/         dispatcher, handlers, middlewares, menu_engine, texts
    api/         routers, deps, auth
    jobs/        queue, workers, schedules
    cli/         `miranabot`: Typer commands + Textual terminal panel (see SPEC 16b)
  migrations/
  tests/
web/             React app
deploy/          Dockerfile, docker-compose.yml, Caddyfile.tmpl, install.sh, bundle tooling
scripts/         cross-platform Python dev scripts (check.py, build_bundle.py, doctor, ...)
.env.example
```

## 5. Coding rules
- Fully typed, async I/O everywhere. No blocking calls in the event loop (run CPU work like OCR in a worker thread/process).
- Layering: `handlers/routers` -> `services` -> `models/panels/payments`. Handlers contain **no business logic**. Services never import aiogram or FastAPI.
- Small functions, explicit errors (custom exception hierarchy in `core/errors.py`), no bare `except`.
- Every user-facing string goes through the i18n/text system (DB-editable with defaults in code). No hardcoded Persian text inside handlers.
- Config: environment (`.env`, validated by Pydantic Settings) for secrets and infra; DB `settings` table for runtime-editable business settings.
- Migrations: every schema change = a reviewed Alembic migration. Never edit applied migrations.
- Logging: structured JSON logs, correlation id per update/request, **never log secrets, tokens, card numbers in full, receipt images, or passwords**.

### Terminal UI rules (`miranabot`)
- The terminal panel is **fully numeric**: every screen is a numbered list; the user presses a number to choose. `0` = back/exit. Yes/no confirmations use `1` = yes, `2` = no (destructive actions default to no).
- Long lists paginate with 7 items per page: `8` = previous page, `9` = next page.
- **Typing is the last resort.** Only ask for typed text when no choice list is possible (domain, bot token, a new name, a search term, an amount). Everything else is chosen from lists (plans, users from recent/search results, panels, cards, reasons, durations via presets such as 1) 30 days 2) 60 days ...). Offer sensible defaults accepted with Enter. Numbers typed are digits only.
- Compact, tidy layout that fits an 80x24 terminal over SSH; consistent header (project, version, status) and footer (key hints).
- Every mutating action shows what will happen and asks for numeric confirmation; the same audit log as the web panel is written.

## 6. Security rules (non-negotiable)
1. No secret in code, repo, logs, or fixtures. `.env` is git-ignored; ship `.env.example` only.
2. Panel credentials/tokens and bot token are stored encrypted at rest (app-level key from env) when kept in DB.
3. All admin web endpoints require an authenticated session with RBAC checks; deny by default.
4. Admin web login: password (Argon2id) + **TOTP or Passkey** mandatory; recovery codes; login throttling; session timeout; CSRF protection; secure httpOnly SameSite cookies. A configured owner can open management directly in the assigned bot's private Telegram chat. Bind authorization to the active identity, Telegram ID and bot ID. Owners' private management does not use a sign-in code, time limit or per-user admin throttle. Other Telegram administrators use expiring sessions.
5. Administrative actions use the existing authenticated session or authorized Telegram or shell identity with RBAC. Do not require a second password or two-factor prompt after sign-in. Financial and destructive actions still require permission checks and an audit log entry. Keep action confirmations where the interface requests them.
6. Validate and sanitize every input (Telegram text, callback data, uploaded files). Callback data must be signed or looked up server-side, never trusted.
7. Uploaded receipts: size/type limits, re-encode images, strip metadata after extracting it, store outside web root, never serve publicly.
8. Webhook endpoints verify Telegram secret token; payment callbacks verify signatures.
9. Rate-limit bot commands and API endpoints per user/IP.
10. Principle of least privilege for the panel account the bot uses.

## 7. Money rules
- Integers only (smallest currency unit, Rial). **Never float/Decimal-for-storage hacks.**
- Wallet balance is **derived from an append-only ledger**; the cached balance column is verified by a reconciliation job.
- Every payment, order creation, provisioning step and callback is **idempotent** (idempotency keys, unique constraints, state-machine guards).
- Money-affecting code requires tests for: double submission, retry after crash, concurrent requests.

## 7b. Panel rules
- The bot never calls a panel directly; it uses the `PanelDriver` interface.
- **Do not guess API endpoints.** Discover them from the real panel (read-only GET calls, its in-panel Swagger/API docs, or recorded fixtures) and save sanitized fixtures under `backend/tests/fixtures/`.
- Never run write operations against the user's live panel in tests. Tests use a fake panel server or a clearly marked staging panel.
- Panel operations are deterministic per service (stable client id/email) so retries don't duplicate users.

## 8. Testing
- Unit tests for services, state machines, ledger, risk scoring, menu engine.
- Contract tests for each panel driver against recorded fixtures + a fake panel.
- Integration tests with a real PostgreSQL test database.
- Bot handlers tested with aiogram's test utilities / mocked Bot.
- Frontend: component tests for critical forms, plus a few e2e flows (login, approve payment).
- CI-equivalent local command: `python scripts/check.py` runs ruff, mypy, pytest, frontend lint/test. Must pass before finishing a task.

## 9. Workflow for every task
1. Restate the task and list files you'll touch. Check `docs/ROADMAP.md` for acceptance criteria.
2. Implement in small, reviewable steps; keep diffs focused.
3. Add/adjust tests and migrations.
4. Run `scripts/check.py`; fix everything.
5. Update docs (`SPEC.md` if behavior changed, `CHANGELOG.md`, `DECISIONS.md` for any non-obvious decision or assumption).
6. Finish with: summary of changes, how to run/test, known gaps, and **questions for the user**. Make a git commit with a clear message (one phase task per commit).

## 10. Definition of done
Acceptance criteria in ROADMAP met; checks green; no secrets or TODO-secrets; docs updated; migration included and reversible; user told exactly how to try it manually.

## 11. Don'ts
- Don't add features outside the current task. Put ideas into `docs/DECISIONS.md` under "Ideas".
- Don't SSH to or modify production without an explicit instruction in the prompt.
- Don't change the stack, folder layout, or public interfaces without asking.
- Don't copy code from other open-source bots without checking its license (several are AGPL); write original code.
- Don't store or print real customer data in tests.
- Don't weaken a security rule to make something work. Ask instead.
