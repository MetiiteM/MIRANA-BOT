# Decisions

## Monitoring and subscription usage in 0.5.19

Only recognized successful status responses can turn a probe green. The
dashboard discards unrecognized payloads to avoid echoing remote content.
FemiSub reads its own usage preference when producing a subscription. Mirana
keeps subscription URLs intact and formats the Telegram message locally.

## Unified dashboard overview and smart alerts

Extend `GET /api/admin/dashboard` with Tehran-day sales counts, pending
provisioning orders, four-layer service status (`bot`, `panel`, `subscription`,
`tunnel`), and actionable alerts that surface probable causes, remediation
steps, and collapsible technical details only when an issue exists. External
status probe settings (`tunnel_status_url`, `subscription_status_url`) default
to empty strings and accept only HTTPS or loopback HTTP URLs without
credentials so unconfigured installations never issue outbound probes or hardcode
operator endpoints.

## Femify subscription delivery

Reuse the selected bot's encrypted panel subscription base and the stored
client reference. Resolve the address at display time so previously issued
services follow a base change without rewriting records. Only a service already
entitled to a subscription link can use this path. Direct config lookup still
uses its original source. Display the last recorded client email verbatim.

## Apply the Femify design to a registered bot

The setup command accepts the registered Telegram username and opens that bot's
storefront schema before writing. Existing plan markers protect edited drafts.
Menu icons and labels are refreshed from their stock values, and the compact
layout applies when the original button order and row grouping are present.

## Optional Femify storefront

Plan families are an ordered database setting. Existing plan tags associate
offers with a family so categorization uses the current catalog model and order
snapshots. The Femify setup command seeds brand copy and disabled drafts on the
chosen installation. Its draft markers allow setup to be rerun without resetting
operator-assigned prices, destinations, or edited copy.

## Persistent private Telegram owner access

- After a confirmed one-time code exchange, keep the owner's routine grant
  separate from web session lifetime. Check the role, account security
  version, second factor, Telegram ID and bot ID on every access.
- Link sensitive actions to a fresh web authorization. Web expiry or sign-out
  ends that authorization. Explicit revocation ends the owner grant and
  invalidates its signed keyboards. Other administrators keep timed grants.
- Omit Telegram grants from database archives so restoring an older backup
  cannot restore a revoked grant.

## Storefront labels and Telegram report delivery

- Default plan buttons to name and price. Offer data and duration in place
  of the name or alongside it. Display GB using the existing 1,024-based
  data allowance so current plans and remote quotas keep their byte values.
- Store encrypted Telegram backup delivery as a separate retryable job.
  Recheck the saved destination at delivery time and keep the local archive
  available when upload is unavailable. Run dumps and uploads separately
  from regular worker jobs. Apply the cloud Bot API file limit.
  [Telegram Bot API](https://core.telegram.org/bots/api#senddocument)
- Use per-purpose destinations and a test message to verify each saved
  route, following operational patterns in
  [3x-ui](https://github.com/MHSanaei/3x-ui/releases) and
  [Remnawave backup tooling](https://github.com/PEDZEO/remnawave-panel-backup-telegram).

## Wallet preset units and connection guides

- Keep stored wallet presets in integer rials. The web editor converts
  tomans on save and displays the exact converted amount, including one
  fractional toman digit. Existing presets may be intentional and retain
  their stored value until edited.
- Store the connection app list in settings with a typed, menu-authorized
  editor and reject stale writes. Give each entry a stable ID to keep
  older Telegram buttons from opening a different app after an edit.
- Apply the same list of routine settings in web and Telegram
  administration. Sensitive changes retain the five-minute step-up check.

## Plan destinations and price input

- Store names and ports from the panel's inbound list. Preserve the mapping
  key when the remote name or port changes. A resync populates ports for
  older mappings.
- Keep plan-to-location associations as the fulfillment source. The admin
  API exposes the associated panel and inbound so the UI and checkout
  derive the route from the same records.
- Convert tomans to integer rials at the web form boundary. One fractional
  toman digit preserves existing prices that contain an extra rial.
- Exercise the browser and Telegram checkout against the same isolated
  PostgreSQL schema. Use the recorded 3x-ui contract for sync and provisioning
  so the test can verify the sale's actual inbound without writing to a live panel.

## Custom HTTPS ports and faster deployment

- Use polling for custom public ports and keep the standard-port webhook.
  Public certificates on custom ports use ACME HTTP-01. The local CA
  option only requires the selected HTTPS port to be public.
- Reuse the proxy's pinned build across releases with the same recipe.
  Keep versioned image names so existing release rollback works.
- Use the checked-out application code directly in the runtime image.
  Start the Textual console independently of the scriptable commands.

## GitHub and Telegram deployment updates

- The host pins one GitHub SSH repository and resolves numeric release tags.
  Confirmations bind to both the tag and its object ID. The host verifies them
  again before using the release's production files.
- An opt-in systemd timer reads only a release request from the web container.
  The application reads host status through its existing read-only bind mount.
  The host retains Git credentials and Docker access.
- Telegram administrator changes require a freshly verified owner and apply
  the same service and audit rules as the web panel. Owners can toggle
  non-owner account status from Telegram.

## Deployment recovery in 0.5.5

- Keep the existing CLI entry point available so scripts and release rollback
  work after introducing `miranabot`.
- Check both PostgreSQL credentials over the Compose network before building
  images. Require the existing configuration if the database volume survives
  an interrupted or manually removed installation.

## Linking existing subscriptions

- Search configured 3x-ui panels through their recorded inbound list
  endpoint. Compare the supplied URL with each configured subscription base
  and reject ambiguous credentials, including shared subscription IDs. Never
  make an HTTP request to the supplied URL.
- An existing panel Telegram owner must match the sender. For unassigned
  clients, require a private-looking identifier (a canonical random UUID or
  a subscription token). A UUID alone does not disclose a separate update
  link. An existing local owner takes precedence over a later claim; panel
  reconciliation hides the link if the remote owner changes.
- Preserve a single owner through the service's unique panel reference.
  External services have no bot adjustments or remote deletion, and linking
  neither provisions a new client nor creates an order.

## Customer copy in 0.4.1

- Use short headings, spacing, and contextual Unicode emoji in normal
  Telegram messages. Telegram clients control alignment, so the template
  relies on line breaks rather than fixed-width padding.
- Refresh stored copy only when it matches the previous default and has
  no recorded editor. Add icons to unchanged built-in menu labels with
  an empty icon field. Existing labels and menu order are preserved.

## Telegram administration and customer navigation

- Private chat is the management surface. Forum topics keep their configured
  reports and alerts. The group shortcut opens the private chat without a code.
- Web step-up issues a hashed, single-use code for the linked Telegram user
  and bot. Telegram access expires within 30 minutes and follows the issuing
  web session and administrator security version. Each callback is signed for
  that user and session. A change consumes a separate confirmation so a
  repeated tap cannot replay it.
- The authority for each mutation stays in the existing audited services.
  The scoped Operator role continues to use its own web views. Administrator
  and role changes, refunds, and wallet adjustments retain their existing paths.
- Use Telegram's inline keyboard colors for primary actions and the final
  destructive confirmation. The migration refreshes only recognized stock
  row layouts and exact stock copy. The web menu editor owns further layout
  and translation changes.

## Phase 11 packaging

- The hosted terminal opens a small host-side menu so web access, domain
  setup, and status can be reached without starting the container CLI.
- The linked owner shortcut enters the existing Telegram authorization flow.
  A linked identity alone grants no management permissions.
- Polling installations run the Telegram dispatcher in the web service. Both
  Telegram modes share the web process and database session factory, while
  PostgreSQL, Caddy, and the job worker each keep their own container.
- Tagged installations and offline bundles stage the backend, deployment
  files, migrations, and compiled panel. Development trees stay in Git.
- Host and provider firewall policy belongs to the operator. Installation
  and domain changes preserve policy on hosts shared with other applications.
- Private release tags include compiled frontend assets. This moves the Node
  build to the release machine and keeps the server installer on the existing
  Git access path. Docker keeps Python dependencies in a cacheable layer.
- The installer pairs each accepted Ubuntu version with its official Docker
  package suite. The supported versions follow the
  [Docker Engine support list](https://docs.docker.com/engine/install/ubuntu/#os-requirements)
  at the time of release.
- The terminal panel takes layout cues from the [BackPack CLI](https://github.com/AminMGMT/BackPack/blob/main/docs/cli-menu.md).
  Mirana renders its own wordmark and numbered choices with Textual. The
  prompt accepts Enter to submit a choice and keeps confirmation defaults.
- The bundle contains the Vite build so the production build does not need
  a Node registry. The host controller uses the Ubuntu system Python.
- Polling mode uses Caddy's local CA over the SSH tunnel. Public mode
  requires a trusted HTTPS response from the same installation before
  registering the webhook.
- The compose database has a separate maintenance role. Restores stage the
  dump in a fresh database and promote it in a single rename transaction.
  An encrypted snapshot and durable recovery record precede migrations.
  Caddy, polling, and the worker hold new work until the checks commit.
- Move archives use scrypt and authenticated encryption. The destination
  keeps its installation identity, routing, and PostgreSQL credentials.
- First-owner setup uses an expiring one-time code printed at the trusted
  shell. Recovery replaces second factors only after verifying the new
  authenticator and invalidates the old factors and sessions.

## Phase 10 marketing

- A discount is reserved against one order. PostgreSQL locks serialize the
  limits for the code, the member and the operator budget. Pending quotes
  release expired capacity, while receipts in review retain their price.
  The automatic welcome offer is checked when creating a first-purchase quote.
- Attribution is set on the first Telegram registration from an opaque
  invitation token. Self-invites and later attempts to change attribution
  are excluded. An eligible completed paid purchase queues a reward.
  Reward creation and wallet credit share a transaction. Day rewards are
  applied from a service screen and become available again after a failed job.
- The protected Operator role grants access to its assigned customers, its
  discount codes and its activity history. Optional limits cap each discount,
  enforce a final price floor and bound total reserved discount spend.
  Configuration and assignment require recent administrator authentication.

## Telegram admin reports

- Receipt topic messages contain the internal payment reference and invoice
  amount. Receipt images and review actions stay in the authorized private
  reviewer flow and admin panel.
- The errors topic supersedes the general alert chat destinations when it is
  configured. Queued topic events keep their original destination and a worker
  skips them if the route changed before processing.
- A daily queue slot is keyed to Tehran midnight and runs one minute later.
  Retries use the original midnight cutoff. Completed sale events and wallet
  top-up credits are counted separately so spending a wallet credit does not
  count the original deposit as a second sale.

## Mirana Telegram menu template

- Each menu button can share the preceding row if it contains one button.
  Both the bot and web preview group siblings by saved order and then
  apply visibility. Hiding a button keeps a visible sibling on its row.
- Migration `0009_menu_layout` installs the template order on menus with
  the original root sibling order and sort positions. It refreshes text
  values that still match the old stock copy and have no editor recorded.
- Subscription links up to Telegram's copy-button limit can be copied
  directly. Longer links open a text screen. The QR opens separately and
  has a close button so the user's service screen stays in the chat.

## Phase 7

- Web authentication uses the same Argon2id credentials and TOTP counter as
  CLI administrator operations. A one-time, origin-bound WebAuthn challenge
  additionally verifies the relying party ID, user verification and the
  signature counter. Recovery codes are high-entropy and stored as digests.
- Login challenges, session and rate-limit state are in PostgreSQL. Session
  tokens are stored as digests. A credential or role change that revokes
  access increments the administrator's security version. Requests check
  current account status and role permissions.
- The optional IP allowlist reads the peer address provided by the ASGI
  server. Production admin requests require a configured HTTPS origin and
  a trusted HTTPS ASGI scheme. State changes check that origin and CSRF.
- Plans, locations and cards are deactivated to preserve payment and order
  history. Panel deletion removes local configuration and is blocked while
  the panel is referenced. Service deletion uses the existing
  provisioning queue. Job retry is limited to recoverable sync and
  notification jobs.
- SSE reads a permission-filtered event stream from the append-only audit
  log without holding a database transaction during delivery. The event
  stream carries identifiers and timestamps. Receipt evidence is fetched
  through its own authorized API.

## Phase 6

- Tesseract reads private receipt images locally in a subprocess with a time
  limit. OpenCV prepares the image and provides a perceptual hash. The worker
  saves amounts, timestamps, field confidence, masked digits and a keyed
  tracking digest. Raw OCR text and raw metadata stay out of storage and logs.
- Automatic approval requires an explicit amount limit, an eligible account,
  a full destination-card match, an exact amount, a successful status, a
  timestamp wholly inside the window and a readable tracking number. Hard
  failures override score weights. The mode must allow automatic approval
  both at submission and when the worker commits the result. The default is
  assisted review with the automatic amount limit set to zero.
- Assisted review lists the highest recorded risk first. Image editor
  metadata, unusual framing and uneven compression contribute advisory
  weights. Manual decisions still require a reviewer to verify the transfer
  against the destination account.
- Three rejected receipts within the current strike cycle trigger a
  twenty-four-hour limit on new card transfers and reduce trust by one. An
  administrator's confirmed forgery decision applies the threshold in one
  step. Current reservations remain available for receipt submission.
- Retain the private receipt image for seven days after approval or
  rejection. The Phase 9 retention job will remove that image from
  PostgreSQL while preserving outcome evidence and duplicate fingerprints.

## Phase 5

- Payment allocation serializes across destination cards. A PostgreSQL
  partial unique index also enforces exact-amount uniqueness for active
  transfer reservations. Cards are chosen by priority then least recent
  assignment at the same priority. Per-card daily limits count assigned
  transfers from Tehran midnight, including active reservations and
  approved payments.
- A pending bank transfer holds its checkout until expiry or review. This
  prevents paying the same order from the wallet while its transfer is
  pending. For an existing service, the same hold protects against racing
  changes or deletion before a paid adjustment can be applied.
- Payable amounts are shown in Rial and their Toman equivalent. The wallet
  credits the entire amount confirmed for top-ups. Failed-order refunds use
  the exact captured amount. The review queue is bound to individual
  Telegram accounts linked to the `payments.review` permission.
- Receipt storage lives in PostgreSQL to commit the private image alongside
  the review state and notification jobs. Re-encoding and exact duplicate
  checks precede review. Images are encrypted with the application key and
  backups of PostgreSQL include the encrypted receipt payloads.
- Local card changes and refunds require a fresh password and TOTP proof in
  the same transaction as the change. The first-owner setup is available
  through the local CLI. Retention duration for receipt images remains an
  operator decision.

## Phase 4

- Catalog locations map to a specific panel inbound. Existing locations without
  that mapping require configuration before they become purchasable.
- A purchase snapshots the selected offer. Payment freezes the expiry and
  quota targets and, for a new order, reserves a durable local service ID.
  Workers use that ID for the remote identity and serialize writes to the
  same inbound. A retry applies the same targets even after a process crash.
- Renewal adds the current plan's duration and quota. Duration additions and
  traffic additions apply just the selected entitlement. The three options
  use the current plan price while dedicated add-on prices are unavailable.
  Renewal grants unlimited traffic if the service or the current offer
  already grants it.
- Expiry warnings default to three days and traffic warnings to 90 percent
  of quota. A warning is queued once per expiry date or quota. The delivery job
  retries Telegram failures. A lost response can cause a repeated delivery of
  the same message while the service and entitlements remain idempotent.
- The tagged 3x-ui release keeps at least one client per inbound. The worker
  disables a service that is the final client when the driver reports that
  specific restriction. It clears the local link and records deletion.
  The driver has no subscription link rotation capability.

## Phase 0

- The API supports liveness before database setup. Readiness uses a bounded
  `SELECT 1` on an async PostgreSQL connection. The initial Alembic revision
  establishes tracking before Phase 1 defines the domain schema.
- Telegram checks use the configured development token for `getMe` when one
  is available. They use an explicit proxy setting, ignore ambient proxy
  variables, and disable redirects to protect credentials in request URLs.
- Direct Python dependencies are pinned in `pyproject.toml`. The check script
  audits the dependencies installed in the active development environment.
  Frontend checks begin when the frontend has a package manifest.

## Phase 1

- Ledger writes acquire a transaction-scoped lock on the idempotency key and
  a row lock on the user. The transaction calculates balance from the ledger
  and updates the cache. PostgreSQL guards the ledger and audit tables against
  direct updates, deletes and truncation.
- Each settings write gets a new database revision. Readers check the
  revision before reusing a validated cache entry, so a committed change is
  visible across processes. Runtime settings contain business options and
  `APP_ENCRYPTION_KEY` stays in the environment.
- A job claim has a lease and an opaque token. While an active handler runs,
  its transaction locks the job row. Database effects and completion commit
  together. External effects in future handlers need their own idempotency.
  Expired claims back off, failed jobs stop at their attempt limit, and
  periodic jobs are deduplicated by schedule key and UTC slot. Schedulers
  enqueue the current slot after downtime.
- `botctl seed` inserts missing defaults and retains operator edits. It seeds
  roles without an admin account. Receipt review defaults to assisted, with a
  30-minute payment window and an initial 1–999 Rial tail range. Persian and
  Toman are the starting display defaults.

## Phase 2 discovery

- Use the panel operator's existing session and a fixed list of read-only GET
  handlers verified in the `v2.9.4` source. Collect no credentials in files.
  The operator reviews captures before they become driver fixtures.

## Phase 2 driver

- Store a private identity key per panel with its encrypted credentials.
  Derive independent UUID, email and subscription identifiers from that
  key and the stable service ID. Preserve the key when changing panel login
  credentials so provisioning retries keep the same identity.
- The separately configured subscription base URL supplies the subscription
  origin and prefix. It can differ from the management interface.
- Use the tagged cookie API for VLESS and VMess. The fake panel exercises
  write handlers. Real write tests require a separate staging instance.
- Apply absolute updates in retryable order flows. Reconcile ambiguous
  write responses against the selected client and report uncertainty when
  the observed state is unavailable or inconclusive.
- Respect the tagged panel's one-client minimum. The staging lifecycle runs
  on an inbound with a synthetic baseline client so the lifecycle client can
  be removed through the same API used by the driver.

## Phase 3 bot

- Run one dispatcher process per bot. Polling is the development entry point
  and FastAPI handles webhook delivery when configured. The app validates the
  Telegram header and limits the update body. Deployment owns webhook registration.
- Persist FSM state and JSON data per bot, chat, user and conversation context.
  PostgreSQL merges concurrent data patches. In-process event isolation
  serializes handlers sharing the same FSM context.
- Read the latest committed menu and text on use. The text cache retains
  parsed template segments keyed by their source content. A committed edit
  takes effect at the next read. Templates are plain text with `{{ name }}`
  placeholders and all rendered content is HTML-escaped.
- Callback signatures bind the route to the bot, chat and user. The menu
  checks the node and its ancestors at click time. `roles` allows any
  matching application role (`user` in Phase 3), `trust` sets the minimum
  user trust level, and `flags` requires every listed `bot_feature_flags`
  entry. Invalid visibility data hides the node.
- Throttle private bot commands and callbacks per user to a burst of five
  with one token replenished per second. Maintenance and channel membership
  settings are read from the runtime settings store.

## Phase 8 web administration

- Serve a single Vite build at `/` and use fragment routes for bookmarks.
  FastAPI can reserve its API, Telegram and health paths. Static files with
  build fingerprints use immutable caching. The HTML shell revalidates on
  navigation.
- Use the installed Vazirmatn assets, a same-origin API client and a strict
  content security policy. Keep the CSRF token in memory and reload it
  through the authenticated session endpoint after refreshing the page.
- Reorder sibling menu nodes atomically through the menu API. Buttons offer
  an equivalent to drag and drop on touchscreens and with a keyboard.
- Run the browser acceptance test against a temporary PostgreSQL schema
  and a loopback API. Receipt approval and menu writes share the same
  services used by the Telegram bot.
- Allow enrollment from Account Security for the first local development
  owner. Password-only authentication is scoped to the configured localhost
  origin and a loopback peer. Registering the first factor revokes all
  password-only sessions for that account.
- Return the authenticator QR modules in the private setup response and render
  them in the browser. Keep the provisioning secret out of URLs and retain the
  existing content security policy.

## Phase 9 operations

- Persist the automatic maintenance flag separately from the manual flag.
  A panel is down after three failed probes and recovered after two
  successful probes. The automatic flag depends on the enabled sales locations.
- Reserve broadcast attempts in PostgreSQL before delivery. The shared clock
  limits global sends and per-user attempt history limits chat sends. Retry
  confirmed rate limits. Record interrupted sends as uncertain.
- Encrypt the PostgreSQL custom-format stream with authenticated encryption.
  Validate it into a private temporary directory before calling pg_restore.
  Archive retention and live receipt image retention are independent.

## Additional sales bots

- Keep the original PostgreSQL schema as the installation and primary bot.
  Give each additional bot one schema, derived from its verified numeric
  Telegram ID. Use a single-schema PostgreSQL search path and qualify shared
  administrator identity explicitly. This lets existing catalog, commerce,
  support and job services keep their normal transaction boundaries.
- Create and migrate a new schema in the transaction that registers the bot
  and seeds its defaults. During installation upgrades, migrate disabled
  schemas too. Bind foreign keys for local business and Telegram records to
  the shared identity. Decline destructive downgrade while stores are registered.
- Run additional bot transports and job consumers inside the existing web
  and worker services. A scoped worker uses its own dispatcher identity, DB
  sessions, notification sender and backup folder. Full host exports still
  include every bot, and bot-level archives contain only the chosen schema.
- Scope the signed-in web routes, event stream and receipt images to the
  URL-selected bot. The owner switches bots with a full page load so cached
  records and event cursors cannot follow the switch. Only the installation
  owner has web and Telegram administrative access to additional bots.
- Permit the same bank card in separate bot catalogs. Serialize payable-amount
  reservations across the installation, and guard receipt submission and capture
  with shared locks on the image hash and extracted tracking digest. Each
  storefront retains its own ledger, payment records and configured card caps.
- Resolve the connection format at delivery time from the service override,
  original plan override and bot default. Read the configured raw 3x-ui
  subscription URL to obtain a direct config matching the service's client
  identity. Avoid caching credentials and treat unavailable direct configs as
  unavailable, including in ready notifications.


### Management sign-in and additional bot owners

- Validate the password and second factor when entering the web panel.
  Authorize operations from that session and audit protected changes.
- Give private Telegram access directly to the active configured owner of
  that bot. Use a Telegram-only audit identity when the assigned account is
  new. A different assignment disallows the previous Telegram identity;
  it does not give the assigned account installation-wide web authority.
- Reconcile additional bot transports and workers against the credential
  version. Keep the same Telegram bot ID when rotating a token so shop data,
  queues, callbacks, and customer ownership stay scoped to the same bot.

### Telegram settings

- Reuse the selected bot's settings, validation, audit log, and report queue.
  Keep the pending input and the confirmation bound to the signed private
  console. Edit the active settings message when typed input arrives.
- Store a private console language preference per administrator in the
  selected bot's existing settings. Default to the bot's customer language
  until the administrator selects a language from the console.
- Edit individual receipt and referral policy fields under the setting's
  transaction lock. Edit plan families and membership campaigns with
  line-based forms validated by the existing settings models.
- Give the main bot installation role controls backed by the same delegation
  checks and audit log as the web panel. Additional bots show effective
  permissions for their own scope.

### Configuration names and wallet confirmation

- Snapshot the final customer label at order creation and copy it to the
  service, storing up to 128 characters (`0023_config_name_limit`). Optional
  random tags (`digits`/`alpha`, prefix or suffix, 2–8 chars) prevent collisions
  independently of custom prefixes/suffixes, while custom prefixes ending with
  `" -"` (`Femify -`) preserve spaced formatting (`Femify - <name>`). Use the
  label with the existing deterministic suffix (collapsing duplicate hyphens)
  for 3x-ui client names while keeping UUIDs and subscription identifiers
  derived independently.
- Keep `config_stats_mode` (`off`, `inline`, `separate`, `both`) computed at
  delivery time from cached traffic and expiry so order snapshots stay clean,
  using a non-routable `127.0.0.1:443` info node when rendering Remnawave-style
  separate stats while keeping QR codes pointing to the connectable link.
- Bind wallet confirmation to the expected order amount and recheck the
  ledger under the existing payment transaction at debit time.

## Checkout recovery, support timeline and bot health

- Keep the checkout reference on a top-up separate from its financial order
  link. Reopen through a signed Telegram button and check ownership again.
- Build the order timeline from existing state transitions, related payments,
  service events and the provisioning job. Apply each resource's read permissions.
- Query Telegram for webhook metadata and use recorded panel checks and
  scoped queue age. Keep identities and secrets out of health responses.
- Publish the private version tag only after the release workflow's PostgreSQL
  checks pass. Build the web assets into the tagged package commit.

## 2026-12-17 — Storefront labels and quota units

Keep stable credentials independent of the human-readable client name. Explicit
storefront formatting determines the name. A retry cannot adopt an unrelated
client with a matching label. No bulk rename or conversion of old plans is run.
Traffic is stored and sent as integer bytes. A legacy 10 GiB plan remains
10,737,418,240 bytes (10.74 GB displayed). Operators can edit future offers
individually without rewriting past purchases. Relative adjustments require a
finite quota and cannot turn a service into unlimited access.
