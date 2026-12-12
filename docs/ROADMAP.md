# ROADMAP: Phased Plan with Codex Prompts

How to use:
- One phase at a time. Paste the phase prompt into Codex. Start every prompt with the **Common header** below (or just say "Follow AGENTS.md").
- A phase is finished only when its **Acceptance** list passes and `scripts/check.py` is green.
- After each phase: review the diff, run it manually, then tell the assistant "Phase N done" so we move on or adjust the next prompt.
- Do not skip ahead. Ideas go to `docs/DECISIONS.md` -> "Ideas".

**Common header (prepend to every prompt)**
> Read `AGENTS.md`, `docs/SPEC.md` and `docs/ROADMAP.md`. Work ONLY on the phase named below. Follow the workflow in AGENTS.md section 9. If anything is ambiguous or a decision is needed, list questions at the end instead of guessing. Dev host is Windows (Iran), native, no Docker; production is a foreign Linux server using Docker Compose and one bundle file; code must be cross-platform; no Redis; never touch production unless told.

---

## Phase 0: Environment & scaffolding
**Goal:** a clean, runnable cross-platform skeleton with tooling, config, logging, DB connection, health endpoints and the first `miranabot` commands.
**Tasks**
- `python scripts/doctor.py`: checks Python 3.12+, Node LTS, PostgreSQL, Git, Tesseract (`fas`), and Telegram reachability (with proxy if configured); prints what is missing with install hints. Works on Windows and Linux.
- Create repo layout from AGENTS.md section 4, `pyproject.toml`, ruff/mypy/pytest config, `.gitignore`, `.gitattributes` (LF), `.env.example`, `VERSION`, `scripts/check.py`.
- `core/config.py` (Pydantic Settings, including `TELEGRAM_PROXY_URL` and Telegram API base URL), `core/logging.py` (JSON logs, correlation ids, secret redaction), `core/db.py` (async engine/session, asyncpg), Alembic init.
- FastAPI app with `/healthz` and `/readyz`. Worker entrypoint stub.
- `miranabot` skeleton (Typer): `doctor`, `migrate`, `config get|set`, `telegram-test` (direct connection by default; proxy optional). (TUI comes in Phase 11; command set grows each phase.)
- `docs/DECISIONS.md` and `docs/CHANGELOG.md` created.
**Acceptance:** doctor runs on Windows; app starts; `/healthz` and `/readyz` respond; migrations work; `miranabot telegram-test` reports reachability; `check.py` green; no secrets committed.
**Prompt**
> [Common header] PHASE 0. Scaffold the project exactly per AGENTS.md. Implement the cross-platform doctor script, config (with Telegram proxy/base-URL settings), JSON logging with secret redaction, async DB layer with asyncpg, Alembic, FastAPI health endpoints, worker stub, the miranabot skeleton and the check script. Add tests for config validation, log redaction and health endpoints. Do not implement any business features.

---

## Phase 1: Core data model, ledger, audit, settings
**Goal:** the foundation tables and services every later phase depends on.
**Tasks**
- Models + migrations for: users, admins, roles/permissions, audit_logs, settings, jobs, wallet_ledger, bank_cards, panels, plans, locations, orders, services, service_events, payments, receipts, texts, menu_nodes, menu_labels (fields per SPEC section 6; add what is clearly needed).
- Services: `audit.log()`, `settings` (typed get/set with cache invalidation), `ledger` (credit/debit with idempotency key, balance derivation, row-level locking), secret encryption helper (key from env), money helpers (integer Rials, formatting in Toman/Rial).
- PostgreSQL job queue: enqueue, claim with SKIP LOCKED, retry with backoff, dead-letter, worker loop with graceful shutdown, scheduler for periodic jobs.
- Seed command for default settings, default texts, default menu tree, default roles.
**Acceptance:** migrations up/down work; ledger tests cover double-credit with the same key, concurrent debits never overdraft, balance equals ledger sum; queue tests cover retry, backoff, crash recovery, no double execution under concurrency.
**Prompt**
> [Common header] PHASE 1. Implement the data model, migrations, audit/settings/ledger/encryption services and the PostgreSQL job queue with worker and scheduler, plus seed command. Heavy emphasis on tests for idempotency and concurrency. No bot or web UI yet.

---

## Phase 2: Panel driver layer + 3x-ui v2.9.4 driver
**Goal:** reliable control of the real 3x-ui panel through the `PanelDriver` interface.
**Tasks**
- Define `panels/base.py` (interface, DTOs, `Capability`, errors) and `panels/registry.py`.
- **Discovery first (read-only):** write `scripts/discover_xui.py` that logs into the configured panel and records sanitized responses of read-only endpoints (inbound list, client info/traffic, server status, subscription settings, API docs/Swagger if exposed) into `backend/tests/fixtures/xui_2_9_4/`. Document the discovered auth mode and endpoint map in `docs/panels/xui.md`. **Ask the user to run it and review the output before writing write-operations.**
- Implement the driver: login/session handling (cookie and/or token, whichever the panel supports), re-login on expiry, timeouts, retries/backoff, TLS options, optional proxy; create/get/update/renew/add_traffic/reset/delete client; usage bulk; subscription URL builder; health.
- Idempotent client identity (stable email/id from service id) so retries never duplicate.
- Fake 3x-ui server for tests that mimics the discovered behavior; contract tests run against fixtures and the fake. Optional marked-`live` tests that only run against a staging panel when `XUI_STAGING_URL` is set.
- CLI: `panel add`, `panel health`, `panel inbounds`, `panel test-create` (staging only, with confirmation).
**Acceptance:** all contract tests pass on the fake; discovery fixtures committed (sanitized); documented endpoint map; manual staging test creates, renews, adds traffic, resets, deletes a client; failures raise typed errors.
**Prompt**
> [Common header] PHASE 2. Build the panel abstraction and the 3x-ui v2.9.4 driver. Do NOT guess endpoints: first create the read-only discovery script and docs, stop, and ask me to run it. After I provide the fixtures/results, implement the driver, the fake panel and contract tests. Write operations must be tested only against the fake or a staging panel.

---

## Phase 3: Bot core + DB-driven menu engine
**Goal:** a working Telegram bot skeleton whose menus and texts come from the database.
**Tasks**
- aiogram dispatcher (polling dev / webhook prod with secret token), PostgreSQL FSM storage, middlewares: user upsert, language, block check, throttling, maintenance mode, error handler, correlation id.
- Text system: keyed texts with fa default/en optional, placeholders, caching with invalidation, safe HTML.
- Menu engine: renders the tree from `menu_nodes`/`menu_labels`, handles visibility rules, submenu navigation, static pages, URL buttons, built-in action registry (actions registered by decorator; unknown/removed actions fail safely). Callback data is compact and server-resolved.
- Handlers: start/welcome, language, main menu, support page, rules/guide pages, "my profile". Placeholders for buy/services/wallet that return a "coming soon" via the registry.
- Force-join channel check (configurable), block list.
**Acceptance:** changing a label/order/visibility in DB changes the bot without restart (after cache invalidation); throttling works; maintenance mode works; FSM survives restart; tests for menu rendering, visibility and callback resolution.
**Prompt**
> [Common header] PHASE 3. Implement the bot core: dispatcher, middlewares, text system, DB-driven menu engine with action registry, and the basic handlers. No purchasing logic yet. Include tests for menu rendering/visibility/callbacks and middleware behavior.

---

## Phase 4: Catalog, orders, provisioning, my services
**Goal:** user can pick a plan and (with a stubbed "paid" step) get a real config.
**Tasks**
- Plans/locations display and selection; order creation with idempotency; order state machine per SPEC section 7.
- Provisioning job: creates the client through the panel driver, stores `services` row, sends link + QR + connection guide; retries on failure; admin alert after max attempts; never loses a paid order.
- My services: list, details (usage, expiry, link, QR), renew, add traffic, add days, regenerate link (if supported), delete (with confirmation).
- Follow-up: link an externally purchased 3x-ui subscription by update link or UUID, with ownership and duplicate checks and read-only panel access.
- Follow-up: collect the new config name before ordering. Apply a bot-specific
  prefix and suffix, preserve the final label on retry, and show it in the
  delivered config and service details.
- Test/trial account with abuse protection (per user, cooldown, configurable plan).
- Usage sync job (panel -> DB cache), expiry/traffic warning jobs with one-tap renew button.
- Dev-only command to mark an order paid (disabled in production config) to test the flow before real payments exist.
**Acceptance:** end-to-end on staging panel: order -> (dev-paid) -> client created -> link delivered -> renew/add traffic work; crash during provisioning resumes safely; duplicates impossible; tests for state machine transitions and idempotency.
**Prompt**
> [Common header] PHASE 4. Implement catalog browsing, order state machine, provisioning via the panel driver and job queue, my-services management, trial accounts, usage sync and expiry warnings. Add a dev-only "mark paid" command guarded by config. Thorough tests for state transitions, idempotency, and crash-resume.

---

## Phase 5: Wallet + card-to-card payments (without OCR)
**Goal:** real payments with manual/assisted admin approval through the bot (web UI comes later).
**Tasks**
- `PaymentProvider` interface + registry; card-to-card provider.
- Bank card management (service layer + CLI for now), card selection/rotation, limits.
- Unique-amount allocator (reservation with expiry, collision-free), payment window, auto-expiry job.
- Bot flow: pay for order or top-up wallet -> show card + exact amount + deadline -> user sends receipt -> payment `receipt_submitted`.
- Secure receipt storage (type/size validation, re-encode, outside web root, sha256 stored).
- Admin review inside Telegram (temporary): notification with receipt + approve/reject buttons, reasons, user notified. Approve -> ledger/order -> provisioning.
- Wallet: balance view, top-up, pay-from-wallet, history; refunds to wallet (service layer).
- Follow-up: show the ledger balance, post-payment balance or shortfall before
  wallet confirmation. Refresh the preview when the order amount changes.
- Follow-up: retain the source order for a top-up and link to it from the
  receipt decision. Verify that a forwarded control cannot open another user's order.
**Acceptance:** full real-money-like flow with manual approval; unique amounts never collide; expired payments handled; approve is idempotent (double click safe); ledger consistent; receipts never publicly accessible.
**Prompt**
> [Common header] PHASE 5. Implement the payment provider abstraction, card-to-card provider with unique amounts and expiry, receipt submission and secure storage, temporary admin approval inside Telegram, and the wallet. No OCR yet. Heavy tests on amount uniqueness, expiry, double-approve and ledger consistency.

---

## Phase 6: Receipt verification (OCR + fraud checks)
**Goal:** assisted/auto decision support per SPEC section 10.
**Tasks**
- `OcrProvider` interface; Tesseract implementation with OpenCV preprocessing, Persian/Arabic digit normalization, Jalali/Gregorian date parsing, amount/card/tracking-number extraction with confidence scores.
- Rule engine (configurable in settings): amount match, destination card match, time window, success status, duplicate hash/near-duplicate (pHash), duplicate tracking number, metadata/tamper heuristics, user trust factor, order value factor. Output: `extracted_json`, `risk_flags` with human-readable reasons, `risk_score`.
- Decision modes: manual, assisted, auto-approve with strict hard rules and limits (default assisted).
- Worker job runs the pipeline off the event loop; failures degrade to manual review, never to auto-approve.
- Evaluation tooling: `scripts/receipt_eval.py` runs the pipeline over a folder of labeled samples and reports accuracy/false-accept rate (user supplies samples; none are committed).
- Abuse tracking: strikes for rejected/forged receipts, automatic trust downgrade, temporary limits.
**Acceptance:** unit tests for parsers and each rule; duplicate and tampered sample tests; pipeline never auto-approves when any hard rule fails or OCR confidence is low; settings change behavior without redeploy.
**Prompt**
> [Common header] PHASE 6. Implement the receipt verification pipeline: OCR provider, parsers, rule engine, risk scoring, decision modes, worker job, abuse strikes and the evaluation script. Failure of any stage must fall back to manual review. Add focused tests with synthetic receipts.

---

## Phase 7: Web admin backend (API + auth)
**Goal:** a secure admin API covering everything the bot has so far.
**Tasks**
- Admin auth: Argon2id password, TOTP enrollment/verify, Passkey (WebAuthn) registration/login, recovery codes, login throttling/lockout, sessions (httpOnly secure cookies, idle + absolute timeout), CSRF, optional IP allowlist, login challenge and session dependencies.
- RBAC with permissions per endpoint (deny by default); `cli create-owner` for the first admin.
- REST endpoints (with pagination/filter/sort, OpenAPI): dashboard stats, users, services, orders, payments & receipt review (authenticated image streaming), plans, locations, panels (add/health/resync), bank cards, settings, texts, menu nodes (tree CRUD + reorder), discounts/referrals stubs, jobs monitor, audit log, admins/roles.
- Realtime channel (SSE or WebSocket) for new receipts/alerts.
- Every mutation checks permissions and writes an audit entry where applicable.
**Acceptance:** auth flow tests (password+TOTP, passkey, recovery, lockout, session expiry, CSRF); permission matrix tests; no endpoint reachable without auth; OpenAPI generated; security headers set.
**Prompt**
> [Common header] PHASE 7. Implement the admin API: authentication (password + TOTP + Passkey), RBAC, sessions/CSRF/throttling, all CRUD and review endpoints listed, realtime events and audit logging. Extensive tests for auth, permissions and audit. No frontend yet.

---

## Phase 8: Web admin frontend
**Goal:** a complete, usable panel for managing the bot.
**Tasks**
- React + Vite + TS + Tailwind + shadcn/ui, RTL Persian first, light/dark, Jalali dates, responsive.
- Login with password + TOTP/Passkey, security page (manage passkeys, TOTP, sessions, recovery codes).
- Pages per SPEC section 12: Dashboard, Orders, Payments & Receipt Review (image viewer, extracted vs expected, risk flags, approve/reject, bulk), Users, Plans/Locations, Panels, **Bot Builder** (drag-and-drop menu tree, label/visibility editing, texts and translations editor, live preview of the Telegram menu), Settings, Cards, Jobs, Audit log, Admins/Roles.
- Generated typed API client from OpenAPI; TanStack Query; optimistic updates only where safe; clear error handling.
- Production build served by the FastAPI app (static files with proper cache headers) and strict CSP.
**Acceptance:** all pages functional against the real API; e2e tests for login, payment approval, menu edit reflecting in the bot; accessibility basics; no external network calls at runtime.
**Prompt**
> [Common header] PHASE 8. Build the React admin panel for the existing API with every page in SPEC section 12, including the Bot Builder with drag-and-drop menu editing and live preview. RTL Persian, no external CDNs. Add e2e tests for login, receipt approval and menu editing.

---

## Phase 9: Operations, notifications, resilience
**Goal:** run unattended safely.
**Tasks**
- Reconciliation jobs (panel vs DB, ledger vs cached balance) with reports in the panel.
- Panel health monitor + automatic maintenance mode + admin alerts (Telegram + panel).
- Broadcast system: segments (expiring, expired, inactive, by plan/location), scheduling, rate-limited sending, progress and failure report.
- Tickets/support inside bot and panel.
- Backup jobs (DB dump + receipts) with retention, encrypted output, and a **restore script that is tested**.
- Retention policy job for old receipts. Metrics counters on dashboard.
**Acceptance:** simulated panel outage triggers maintenance mode and recovery; broadcast respects limits; restore test documented and passing.
**Prompt**
> [Common header] PHASE 9. Implement reconciliation, health monitoring with maintenance mode, broadcasts, tickets, backups with a tested restore, retention jobs and dashboard metrics. Add tests/simulations for outage and restore.

---

## Phase 10: Marketing and multi-admin readiness
**Tasks**
- Discount codes (percent/fixed, per plan, usage limits, expiry, per-user limit) in bot and panel.
- Referrals (invite links, reward as wallet credit or free days, fraud limits).
- Extra admins/limited-access operators: restricted visibility, optional spending/price limits, activity reports (groundwork for a future reseller feature, without full multi-tenancy).
- Force-join campaigns, welcome offers.
**Acceptance:** redemption races handled; rewards idempotent; permission tests for restricted admins.
**Prompt**
> [Common header] PHASE 10. Implement discount codes, referrals, and restricted-admin/operator support with tests for races, idempotency and permissions.

---

## Phase 11: Packaging, one-command deployment and terminal panel

Follow-up: a private tagged Git checkout can install or update the same
`/opt/mirana` stack with the repository installer.
**Goal:** move the finished project from the Windows dev host to the foreign Linux server with **one file and one command**, and manage it from a tidy terminal panel.
**Tasks**
- `deploy/Dockerfile` (multi-stage: build web UI, slim Python runtime with Tesseract `fas`), `docker-compose.yml` (web, worker, postgres, caddy; healthchecks; named volumes; only Caddy exposes ports), `Caddyfile.tmpl`.
- `scripts/build_bundle.py`: produces `dist/<name>-<version>.run` (self-extracting, single file) + `.sha256`. Works from Windows.
- `install.sh` (inside the bundle): idempotent; installs Docker if missing; creates `/opt/<name>` with one `.env` (generated secrets, mode 600); minimal prompts or flags (`--bot-token`, `--domain`, `--non-interactive`); starts stack, migrates, health-checks; creates the first owner and prints a one-time enrollment link/code; installs `miranabot`. The host operator manages firewall rules.
- No domain uses polling and a loopback dashboard. Standard public HTTPS uses
  a webhook. A domain on a custom HTTPS port uses polling and supports a public
  certificate via TCP 80 or the local CA.
- Update = run a newer `.run`: backup -> migrate -> restart -> health check -> **automatic rollback**; `miranabot rollback`.
- `miranabot export` / `miranabot import`: single encrypted archive (DB, receipts, settings, secrets) to move servers.
- `miranabot` full command set and **fully numeric terminal panel (TUI)** per SPEC 16b and the AGENTS.md TUI rules: numbered menus, `0` back, `1/2` yes/no, pagination by 7, typing only when unavoidable (domain, token, names, search, amounts), presets and defaults everywhere else. Screens: dashboard, payments review, users, orders, panels, logs, jobs/health, backups/updates, settings/admins. Compact (80x24), works over SSH; break-glass admin recovery.
- Optional `miranabot deploy user@host` that uploads and runs the bundle after explicit confirmation.
- Hardening checklist and `docs/RUNBOOK.md`: install, update, rollback, domain, move server, rotate secrets, incident response.
**Acceptance:** on a fresh Linux VM a single command installs and runs the bot; update with a deliberately broken version rolls back; export/import restores on a second VM; TUI usable over SSH and every flow completable with number keys except the unavoidable typed fields; lost-2FA recovery works via `miranabot`; services survive reboot.
**Prompt**
> [Common header] PHASE 11. Build the Docker Compose packaging, the single-file self-extracting bundle builder (runs on Windows), the idempotent Linux installer, domain/TLS command, update with automatic rollback, export/import, the full miranabot command set and the fully numeric Textual terminal panel (numbers for every choice, typing only for domain/token/names/search/amounts), plus the runbook. Test the installer only on a disposable Linux target I name; never touch production.

**Follow-up release 0.4.0.** Add a private, role-aware Telegram console
authorized from web account security. Share audited content operations with
the numeric terminal menu. Refresh the stock customer menu and navigation,
preserve customized layouts and copy, and exercise private access, receipts,
telegram callbacks, and the mobile web preview in isolated tests.

**Private Telegram settings follow-up.** Expose grouped settings directly
from the management home. Show current values and explanations, allow
validated choices or typed input, and confirm before saving. Verify toman
conversion, report topic configuration and test delivery requests, permission
checks, and navigation with simulated Telegram and PostgreSQL.
Verify short management navigation in Persian and English, a language
preference isolated by administrator and bot, advanced setting validation,
and audited role changes that preserve protected roles and storefront scope.

**Additional sales bots follow-up.** Register, select, disable, and reactivate
extra bots from the owner's dashboard. Preserve the existing installation and
its original data. Verify independent Telegram identities, customer records,
plans, jobs, and receipt/support configuration with dedicated PostgreSQL
schemas and simulated Telegram. Verify Femify produces its twelve inactive
drafts with preset texts only inside the selected bot.

---

## Later phases (each gets its own detailed prompt when we reach it)
- **Phase 12: Crypto & more payments.** Provider(s) behind `PaymentProvider` (USDT networks first), webhook verification, underpay/overpay handling, auto-credit, admin reports.
- **Phase 13: Smart panel scanner/sync + more drivers.** `PanelProfile`, capability probing (GET-only by default, opt-in write self-test), drift detection and alerts, schema validation of responses; Marzban/Remnawave/Hiddify/PasarGuard drivers.
- **Phase 14: Mini App.** Telegram Mini App storefront using the same API with initData validation.
- **Phase 15: Intelligence & network.** Auto node/link switching, live location quality, speed test, usage-based plan suggestions, churn offers, abuse detection, AI-assisted support.
- **Phase 16: Growth & business.** Loyalty tiers, gift subscriptions, family plans, A/B tests, resellers with price limits, analytics (LTV, renewal rate), cost-vs-revenue alerts, bank notification/SMS forwarder for real payment confirmation.
- **Phase 17: Personal subscription page & branding.**

---

## Phase checklist template (copy into each phase's PR/commit message)
- [ ] Acceptance criteria met
- [ ] `scripts/check.py` green
- [ ] Migration reversible, tested
- [ ] Tests cover idempotency/concurrency where money or panel is touched
- [ ] No secrets in repo/logs
- [ ] Docs updated (SPEC, DECISIONS, CHANGELOG)
- [ ] Manual try-it steps written for the owner
