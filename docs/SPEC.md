# SPEC: VPN Sales Bot + Web Admin Panel

Status: v1 draft. Source of truth for *what* we build and *why*. Order of work lives in `ROADMAP.md`.

---

## 1. Goals
1. Fully automatic VPN selling through a Telegram bot: browse plans, pay, receive config, manage services.
2. A complete **web admin panel** that manages everything about the bot (plans, prices, users, orders, payments, menus, button layouts, texts, servers/panels, settings, broadcasts, audit), so nothing requires editing code or fiddling with settings inside Telegram.
3. Strong payment safety: card-to-card payments with **receipt scanning and fraud checks**.
4. Panel-agnostic: drivers per VPN panel; first driver is **3x-ui v2.9.4**.
5. Security by default, even though the first user is the owner. Ready for 1-2 extra trusted admins/resellers later.

## 2. Confirmed decisions
| Topic | Decision |
|---|---|
| Audience | Owner first; maybe 1-2 other people later. Single-tenant, but roles/permissions and no hardcoded personal data |
| Platform | Telegram only now. Messenger layer kept separate for future platforms |
| Users | Mostly Iranian users; bot hosted on a foreign server |
| Hosts | **Dev:** Windows Server in Iran, native (no Docker). **Prod:** foreign Linux server, Docker Compose. Code is cross-platform. No Redis |
| Distribution | Private tagged Git checkout for one-command install and update. A self-extracting bundle is available for offline source delivery. |
| Terminal tool | `miranabot` CLI + compact **fully numeric** terminal panel (TUI): choose by number, type only when unavoidable (domain, token, names). Also the break-glass recovery path |
| Production OS | Ubuntu 22.04, 24.04, and 26.04 LTS, plus Ubuntu 26.10 |
| Telegram access | Dev host reaches Telegram directly; proxy support stays optional and off by default |
| Language | Python backend; React/TypeScript web panel |
| Panel | 3x-ui (MHSanaei) v2.9.4 first, via a driver layer |
| Web panel auth | Password + TOTP or Passkey (WebAuthn). The unenrolled localhost development owner can sign in with a password. |
| Payments | Phase 1: card-to-card with receipt verification. Later: crypto, gateways |
| Mini App | Later phase, after bot + web panel |
| Domain/TLS | Added later with one command (`miranabot domain set`); Caddy obtains certificates automatically |

## 3. Non-goals (for now)
Multi-tenant SaaS, other messengers, Mini App, automatic bank-API reconciliation, mobile app, support for panels other than 3x-ui. They stay in the backlog (section 18), and the architecture must not block them.

## 4. Architecture
```
 Telegram  <->  Caddy (HTTPS) --> FastAPI app ----------------------+
                                    |  /tg/webhook   (aiogram)      |
                                    |  /api/*        (admin API)    |
                                    |  /             (web panel SPA)|
                                    v                               |
                             Services layer  <----> PostgreSQL <----+
                              |      |      \          ^
                              |      |       \         | job queue (SKIP LOCKED)
                      Panel drivers  Payments  Jobs/workers (provisioning, OCR, notify, reconcile)
                      (3x-ui, ...)   (card, crypto...)
```
- Production uses four named containers: **mirana-web** (FastAPI and Telegram polling or webhook), **mirana-worker** (jobs and schedules), **mirana-db** (PostgreSQL), and **mirana-proxy** (Caddy). Windows development runs native processes and can start polling separately.
- All state in PostgreSQL. No in-memory-only state that matters.

## 5. Tech notes
- Bot: aiogram 3, webhook with secret token in prod. FSM storage in PostgreSQL (custom storage) so restarts don't lose flows.
- DB: SQLAlchemy 2 async + asyncpg + Alembic. Money as integers (Rial). UTC timestamps.
- Queue: table `jobs` (id, type, payload, run_at, attempts, max_attempts, status, locked_by, locked_until, last_error). Workers claim with `FOR UPDATE SKIP LOCKED`, exponential backoff, dead-letter state, admin visibility in web panel.
- Locks: PostgreSQL advisory locks for per-user and per-order critical sections.
- OCR: `OcrProvider` interface; default Tesseract (fas+eng) with OpenCV preprocessing; optional pluggable provider (e.g. a vision-LLM API) later. Heavy work runs in a thread/process pool.
- Telegram connectivity: direct by default with optional SOCKS5/HTTP proxy
  and custom API base URL. Standard public HTTPS on TCP 443 uses a webhook.
  The SSH tunnel and custom HTTPS ports use polling.
- i18n: texts keyed by id with `fa` default and `en` optional; editable in the web panel; Jinja-style placeholders; safe HTML escaping.

## 6. Domain model (tables, high level)
**Identity & access**
- `users` (telegram_id, username, name, lang, status[active/blocked], balance_cached, trust_level, referred_by, created_at, ...)
- `admins` (email/username, password_hash, totp_secret_enc, role_id, status, last_login)
- `admin_passkeys` (credential_id, public_key, sign_count, label)
- `admin_recovery_codes`, `admin_sessions`, `roles`, `permissions`, `role_permissions`
- `audit_logs` (actor_type/id, action, entity, before, after, ip, user_agent, at)

**Catalog**
- `panels` (name, type[xui], base_url, auth_mode, credentials_enc, status, version, capabilities_json, scanned_at)
- `panel_inbounds_map` (panel_id, inbound_ref, label, protocol_notes, enabled)
- `locations` (name, flag, panel_id, priority, enabled)
- `plans` (name, description, duration_days, traffic_bytes[null=unlimited], device_limit, price, location_ids, tags, sort, enabled, is_test, visibility rules)
- `plan_prices` (optional per-role/reseller price overrides, later)

**Commerce**
- `orders` (user_id, plan_id, kind[new/renew/add_traffic/add_days], amount, discount, final_amount, status, idempotency_key, service_id, created/expires_at)
- `services` (user_id, panel_id, remote_ref(stable client id/email), plan_snapshot, sub_url_token, status[provisioning/active/expired/disabled/deleted/failed], expires_at, traffic_total, traffic_used_cached, last_synced_at)
- `service_events` (timeline of provisioning/renewals/resets)
- `wallet_ledger` (user_id, delta, balance_after, reason, ref_type/id, idempotency_key, created_at) append-only
- `payments` (order_id/wallet_topup, provider, amount, unique_amount, status, provider_ref, created/expires_at, decided_by, decision_reason)
- `receipts` (payment_id, file_path, sha256, phash, extracted_json, risk_score, risk_flags, verdict, reviewed_by)
- `bank_cards` (label, number_enc, holder, bank, active, daily_limit, priority)
- `discount_codes`, `discount_redemptions`, `referrals`, `referral_rewards`

**Bot management**
- `menu_nodes` (id, parent_id, key, type[submenu/action/page/url/webapp], action_ref, payload_json, sort, enabled, visibility_json[roles, trust, flags], icon)
- `menu_labels` (node_id, lang, label); `texts` (key, lang, value, updated_by)
- `broadcasts`, `broadcast_targets`, `tickets`, `ticket_messages`
- `settings` (key, value_json, type, updated_by) for runtime business config
- `jobs` (see section 5)

## 7. State machines
**Order:** `created -> awaiting_payment -> paid -> provisioning -> completed` ; side exits: `expired`, `cancelled`, `failed` (provisioning failed after payment: auto-retry, then admin alert, never silently lose paid orders; refund-to-wallet option).
**Payment (card-to-card):** `pending -> receipt_submitted -> verifying -> (auto_approved | needs_review) -> approved | rejected | expired`. Transitions guarded; each transition is idempotent and audited.
**Service:** `provisioning -> active -> (expired | disabled) -> deleted`; `failed` terminal until admin action.
Rule: **paid but not provisioned** orders are retried by the queue until success or explicit admin resolution.

Payment confirmation persists the service identity and absolute entitlement
targets in the same transaction as the provisioning job. The worker reuses
that identity and those targets on retry. After the final attempt, the order
is marked failed and remains available for review. The same worker expires
unpaid orders after their payment window. Development payment simulation
requires explicit enablement and a staging panel.

## 8. Panel driver layer
```python
class PanelDriver(Protocol):
    capabilities: set[Capability]
    async def health(self) -> PanelHealth
    async def list_inbounds(self) -> list[InboundInfo]
    async def create_client(self, req: CreateClient) -> ClientRef      # idempotent on stable id/email
    async def get_client(self, ref: ClientRef) -> ClientState
    async def update_client(self, ref, patch: ClientPatch) -> None     # expiry, traffic limit, enable/disable, device limit
    async def renew(self, ref, add_days: int) -> None
    async def add_traffic(self, ref, add_bytes: int) -> None
    async def reset_traffic(self, ref) -> None
    async def delete_client(self, ref) -> None
    async def get_usage_bulk(self, refs) -> dict[ClientRef, Usage]
    def build_subscription_url(self, ref) -> str
```
Rules:
- Driver registry keyed by `panels.type`; adding a panel = new package implementing the interface + contract tests.
- **3x-ui v2.9.4 driver:** supports session-cookie login (and bearer token if the panel offers it), re-login on 401, request timeouts, retries with backoff, TLS options, optional outbound proxy. Endpoints must be **discovered from the real panel and recorded as fixtures**, not assumed.
- Capability model (`CREATE`, `RENEW`, `ADD_TRAFFIC`, `RESET`, `DEVICE_LIMIT`, `SUB_URL`, `ONLINE_USERS`, ...) so features degrade gracefully per panel.
- Later phase: **smart scanner** probes the panel, builds a `PanelProfile` (version, auth mode, endpoint map, capabilities), re-scans on startup/daily/on-error and alerts admin on drift. The driver interface above must already be compatible with this.
- Reconciliation job compares panel state vs DB (orphans on either side), reports in web panel, never auto-deletes.

The Phase 2 3x-ui driver uses the tagged cookie API and manages VLESS and
VMess clients by stable, secret-derived identities. Subscription URLs use a
separate base URL. Retryable order flows apply absolute entitlement targets
through `update_client`. See `docs/panels/xui.md` for the endpoint evidence
and staging workflow.

The web panel registration form displays field-specific errors for the base
URL, subscription URL, credentials, authenticator and proxy. The response
and validation log contain only a field identifier.
Connection checks and inbound sync distinguish access, login and panel
response failures without exposing URLs or credentials.
Inbound sync stores the 3x-ui remark and TCP port alongside the original
inbound ID. The admin table shows the original ID and the name with its port.

## 9. Telegram bot
**Menu engine (DB-driven):** menus, buttons, order, visibility and labels are rows in `menu_nodes`/`menu_labels`, edited in the web panel with live preview and drag-and-drop. Node types: submenu, built-in action (buy, my services, wallet, support, referral, test account...), static content page, URL, (later) Mini App. Built-in actions are registered in code; the panel arranges and renames them but cannot invent new logic.
**User features (MVP):** start/registration, language, plans & locations, buy, my services (usage, expiry, sub link, QR), renew, add traffic, test account (abuse-limited), wallet & top-up, order/payment history, support/tickets, connection guides per OS, referral link.
**Safety:** per-user throttling, signed/looked-up callback data, force-join channel option, block list, maintenance mode (bot answers with a notice when panel/DB is down), graceful errors that never expose internals.
**Notifications:** expiry/traffic warnings with one-tap renew, payment decisions, provisioning results, admin alerts (new receipt, failures, panel down) to admin chat and/or web panel.
**Admin in bot (minimal):** quick approve/reject of payments, user lookup, panel health; everything else in web panel.

Phase 3 handles private chats. Menu callbacks are signed for the bot, chat and
user and resolved against the current menu tree. Bot text templates interpolate
named values as escaped text. Active language selection is saved in PostgreSQL.
Configure required channels with public `@channel` names or numeric chat IDs.
The bot needs permission to check membership. Public channels get a join link.
Menu buttons edit the current bot text message in place. Tapping Back again
keeps the same message. When a button leads from a photo to a text screen, the
bot removes the photo's inline keyboard before opening the text screen and
keeps the photo in the chat. [Telegram message editing](https://core.telegram.org/bots/api#updating-messages)

The Mirana template starts with Buy subscription, pairs My services with
Wallet and Connection guide with Support, and shows the trial button only
when a trial plan is configured. In Bot Builder, edit a button and choose
whether it starts a row or shares the preceding row. Rows hold at most two
buttons. The preview shows the current layout and visibility before publishing.

The buy menu can group plans under ordered, localized families. Set
`plan_families` and tag each plan with `family:<key>` to opt in. The family
screen displays available offers and their prices. A shared duration appears
once above the buttons, and mixed durations appear on each option. Available
untagged plans are listed under Other plans. With no families configured,
the menu shows the flat catalog. Paid family plans need a positive price and an
available destination before they can be published.

The customer bot ships with ready-to-use Persian and English messages for
shopping, card transfer, receipts, service details, connection help and
support. Main menu icons use the existing editable icon field. Screen
titles use Telegram bold formatting, with separate lines for the amount,
destination card and deadline on payment screens.

Phase 4 resolves each catalog location to an enabled inbound. Service details
show cached usage and the Jalali expiry date in Asia/Tehran. Subscription links
and panel client references are encrypted at rest. Paid provisioning delivers
the link, a QR generated locally and the connection guide. Service deletion
requires confirmation. Renewal, traffic and duration changes use server-side
quotes. Trial availability depends on a configured, published trial plan and
the member's cooldown. The worker syncs usage about every five minutes and
queues expiry or traffic notifications with a signed renewal button.

New purchases and trials ask for a configuration name in Telegram. The
bot combines it with the selected storefront's optional prefix and suffix.
The final label is saved with the order and service and is reused after a
retry or renewal. Direct config links carry that label. The 3x-ui client
label preserves the final configured name, including spaces and case. New unnamed
requests use a neutral deterministic fallback. Retries accept a previous naming
format only for the same panel identity and subscription. Existing clients are
not renamed. A conflicting name must not take over another account.

In My services, Add an existing subscription links a 3x-ui VLESS or VMess
client by its subscription update link or UUID. The bot matches the input
against clients in configured panels, honors a configured Telegram owner,
and accepts a private subscription credential for unassigned clients.
External subscriptions show usage and expiry. If the customer supplied only a
UUID and the panel has no Telegram owner, they can later add the full update
link to see it and its QR. Linking is read-only on the panel and does not
create an order. The external service does not have bot renewal or deletion
controls.

Plan buttons show the name and price by default. The owner can show data
and duration instead of the name or include all fields. The detailed offer
always shows the duration, allowance and price. One GB equals
1,000,000,000 bytes for new quotas, adjustments and display. Preserve stored byte
limits, including existing plan and subscription snapshots. Renewal adds the
selected offer in bytes. Never reinterpret a stored amount as a count of GB. Back from the
purchase quote returns to location selection. Back from the payment method
screen returns to the quote. In the service screen, remaining data and the
expiry appear above the subscription link, QR, renewal and available add-ons.
The QR can be closed without opening a new copy of the service screen.

The admin settings include separate destinations for receipt intake, completed
purchases and renewals, operational alerts, daily reports and encrypted backups.
Each destination
uses the numeric supergroup ID and topic ID. The Telegram bot needs permission
to post in the chosen topic. The linked owner can retrieve these IDs with
`/topic_id`. A test button queues a non-sensitive message to the saved route.
Blank destinations are disabled. When no errors
topic is configured, operational alerts continue to use the existing alert
chat list. Receipt topic messages contain the payment reference and invoice
amount. Review images and actions use the private reviewer flow. The previous
Tehran calendar day's report is scheduled at 00:01 local time and separates
sales from wallet top-ups. [Telegram forum messages](https://core.telegram.org/bots/api#sendmessage)

From Marketing, create an enabled discount code with a fixed Rial or
percentage value, optional plan and expiry, and redemption limits. The buyer
can apply a code on the order summary before choosing payment. A code marked
as first-purchase can also be selected as the automatic welcome offer.
Marketing settings also configure referral rewards and dated required-channel
campaigns. The referral button appears when the program is enabled. A new
member opens the invitation link before registering. Wallet or day rewards
are created once per qualifying referred buyer. To use day rewards, open an
eligible service and choose the referral days action.

## 10. Payments
**Provider abstraction:**
```python
class PaymentProvider(Protocol):
    key: str
    async def create(self, order_or_topup) -> PaymentIntent
    async def handle_user_submission(self, payment, submission) -> None   # e.g. receipt
    async def handle_callback(self, request) -> PaymentEvent              # webhooks
```
Card-to-card is provider #1. Crypto and gateways plug in later without touching orders/wallet code.

**Card-to-card flow**
1. Order created -> payment intent with a **unique payable amount** (base price + small unique tail, e.g. a few hundred Rials, reserved while the payment is pending) and an **expiry window** (admin-configurable). A card is chosen from active `bank_cards` (rotation/limits).
2. Bot shows card details + exact amount + deadline.
3. User sends receipt (photo/screenshot) and optionally the last 4 digits of their card / tracking number.
4. Receipt pipeline (worker):
   - Validate file; compute **sha256** and **perceptual hash**; extract metadata (EXIF/software tags), then strip.
   - **Duplicate checks:** same file/near-duplicate hash, same tracking/reference number, same amount+time already used by another payment.
   - **OCR** (Persian+English digits normalized) to extract: amount, date/time (Jalali or Gregorian), destination card/last digits/holder name, source (masked) card, tracking/reference number, bank/app, status text ("successful").
   - **Matching rules:** amount == expected unique amount; destination matches our card; timestamp inside the payment window (after intent creation, before expiry); status success; not reused.
   - **Tamper heuristics:** editing-software metadata, inconsistent fonts/blocks/compression levels (ELA-style), screenshot-of-screenshot, crop/aspect oddities, non-bank-app layout. These add risk points only; they never prove fraud alone.
   - **Risk score (0-100)** from configurable weighted rules + user trust level (age, past successful payments) + order value.
5. Decision policy (admin-configurable):
   - Mode A **manual** (all go to review), Mode B **assisted** (queue sorted by risk, with extracted data and match results highlighted), Mode C **auto-approve** only if every hard rule passes AND risk below threshold AND user trust/amount limits allow. Default: **Assisted**. Raise automation only after reviewing real accuracy stats in the dashboard.
6. Approve -> order `paid` -> provisioning job. Reject -> user is told the reason; abuse counters updated.

Phase 5 implements manual review. Active transfer reservations have unique
exact amounts across destination cards. Unused reservations expire on their
deadline. A receipt submitted within the deadline reserves the amount until
review and lets the reviewer approve after that deadline. The bot posts a
protected receipt preview to a private Telegram account bound to a currently
authorized administrator. The preview contains only the last four digits of
the destination card. Approved transfers and wallet purchases commit the
financial effect together with the payment status and provisioning job.

Receipt images are accepted as JPEG, PNG or WebP, re-encoded as JPEG with
metadata removed and stored encrypted in PostgreSQL. SHA-256 covers the
normalized JPEG. Phase 6 extracts payment evidence with offline Persian and
English OCR. It compares the perceptual hash, a keyed tracking-number digest
and the amount and time of previously approved receipts. The worker stores
masked OCR evidence and risk reasons for the reviewer. Failed analysis leads
to manual review. Confirmed manual rejections accumulate strikes and can
temporarily restrict new card transfers.
**Honest limitation:** a receipt image can never prove money arrived. Strongest future signal is matching against real bank notifications (see backlog: SMS/notification forwarder). Until then, high-value or low-trust orders stay manual by default.
**Admin review UI:** receipt image (served through authenticated endpoint), extracted fields side by side with expected values, risk flags with explanations, one-click approve/reject with reason templates, bulk actions, history per user, "mark user as trusted/suspicious".

## 11. Wallet & ledger

Wallet checkout displays the ledger balance and the expected remaining
balance before confirmation. A shortfall is shown with a top-up action.
The confirmation is signed for the displayed order amount. Checkout
rechecks the amount and the available funds inside the payment transaction.
Top-ups started from an order store its ID separately from direct order
payment. Receipt decisions offer a signed button to open the original order.
Opening an order does not charge the wallet. Orders keep their payment
deadline and show their current status when reopened.
Append-only `wallet_ledger`; deposits, purchases, refunds, admin adjustments (authorized session + reason + audit), referral rewards. `balance_cached` verified nightly; mismatch raises an alert. All operations idempotent with unique `idempotency_key`.

Phase 1 derives the balance from the ledger under a user row lock, then updates
the cached balance in the same transaction. The database rejects changes to
posted ledger entries. The Phase 1 worker commits database effects with job
completion and recovers expired leases with backoff. Handlers that call an
outside system must use that system's idempotency mechanism or a stable
operation identity.

An approved transfer top-up credits the exact amount received, including
the unique tail. A wallet purchase debits the quoted order price. The
failed-order refund service credits the captured amount once and requires
fresh administrative authentication. All three records reference the
payment in the append-only ledger.

The daily wallet reconciliation compares the cached balances with the ledger
and reports discrepancies to the audit log and configured administrator
alert chats.

## 12. Web admin panel

Orders can be searched by order ID or configuration name. The order details
show a merged timeline of order, related payment and top-up, provisioning
queue, and service events. Each related record uses its existing permission.
The main owner's Sales bots health view checks each Telegram webhook and
shows that bot's due and failed jobs, queue age, and last panel checks.
**Pages:** Dashboard (sales, revenue, active services, pending payments, panel health, errors) · Orders · Payments & receipt review queue · Users (profile, services, wallet, notes, block) · Plans & locations · Panels/servers (add, health, resync) · **Bot builder** (menu tree editor, texts/translations, welcome/rules/guides, preview) · Discounts & referrals · Broadcasts (segments, scheduling, progress) · Tickets · Jobs/queue monitor · Audit log · Settings (business rules, payment policy, cards, notifications, maintenance mode) · Admins & roles · Security (my passkeys, TOTP, sessions, recovery codes) · Backups.
**Auth:** Argon2id password; second factor (TOTP and/or Passkey) required for enrolled accounts and hosted deployments; recovery codes; login rate-limit and lockout; short sessions with idle timeout; CSRF tokens; secure cookies; optional IP allowlist; role checks on every operation; sensitive changes audited.
The owner, manager, sales, support, viewer, and operator roles map to
fine-grained RBAC permissions. Access is denied by default, and the owner
role is protected from removal.

Plan volume is entered as a decimal number of gigabytes with 1,000
megabytes per gigabyte and converted to whole bytes for the API and panel.
Plan prices are entered and displayed in tomans. The web UI converts the
amount to integer rials before saving. Each plan shows its linked locations,
panel names, inbound names, ports, and original inbound IDs.
The Telegram administration screen also displays plan prices in tomans.
An enabled plan requires an available sale destination. The storefront
filters unavailable routes before a new order can be quoted.
The plan editor can open the subscription base URL form for a blocked
destination and refresh that destination after saving.
The admin form explains when a paid plan is marked as a trial, a location
is no longer available, or the selected inbound does not match the panel.
Only the owner role receives complete saved card numbers from the card
listing and details. The new-card form shows the number while typing.
Other roles authorized to read saved cards receive the final four digits.
Wallet top-up presets are edited and listed in tomans. The settings API and
payment allocation continue to use integer rials.
The Bot Builder's connection guide tab manages apps, platforms, descriptions
and HTTPS download and documentation links. Customers can open it from the
main menu or the subscription delivery message.
Account settings use a browser preference for language and theme. Password
changes invalidate old web sessions and stale Telegram controls.

Create an account with the Operator role from Admins, then assign users and
configure optional limits from Operators. An administrator with admin management permission can set the per-order discount
cap, final price floor, and total discount budget. Each operator sees their own
discount codes, discount activity, and assigned users. Customers can use an
operator's codes while assigned to that operator.

Phase 7 exposes the private REST and OpenAPI contract under `/api/admin`.
Login starts with password verification, then consumes a PostgreSQL-backed
challenge for TOTP, a verified WebAuthn assertion, or a one-time recovery
code. Sessions are revocable, expire after 30 minutes idle or 12 hours
absolute, use a secure HttpOnly same-site cookie, and require an exact
origin and CSRF token on writes. Each resource checks the administrator's
current role grants. Password and second-factor challenges occur at sign-in.
Receipt JPEGs are decrypted only for authorized review requests. An SSE
channel delivers receipt and alert identifiers to roles permitted to see
each event type.

On a loopback request to the localhost development panel, an unenrolled
owner can sign in with their password while enrolling a second factor.
Registering the first factor from Account Security revokes existing
password-only sessions. Recovery codes are available after a factor is enrolled.
The panel generates each authenticator setup QR locally from the time-based
provisioning format and offers manual key entry. A new setup replaces the
pending setup in that session.

Phase 8 serves the Persian management interface at `/` with the admin API
and assets on the same origin. The interface links to role-authorized
sections, supports light and dark themes, and formats dates in the Persian
calendar using Tehran time. The receipt reviewer compares expected and
extracted evidence, including the last four digits of the destination card.
Menu edits and translations are committed through the same API the panel uses
for preview data. Administrators can revoke their other active sessions after
recent authentication.

**UX:** RTL Persian first, light/dark, Jalali dates, responsive (usable from phone), live updates (SSE/WebSocket) for new receipts and alerts.

## 13. Jobs & schedules
provisioning, renew/add-traffic apply, receipt pipeline, notifications, broadcast sending (respect Telegram rate limits ~30 msg/s overall, ~1 msg/s per chat), usage sync from panels, expiry/traffic warnings, reconciliation (panel vs DB, ledger vs cache), payment/intent expiry, panel health checks + maintenance mode toggle, backups, cleanup of old receipts per retention policy.

## 14. Security summary
See `AGENTS.md` section 6. Plus: encrypted secrets in DB, per-environment keys, dependency pinning and `pip-audit`/`npm audit` in the check script, security headers (CSP, HSTS, X-Frame-Options) from Caddy/FastAPI, uploads isolated, and a documented incident checklist (rotate bot token, panel credentials, admin sessions).

## 15. Observability & backup
Structured logs with rotation; `/healthz` and `/readyz`; metrics counters (orders, payments, job failures, panel latency) visible in the dashboard; admin alerts on repeated failures; nightly `pg_dump` + receipts folder backup to a second location (encrypted, retention policy); **restore is tested** via a documented script.

Phase 0 exposes process liveness at `/healthz`. `/readyz` returns `200` when a
PostgreSQL `SELECT 1` succeeds and `503` when PostgreSQL is unset or unavailable.
The health responses include a generated `X-Request-ID` for request correlation.

Phase 9 records latency and panel state through read-only probes. Automatic
maintenance follows repeated failures across the enabled sales panels.
The operations page reports remote client drift in expiry, traffic and
enabled state, alongside wallet reconciliation. Encrypted backup archives
include the receipts stored in PostgreSQL. An optional secondary directory
receives a second encrypted copy. An optional forum topic receives the
encrypted database archive through a separate job after the local backup
completes. If the archive exceeds the Telegram upload limit, the topic receives
a status message. The restore command verifies the archive
before restoring into an empty database in one transaction.

## 16. Deployment & distribution
**Principle:** simple, compact, one command. No scattered files, no manual steps.

**Build (on the dev host):** `python scripts/build_bundle.py` produces a compressed, self-extracting `dist/<name>-<version>.run` and a separate `.sha256` checksum. The installer contains the backend, compiled web UI, migrations, and deployment configuration. Version comes from `VERSION`.

The repository Quick Start uses the server's Git and SSH access to check out the
selected private release tag and runs `deploy/install.sh --setup`. In setup mode
the installer uses existing root access or calls `sudo`, then opens pending
owner enrollment and reports service status. It stages committed files and
uses the compiled web UI when the selected tag includes it. Older tags and
source-only checkouts build the UI in Docker. The release directory and update
transaction are shared with bundle installation.

See the [operations runbook](RUNBOOK.md) for the deployed command syntax
and the installation, recovery, and migration procedures.

**Install on the foreign Linux server (one command):**
```
scp dist/<name>-1.0.0.run root@SERVER:/tmp/ && ssh root@SERVER 'bash /tmp/<name>-1.0.0.run'
```
(or an optional `miranabot deploy user@host` helper that does exactly this after confirmation.) The installer is idempotent and:
1. checks Ubuntu version/resources and installs Docker and the Compose plugin if missing. The host operator manages firewall rules;
2. creates `/opt/<name>` with a private `.env` and named volumes for PostgreSQL, backups, and TLS state. Encrypted receipts travel with the PostgreSQL database.
3. asks only for what cannot be chosen from a list: bot token and (optionally) domain, using numbered choices for everything else (e.g. `1) set domain now  2) later`); flags `--bot-token`, `--domain`, `--non-interactive` exist for scripting; panel URL/credentials can be added later from the terminal panel or web panel;
4. builds/starts the stack (web, worker, postgres, caddy), runs migrations, health-checks;
5. creates the first owner and prints a **one-time setup link/code** to enroll password + TOTP/Passkey;
6. installs `miranabot` in PATH, keeps `botctl` as an alias, and prints a short summary.

Before building the application, the installer checks both PostgreSQL roles
over the Compose network. An existing PostgreSQL volume requires the original
configuration to preserve database access and the application encryption key.

Without a domain the bot polls and Caddy serves `https://localhost:8443`
over a loopback binding. Access the panel through SSH using the CA certificate
from `miranabot domain certificate`. For a public domain, `miranabot domain set`
verifies DNS and TLS before registering the Telegram webhook.
An HTTPS domain on a custom port uses polling. Caddy can issue a public
certificate over TCP 80 or serve the selected HTTPS port with the local CA.

**Update:** choose a tagged release in `miranabot updates`, run a newer
`.run` bundle, or confirm the available update in Telegram after enabling
Telegram update access on the host. All paths use the same backup, migration,
health check, and automatic rollback. The previous version is available
through `miranabot rollback`.
Installation reuses built images for retries, shares the proxy layers across
releases with the same recipe, and runs database preparation in one container.

**Move to another server:** `miranabot export` creates **one encrypted file** (DB dump, receipts, settings, secrets) protected by a passphrase; on the new server run the installer, then `miranabot import file`. Nothing else to copy.

**Dev environment:** native on Windows (Python venv, PostgreSQL, Node). Separate dev bot token, separate staging 3x-ui panel. Never test writes on the live panel. `python scripts/doctor.py` checks the dev setup.

**Hardening:** non-root containers, only Caddy publishes ports, DB not exposed, secrets only in `.env`, security headers, log rotation, automatic nightly backups with retention.

## 16b. Terminal tool: `miranabot`

`miranabot create-owner` prompts for a username and a 12–128-character password
on localhost development. For hosted use, it also prompts for an optional
Telegram binding and enrolls TOTP. `miranabot payments setup` enrolls TOTP for
Telegram receipt review.

Two layers, one binary:
- **Commands (scriptable):** `status`, `logs [service] [-f]`, `restart [service]`, `update <bundle>`, `rollback`, `backup`, `restore <file>`, `export`, `import`, `domain set|status`, `config set|get` (bot token, proxy, panel), `doctor`, `maintenance on|off`, `admin create|reset-password|reset-2fa|revoke-sessions|list`, `panel add|list|health`, `payments pending|approve|reject`, `users find|block|unblock|credit`, `jobs list|retry`, `deploy`.
- **Terminal panel (TUI, `miranabot` with no arguments): fully numeric.**
  - Submit a numbered choice with Enter. Use `0` to go back or exit, `1` to confirm, and `2` to decline. Lists paginate by 7. Use `8` for the previous page and `9` for the next page.
  - Typing only when unavoidable (domain, bot token, new name, search term, amount). Everything else is picked from lists or presets (e.g. durations `1) 30d 2) 60d 3) 90d`), with defaults accepted by Enter.
  - Compact 80×24 layout with an inline terminal prompt, a Mirana wordmark on the main menu, and short descriptions beside the main choices. The menu fits plain SSH terminals.
  - Main menu: `1) Dashboard  2) Payments review  3) Users  4) Orders  5) Panels/servers  6) Logs  7) Jobs & health  8) Backups & updates  9) Settings & admins  0) Exit`.
  - **Dashboard:** services up/down, version, uptime, today's orders/revenue, pending receipts, queue depth, panel health.
  - **Payments review:** pending list -> choose one -> extracted data vs expected + risk flags -> `1) approve  2) reject  3) ask for new receipt  4) open in web panel` (image viewing via the web panel link, since terminals can't show it); reject reasons chosen from a numbered list.
  - **Users:** recent/search results chosen by number -> actions: block/unblock, add credit (preset amounts), view services, extend/add traffic.
  - **Logs:** `1) live all  2) web  3) worker  4) errors only ...`.
  - **Backups & updates:** backup now, list/restore, export/import, update from bundle, rollback.
  - **Settings & admins:** maintenance on/off, domain, tokens, create admin, reset password/2FA, revoke sessions. **Bot content and plans** toggles plan and menu availability and edits the Persian or English welcome, rules, guide, connection guide, and maintenance messages.
- `miranabot` is also the **break-glass path**: shell access to the server is the trust boundary, so lost password/2FA is recoverable here without weakening the web login.
- On a deployed host, the initial `miranabot` screen shows the panel address
  and offers web setup, updates, status, and the full management console.
  Web setup covers the address, public HTTPS, the SSH tunnel, and enrollment.
- Every mutating command writes the same audit log as the web panel.

### Private Telegram management

The active installation owner can send `/admin` directly in the main
bot's private chat after linking a numeric Telegram ID. Each additional bot
can use its own assigned Telegram ID. When no separate ID is configured it
uses the installation's linked owners. The owner's private console uses the
current assigned identity and bot ID, without a one-time code, time limit,
or per-user admin throttle. Signed buttons are bound to the Telegram ID,
bot ID, and an authorization generation. Reassigning the owner or changing
the linked account prevents the previous identity from using old controls.

Other authorized administrators of the main bot can create a single-use
code from an active web session and consume it with `/admin CODE` within
three minutes in the linked private chat. Their Telegram session follows the
issuing web session and expires within 30 minutes. Database backups exclude
these temporary grants. The owner assignment remains part of the installation.

The main screen has short entries for sales, plans and panels, content,
settings, system, and access. The language shortcut switches immediately
between Persian and English. Each administrator keeps a separate choice for
each bot. Until they choose, the console uses that bot's default language.
Changing the management language leaves the customer language setting intact.

Settings are grouped by storefront, payments, membership, alerts, reports,
bot status, and marketing. Details show the current value and its effect.
Use choices or type values directly in the chat. Money inputs are in tomans,
apart from the explicitly labelled payment offsets in rials. Editors cover
receipt risk fields and signal weights, first-order offers, referral rewards,
membership campaigns, plan families, feature flags, and report destinations.
List editors show a copyable input format for existing entries. Edits use a
preview and confirmation. The report screen can queue a test for each saved
forum destination. Settings are stored in the selected bot's scope.

The Access screen lists the administrator's effective permissions. In the
main bot, authorized administrators can review installation roles and
permissions. The owner can change non-owner administrator roles and status.
Role permission changes are limited to grants the actor can delegate.
The owner and scoped operator roles keep their protected permissions.
New web administrator credentials and sales-bot owner assignments use the
web panel. Writes use the application audit log. Installation updates use
the main bot and require an enabled host update service and confirmation
of the version. The forum shortcut opens private chat.

### Additional Telegram sales bots

An installation has one owner account and retains its original bot. The owner
can register up to eight additional Telegram bots from **Sales bots** in the
main web panel. The installation owner's session authorizes changes. Mirana verifies
the Telegram identity, encrypts the token and webhook secret, and starts each
bot disabled. The selector opens the dashboard for the chosen bot. Installation
roles and administrator accounts are managed from the main dashboard. Edit
an additional bot to change its panel label, Telegram display name, owner,
or BotFather token. A replacement token must resolve to the same Telegram bot
ID. Existing data and authenticated web sessions stay with the installation.
Telegram-only owners have access in their assigned private bot console.

Each bot has its own settings, catalog, locations, VPN panel configuration,
texts, customer records, wallet, payments, receipts, support tickets, Telegram
grants, forum destinations, and jobs. The same Telegram account can use two
bots independently. An external subscription can be linked to only one bot
in the installation. The owner can register the same payment card in several
bots. Checkout reserves bank-transfer amounts across the installation, rejects
identical receipt images across bots, and blocks capture when the same tracked
transfer was already credited in another bot. A card's daily cap is per bot.

The bot mode follows the installation. The original webhook URL is unchanged.
Additional webhooks use `/tg/webhook/{bot_id}` and a separate secret. Only the
webhook Mirana registered for that bot may be replaced or removed automatically.
Disabling a bot pauses processing and retains its settings, records, and queue.
Use full installation exports for migration and recovery. Backups delivered
to Telegram expose only the selected bot's encrypted data.

The Femify preset seeds bilingual storefront copy, branded menu buttons, the
`Femify -` config prefix with random digit tags, and the four draft sizes in
each of Softie, Cutie Plus, and Princess. Drafts are disabled, cost zero, and
have no destination. The owner sets prices and assigns destinations before sale.

Connection delivery can use the subscription URL or a single direct config,
and optionally display remaining traffic and duration inline on the config
name or as a separate Remnawave-style informational entry (`config_stats_mode`).
Random collision-avoidance tags (`off`, `digits`, `alpha`, prefix/suffix, length
2–8) combine independently with custom prefixes and suffixes on new orders.
For additional bots, `panel_subscription` uses the current panel subscription
base for authorized subscription links and the saved 3x-ui email for display.
The setting starts enabled for new Femify storefronts. The main bot keeps its
stored links. A UUID-only import without subscription access stays linkless.
The Femify preset defaults to separate usage information. Subscription mode
shows enabled stats in the delivery message and keeps the original URL for
copy and QR. The subscription provider controls the imported client list.
The service override takes precedence over its original plan and the selected
bot's default. Imported services inherit the bot setting unless overridden.
Direct config mode reads the published 3x-ui raw subscription response and
selects a share link whose credentials match the service. A missing config is
reported as temporarily unavailable. The bot uses the selected format for
service links, QR codes and provisioning notifications.

## 17. Settings catalog (DB-editable)
Payment window minutes · unique-amount tail range · auto-approve mode/thresholds/limits · risk rule weights · trial plan rules · warning thresholds (days/GB) · force-join channels · support contacts · maintenance mode · referral rewards · broadcast limits · receipt retention days · allowed admin IPs · default language · currency display.

## 18. Backlog (designed for, built later)
**Payments:** crypto (USDT TRC20/BEP20, provider-abstracted), online gateways, bank SMS/notification forwarder for true confirmation, partial payments, installment/credit for trusted users.
**Panels:** Marzban, Remnawave, Hiddify, PasarGuard drivers; smart API scanner/sync with capability profiles.
**Growth:** reseller/agent accounts with min/max price rules, multi-level referrals, loyalty tiers and points, gift subscriptions, family/shared plans, A/B tests for prices and texts, segmented campaigns.
**Network:** auto node/link switching on block or slowness, per-location live quality display, in-bot speed test, smart location assignment.
**Intelligence:** usage-pattern plan suggestions, churn prediction and targeted offers, abuse/sharing detection, AI-assisted support replies.
**Experience:** personal branded subscription page, Mini App storefront, more languages, additional messengers via the messenger abstraction.
**Business:** analytics (LTV, renewal rate, per-location revenue), cost vs revenue alerts.

## 19. Open questions (answer before the relevant phase)
1. Exact 3x-ui 2.9.4 API surface and auth mode (token vs cookie): resolved in Phase 2 by read-only discovery.
2. Which inbound(s)/protocols to sell and how plans map to inbounds/locations.
3. Card details policy: number of cards, per-card daily limit, rotation.
4. Retention period for receipt images.
5. Domain name and when to switch webhook to HTTPS domain.
6. Backup destination (second disk, cloud, another server).
7. Production provider/specs and whether Docker may be installed there (OS is Ubuntu; dev host reaches Telegram directly: resolved).
