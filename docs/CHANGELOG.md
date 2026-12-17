# Changelog

## 0.5.25

- Keep storefront client names and subscription ownership separate, preserve old
  references on retry, and detect conflicting names during checkout.
- Use decimal GB in new plans, adjustments, receipts, Telegram, terminal and web.
  Existing byte quotas are unchanged. Reject non-positive resulting limits.
- Exercise independent purchase, wallet replay, delivery and renewal in both stores.

## 0.5.20 through 0.5.24

- Added multi-tunnel monitoring, receipt cards, quick renewal and service management.
- Simplified checkout and Telegram navigation, added configurable random names,
  and improved admin dashboard accessibility.

## 0.5.19

- Flag ambiguous health responses and redirects, bound the probe time and size,
  and report server errors as outages.
- Show remaining data and time alongside Telegram subscription delivery and
  refresh untouched Femify defaults when reapplying the selected preset.

- Added configurable random config name tags (`off`/`digits`/`alpha`, prefix or
  suffix, 2–8 characters), expanded `config_name` to 128 characters (`0023`),
  and preserved spaced `Femify - {name}` formatting.
- Set Femify storefront defaults to `Femify -` config prefix and random digits,
  alongside a polished first-time & ready subscription HTML delivery message
  with copy-text button, service shortcut, plan/location/quota/expiry summary,
  and Remnawave-style (`off`/`inline`/`separate`/`both`) config stats display.
- Added a unified service overview (bot, connection panel, optional subscription
  and tunnel status probes) and actionable smart alerts to the admin dashboard.

## 0.5.18

- Added an opt-in delivery setting for extra bots. New Femify storefronts use
  the current panel subscription base and preserve the 3x-ui client email.

## 0.5.17

- Ask for a configuration name on new Telegram orders and trials. Add
  per-bot prefix and suffix settings, and show the saved name on delivery.
- Show the wallet balance, expected remainder, or shortfall before checkout.
- Return customers to the original order from a linked top-up or receipt notice.
- Add order search and a support timeline for payment and provisioning events.
- Add per-bot webhook, queue, and panel health to the sales-bot dashboard.
- Verify a release with PostgreSQL and build the panel before publishing its tag.

## 0.5.16

- Shortened the private Telegram management menu and added an independent
  Persian or English preference for each administrator and bot.
- Added editors for advanced Telegram bot settings, including receipt risk,
  payment offsets, plan families, feature flags, and marketing policies.
- Added a private access screen for viewing permissions and managing
  role assignments and delegable permissions from the main bot.

## 0.5.15

- Reworked private Telegram settings into six categories with current values,
  explanations, custom input, and confirmation. Configure wallet presets,
  trial access, alerts, and forum report destinations from the bot.

## 0.5.14

- Require password and two-step verification at web sign-in. Administrative
  actions use the active session and role permissions.
- Open private Telegram management directly for the configured owner. Set
  or change an additional bot's Telegram owner, names, and replacement token.
- Choose whether the bot delivers a subscription URL or one directly usable
  config link, with overrides per plan and per service.
- Allow a payment card to be registered in multiple sales bots with shared
  amount reservations and protection against crediting the same receipt twice.
- Show specific payment card validation errors.

## 0.5.13

- Added Femify menu styling and plan-screen copy, with targeted setup for an
  already registered additional bot.

## 0.5.12

- Manage extra Telegram sales bots from one owner dashboard, with independent
  shop data, settings, payments, support, and jobs. Existing installations keep
  their original bot and data. New bots start disabled and can use Femify.
- Added optional plan families and a Femify setup command with bilingual bot
  copy and 12 editable subscription drafts.

## 0.5.11

- Keep the linked owner's private Telegram management active after a one-time
  activation. Confirm sensitive actions separately from the web dashboard.
- Display familiar GB labels and let the owner choose plan button details.
  Upgrade stock text without replacing customized labels.
- Send encrypted database backups to an optional forum topic. Separate
  delivery retries from local backup and restore.
- Look up forum topic IDs in Telegram and test saved routes from Bot Settings.
  Route General messages without a thread parameter.

## 0.5.10

- Set a panel's subscription base URL from the plan editor, preserving the
  plan fields and making the destination selectable after setup.
- Group the Telegram owner console into four menus. Add service browsing,
  panel inbound sync, price changes in tomans, and direct web dashboard links.
- Show bank card digits during entry and in the owner's card details.
  Allow routine settings changes after login and share a pending confirmation
  across protected web actions.
- Enter wallet top-up presets in tomans. Add editable, platform-specific
  connection guides with app instructions and download links.

## 0.5.9

- Display plan prices in tomans in the Telegram admin console.
- Explain rejected plan and location changes in the admin panel.
- Verify a plan entered in tomans through browser setup, wallet purchase,
  provisioning on the selected 3x-ui inbound, and subscription delivery.

## 0.5.8

- Show the original 3x-ui inbound ID with the inbound name and port. Show
  the concrete panel and inbound for each plan destination.
- Enter and display plan prices in tomans while saving exact integer rials.
- Validate supported and configured destinations before offering new sales.
  Allow an owner to configure the subscription base URL with step-up.

## 0.5.7

- Added custom dashboard HTTPS ports, public certificates via TCP 80, and a
  local CA option for hosts where both default ports are occupied.
- Combined deployment migration and seeding, reused completed images, and
  removed the second copy of application code from the runtime image.
- Opened the terminal console directly and deferred imports for payment,
  Telegram, and administrator operations.

## 0.5.6

- Added GitHub-tag updates to the terminal and opt-in, owner-confirmed updates
  in Telegram. Both use the deployment backup, health and rollback checks.
- Added a terminal web setup menu for panel access, HTTPS, SSH tunneling and
  first-owner enrollment.
- Added Telegram administrator account settings with role, status and Telegram
  link information, plus enable and disable actions for non-owner accounts.

## 0.5.5

- Made `miranabot` the terminal command and kept `botctl` available for
  existing scripts.
- Check PostgreSQL credentials before building application images and show how
  to resume setup when an existing database needs its original configuration.
- Added a lightweight terminal landing screen with the panel address, a
  copyable SSH tunnel command, and direct access to domain setup.
- Made Telegram authorization discoverable in web navigation and added a
  private management shortcut for linked owners. Grouped the Telegram
  console by customers and sales, bot content, and system settings.

## 0.5.4

- Consolidated production polling into the web process and gave all four
  containers stable names. Simplified the terminal status table.
- Trimmed the Git deployment snapshot and compressed offline bundle to
  runtime files and the compiled panel in release tags.

## 0.5.3

- Removed automatic UFW installation and activation from setup, upgrades, and
  domain changes. Firewall policy is managed by the server operator.
- Packaged the compiled panel in Git release tags, built app and proxy images
  in sequence, and cached Python dependencies across source updates.
- Reduced idle overhead with file-based worker and bot probes, deferred OCR
  library loading, and fewer duplicate periodic queue checks.

## 0.5.2

- The Linux installer accepts Ubuntu 26.04 LTS and 26.10 and uses the official
  Docker package suite for each supported Ubuntu release.

## 0.5.1

- Moved interactive setup, owner enrollment, and service status into the
  installer for a short Git Quick Start. Setup works as root or uses sudo.

## 0.5.0

- Plan volume is entered in decimal gigabytes in web administration.
- Owners can see full saved card numbers. Other roles receive masked numbers.
- Grouped bot settings offer direct editors, and Telegram administration
  can change supported operational settings with confirmation.
- Added web interface language and theme preferences and authenticated
  password changes with revocation of existing sessions.
- Added direct installation and upgrades from a private tagged Git checkout.

## 0.4.2

- Prepared the Linux installer and documented the private release and update
  workflow.
- Show specific validation messages on the web 3x-ui registration form,
  including invalid URLs, conflicting login methods and duplicate panel names.
- Distinguish 3x-ui network, authentication and response failures during
  connection checks and inbound sync.
- Added **Add an existing subscription** to the Telegram My services screen.
  It attaches one matching 3x-ui client by update link or UUID, shows usage
  and expiry, and leaves the existing panel client and orders intact.

## 0.4.1

- Added ready-to-use Persian and English copy for the customer bot. The new
  defaults cover onboarding, shopping, payments, wallet, service management,
  connection instructions, and support.
- Added contextual icons to the stock customer menu and matched the heading
  styling in the web preview. The migration refreshes stock copy and leaves
  existing custom text and menu icons in place.

## 0.4.0

- Added a role-aware Telegram admin panel in private chat. Open it with a
  one-time code issued after identity confirmation in web Account Security.
- Added confirmed plan and menu availability changes and bilingual bot message
  edits to the Telegram panel and `botctl`. Telegram also shows orders,
  receipt review, user status, maintenance, and the job queue.
- Refreshed the customer menu, purchase screens, service controls, and wallet
  with clearer labels, more spacing, and native Telegram button styles.
- Migrated stock menu rows and copy in place while preserving customized
  layouts and text. The web menu preview shows the primary purchase button.

- Restyled `botctl` as a compact terminal menu with a Mirana wordmark,
  aligned descriptions, and a numbered prompt submitted with Enter.
- Kept Compose readiness probes independent of application startup imports
  so health checks finish within their timeout on single-core hosts.
- Added an Ubuntu Compose installer and Windows bundle builder with update,
  rollback, portable encrypted archives, and localhost or public HTTPS.
- Added a numeric Textual terminal panel and shell commands for payment
  review, operations, and audited administrator recovery.

- Added fixed and percentage discount codes, a configurable first-purchase offer, and time-bound Telegram membership campaigns.
- Added referral links, one-time wallet or service-day rewards for qualifying purchases, and a referral rewards report.
- Added a protected operator role with assigned-user visibility, scoped discounts, optional price and budget limits, and its own activity history.
- Route receipt intake, completed purchases and renewals, and operational alerts to configurable Telegram forum topics.
- Send a daily Tehran-time summary with separate counts and totals for purchases, renewals and wallet top-ups.
- Added the editable Mirana Telegram menu template with single and paired buttons in the admin preview.
- Show plan duration, volume and price before checkout. Keep navigation in the current message and bring subscription link, QR, remaining data and renewal together.
- Added reversible migration `0009_menu_layout` for the stock template. Existing menu order and text customizations are preserved.
- Added panel monitoring, automatic maintenance, reconciliation reports and Telegram alerts.
- Added scheduled segmented broadcasts with delivery reporting, pacing and cancellation.
- Added Telegram and web support tickets, encrypted backups with a tested restore, and seven-day receipt image retention.
- Show a scannable QR and manual key for authenticator setup. Distinguish an invalid code from an expired setup in the web panel.
- Enable password-only sign-in for the unenrolled owner on the localhost development panel and allow two-step verification from Account Security.
- Preserve a pending authenticator setup when a mistyped code is rejected, within the enrollment attempt limit.
- Show owner password requirements before authenticator setup and retry short or long passwords in the terminal.
- Added the Persian RTL web admin panel, with a self-hosted font, Jalali dates, light and dark themes and role-aware navigation.
- Added browser workflows for receipt review, catalog and access management, and the Telegram menu and translation editor.
- Added session management, same-origin static delivery with CSP, generated API types and browser tests with isolated PostgreSQL data.
- Added the private administrator REST API, authenticated OpenAPI contract and receipt/alert event stream.
- Added password and second-factor login, Passkeys, recovery codes, revocable sessions, CSRF and step-up.
- Added audited resource management, role permissions and migration `0007_admin_api`.
- Added local Persian and English receipt OCR, confidence gates, duplicate checks and risk-assisted review.
- Added configurable approval modes and receipt strike limits, labeled evaluation tooling and migration `0006_receipt_risk`.
- Edit Telegram menu screens in place and retire old photo controls when navigating back.
- Added card transfer reservations, per-card limits and private receipt review in Telegram.
- Added wallet top-ups, wallet checkout, ledger history and authenticated failed-order refunds.
- Added Argon2id and TOTP enrollment for the first owner, masked card management and migration `0005_payments`.
- Added subscription catalog and quotes, order states, and guarded staging payment simulation.
- Added retry-safe provisioning, encrypted links, QR delivery, service management and free trials.
- Added usage synchronization, renewal reminders, dead-letter alerts and migration `0004_commerce`.
- Added the aiogram bot core with Windows polling and authenticated webhook delivery.
- Added PostgreSQL conversation state, localized texts, signed menu callbacks and runtime access checks.
- Added bot integration tests for live menu edits, language restart, membership, throttling and webhook validation.

- Added 3x-ui v2.9.4 read-only API discovery and sanitized fixture capture.
- Added direct support for local `cookies.txt` exports in the discovery tool.
- Added the 3x-ui driver with encrypted panel configuration and CLI commands.
- Added recorded read fixtures and fake-server contract tests for client operations.
- Handle the 3x-ui v2.9.4 restriction on deleting an inbound's last client.
- Verified the client lifecycle on an isolated instance of the official Linux v2.9.4 release.

## 0.2.0 (2026-11-24)

- Added the Phase 1 PostgreSQL schema and reversible Alembic migration.
- Added the append-only wallet ledger, audit service, typed runtime settings, and secret encryption.
- Added PostgreSQL job leasing, retries, dead-letter state, worker, and periodic scheduling.
- Added `botctl seed` for settings, texts, the menu tree, and roles.
- Added PostgreSQL integration tests for migration, concurrency, job recovery, and seeding.

## 0.1.0 (2026-11-24)

- Added the Phase 0 Python project, environment configuration, and developer checks.
- Added structured logs with redaction, request correlation, and API probes.
- Added the async PostgreSQL connection layer, Alembic baseline, and worker entry point.
- Added `botctl doctor`, `migrate`, `config get`, `config set`, and `telegram-test`.
- Added tests for settings validation, CLI secret handling, log redaction, and API probes.
