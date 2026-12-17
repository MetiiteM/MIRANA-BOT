# Mirana operations

## Prepare a standalone Femify installation

To run Femify alongside the main bot in one installation, see
[Add another sales bot](#add-another-sales-bot). For a standalone Femify
installation, use its Telegram bot token and a separate database. After the
application has installed and run its migrations,
preview the included catalog with `python -m app.cli.femify` from the project
environment. To apply it on a Compose installation, run:

```sh
sudo docker exec -it mirana-web python -m app.cli.femify --apply
```

Select `1` to confirm. Setup adds the Femify bot copy and 12 disabled drafts.
In the web panel, open Plans, enter each offer's price in tomans, assign an
available destination, then enable the offer. Keep its `family:` tag to show
it under Softie, Cutie Plus, or Princess. Family titles and descriptions can
be edited in the `plan_families` system setting. Rerunning setup preserves
existing draft edits and customized bot messages.

In Telegram, open `/start`, choose Buy subscription, select a family, and
verify that the enabled options show the right volume, duration, and price.

## Build on Windows

The source repository uses a version tag for each release. The local
`release` Git remote is a private bare repository. Keep it on the
development host or point that remote at a private repository you control.
Ubuntu can install directly from a private Git remote or a release bundle.

For each release, increment `VERSION` and update `docs/CHANGELOG.md`. With
the Python virtual environment active, run the following from the project
root. Run `npm ci --prefix web` first on a fresh checkout.

```powershell
python scripts/check.py
```

Push the release commit to `main`. In the private GitHub repository, run
**Verify and publish** from **Actions**, select `main`, and set **publish**.
The workflow runs the checks with PostgreSQL before publishing the version
tag with the compiled web panel.

For the local release remote, build the panel in a separate checkout and
attach the compiled assets to the release tag.

```powershell
$version = (Get-Content VERSION -Raw).Trim()
$releaseCheckout = Join-Path ([IO.Path]::GetTempPath()) "mirana-release-$version"
git worktree add --detach "$releaseCheckout" HEAD
Push-Location "$releaseCheckout"
npm ci --prefix web
npm run build --prefix web
git add -f -- web/dist
git commit -m "Package the web panel for v$version"
git tag -a "v$version" -m "Mirana $version"
Pop-Location
git push --atomic release main "v$version"
```

This keeps the compiled assets in the installable tag. The installer stages
the compiled panel and the files it needs to run, so tagged installs skip the
Node build and leave development files outside the deployed release.

Create a new version for each subsequent update. To package an offline
bundle from a tag that already contains the panel, run
`python scripts/build_bundle.py --skip-web-build` from that tag and keep the
resulting `dist/mirana-<version>.run` and `.sha256` together.
The compressed bundle includes the compiled panel, backend, migrations, and
deployment files. Local settings, database contents, and development files
are excluded.

## Install from a private Git repository

Use a private repository with read access for the Linux account doing the
checkout. If Git or SSH is missing, install `git` and `openssh-client` via apt
as part of the one-time GitHub setup.

1. From the account that will clone Mirana, run `ssh-keygen -t ed25519` if the
   account has no SSH key. Accept the default location and keep existing keys.
2. Copy the public key with `cat ~/.ssh/id_ed25519.pub`. Add it under the
   repository's **Settings → Deploy keys** and leave write access disabled.
3. Run `git ls-remote git@github.com:MetiiteM/MIRANA-BOT HEAD` to confirm access.
   If GitHub returns `Permission denied (publickey)`, check that the current
   Linux account owns the key you registered. [GitHub deploy keys](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)

Run the [Quick Start command](../README.md#quick-start) in an interactive
terminal. Clone as the Linux user that has the SSH key. The setup script runs
directly as root or uses `sudo` to install and start Mirana.

If cloning succeeded and setup was interrupted, resume with
`bash MIRANA-BOT/deploy/install.sh --setup` from the same directory. The installer
resumes an existing deployment and opens enrollment if the owner is pending.
If setup reports a PostgreSQL sign-in failure for an existing database, restore
the original `/opt/mirana/.env` before retrying. It contains the credentials
and encryption key used by that installation.

## Install on Ubuntu from a bundle

Use a dedicated systemd host running Ubuntu 22.04 LTS, 24.04 LTS, 26.04 LTS,
or 26.10. Allow at least 1 GiB of RAM plus swap and 3 GiB of free disk.
Run these commands beside the transferred bundle and checksum.

```bash
sha256sum --check mirana-0.5.7.run.sha256
bash mirana-0.5.7.run --verify
sudo bash mirana-0.5.7.run
```

The installer prompts privately for a Telegram token and offers a public
domain or an SSH tunnel. For automation, use `--non-interactive` and set
`MIRANA_BOT_TOKEN` in the installer's environment from your secret store.
`--bot-token` and `--domain` are also available. The private prompt and
environment option keep the token out of shell history.
If you reuse the development bot token, stop its Windows polling process
before enabling polling or a webhook on Ubuntu.

The token prompt and one-time owner code apply to both installation methods.
Quick Start opens the enrollment prompt and checks status automatically.
For bundle installs or to resume a canceled setup, run the commands below.

Use the printed enrollment code within 15 minutes.

```bash
sudo miranabot admin enroll
sudo miranabot status
```

Choose an owner username and password, then verify an authenticator code.
`sudo miranabot admin enrollment-code` can issue a fresh code while the
database has no administrator. Save web recovery codes from Account
Security after signing in.

### Local panel over SSH

Tunnel mode runs Telegram polling inside `mirana-web` and binds the panel to
loopback.
Run `sudo miranabot web-setup` and choose **Address and connection** to see
the address, certificate command, and SSH tunnel command. The same menu can
switch access modes, enroll the first owner, and show how to link Telegram.
Obtain the local CA certificate through SSH and trust it in the browser
profile or workstation certificate store used for administration.

```bash
ssh YOUR_HOST 'sudo miranabot domain certificate' > mirana-local-ca.crt
ssh -N -L 8443:127.0.0.1:8443 YOUR_HOST
```

Open `https://localhost:8443`. This origin is used for cookies, origin
checks, and passkeys. Production password and second-factor requirements
apply over the tunnel.

### HTTPS domain and port

Point the DNS records to the server and allow inbound TCP 80 and 443 at
the provider firewall. Run `sudo miranabot domain set YOUR_DOMAIN`. Mirana
checks public DNS, waits for a trusted certificate and its own health
response, and registers the Telegram webhook. Use `miranabot domain status`
to check the active address or `sudo miranabot domain clear` to return to
loopback TLS and polling.

If another service uses TCP 443, select **Public HTTPS domain** in
`miranabot web-setup` and choose **8443** or enter a free port between 1024
and 65535. For example:

```bash
sudo miranabot domain set panel.example.com --port 9443
```

Open `https://panel.example.com:9443`. With **Public certificate**, allow the
selected port and TCP 80 so Caddy can issue and renew the certificate over
HTTP-01. If TCP 80 is also in use, select **Local CA** or append `--local-ca`.
Allow the selected HTTPS port and use `miranabot domain status` to get the
certificate download command for your browser. Mirana uses Telegram polling
on custom ports. The installer leaves firewall configuration to the operator.

For unattended first-time setup, pair `--domain` with `--https-port` and
optionally `--local-ca`.

## Update and roll back

On **0.5.6 or later**, run `sudo miranabot updates` and choose **Check and
install from GitHub**. A Git installation remembers its GitHub SSH origin.
For a bundle or another checkout, select **Private Git repository** to set
the origin. The Linux root account needs the read-only SSH key and a verified
GitHub entry in its SSH known hosts. Run `sudo git ls-remote ORIGIN HEAD`
to verify access before enabling unattended checks.

To install from Telegram, first enable **Telegram update access** in that
terminal menu. In the web panel, link the installation owner's Telegram ID.
In the bot’s private chat, send `/admin` and choose **System → Mirana updates**.
Confirm the advertised version and reopen that
screen to see progress. The server checks for new tags every 30 minutes and
processes confirmed requests about once a minute. During installation the bot
and web panel may briefly disconnect. Use
`journalctl -u mirana-update.service -n 40` on the server to inspect failures.

To get the new menu on an older installation, update the existing checkout
once. Run this from the directory containing `MIRANA-BOT`.

```bash
git -C MIRANA-BOT fetch origin tag v0.5.25 && git -C MIRANA-BOT checkout --detach v0.5.25 && bash MIRANA-BOT/deploy/install.sh --setup
```

The installer preserves host settings and uses the same encrypted backup
and automatic rollback as a bundle update.
The first installation downloads the runtime images and dependencies.
Subsequent installations reuse completed images and the previous proxy image
when its build recipe matches. Migrations and defaults run in one process.

Transfer and verify the newer bundle. Run
`sudo bash mirana-NEW_VERSION.run --non-interactive` or
`sudo miranabot update /path/to/mirana-NEW_VERSION.run`. The installer builds
the candidate before pausing application services and making an encrypted
snapshot. It then migrates, starts the candidate, and checks PostgreSQL,
the worker, Caddy, and Telegram configuration. A failure after the
snapshot triggers restoration of the previous release and database.
An interrupted update with a pending recovery record is also recovered
at reboot or when the operator next runs `miranabot`.

In Telegram, **Settings and system → Administrator accounts** lists usernames,
roles, status, and whether Telegram is linked. A freshly verified owner can
enable or disable a non-owner account. Account creation, credentials, and
role changes are in the web panel.

`sudo miranabot rollback` restores the last pre-update snapshot. Export newer
data you need to retain before confirming the restore.

### Prepare a destination for sales

Open the panel's details and sync its inbounds. Sync again after upgrading an
existing installation to populate names and ports. Create a location by
choosing the panel and inbound, then select it under the plan's sale
destinations. Enter the plan price in tomans.
If the destination asks for a subscription base URL, set it from the panel
details and confirm the update.

## Back up or move to another host

- `sudo miranabot backup` creates an encrypted restore point under
  `/opt/mirana/history`. Use `sudo miranabot restore FILE` to restore a
  same-release archive from that installation.
- `sudo miranabot export [FILE]` produces one passphrase-protected archive.
  It includes PostgreSQL, encrypted receipt images, settings, and the
  environment secrets needed to decrypt existing data. The worker also
  creates nightly database backups with its configured retention policy.
- Install the same release on the destination in SSH tunnel mode with a
  separate temporary bot token. When ready to cut over, run `sudo miranabot stop` and then
  `sudo miranabot export` on the source. Copy the final export, keep its
  passphrase separate, and run `sudo miranabot import FILE` on the destination.
  The destination keeps its
  database credentials, local archive key, and domain configuration.
  Import restores the source bot token and application encryption key.
  Set the public domain on the destination after import if needed.
- Check the destination's `miranabot status`, web login, receipt access, and
  Telegram delivery before retiring the source. To resume the source,
  clear the domain on the destination if it has a webhook, stop the
  destination, and run `sudo miranabot start` on the source.

For numeric file menus, place move archives and update bundles under
`/opt/mirana/transfer` as root.

## Terminal panel and lost access

`sudo miranabot status` lists the four containers and their status.
Existing scripts can still use `botctl`.
`miranabot logs bot` reads the shared web and Telegram logs. `miranabot restart bot`
restarts `mirana-web`, because the two share a process in production.

Run `sudo miranabot` in an 80×24 or larger terminal. Select
**2 Management console** for operational settings and administrator accounts.
Use `ssh -t` when invoking the menu as a remote command. Type a choice and press Enter. Use 0 to go
back, 8 and 9 for pages, and 1 or 2 to confirm or decline a change. Enter by
itself selects the displayed default. Esc goes back from a text field.
Mutations write to the application audit trail. The private web panel
displays receipt images.

If an administrator loses access, use trusted shell access and select the
account under **Settings and admins**. The corresponding commands are

```text
sudo miranabot admin list
sudo miranabot admin reset-password ADMIN_ID
sudo miranabot admin reset-2fa ADMIN_ID
sudo miranabot admin revoke-sessions ADMIN_ID
```

The 2FA reset verifies a new authenticator code before replacing factors.
It invalidates old passkeys, recovery codes, pending challenges, and
sessions. Root shell access is privileged access to the deployment.

From the main menu choose **9 Settings and admins → 5 Bot content and plans**
to change plan availability, show or hide a customer menu item, or edit a
Persian or English bot message. The confirmation shows the proposed change.

## Manage from Telegram

- For the main bot, set the owner's numeric Telegram ID in **Administrators**.
  For an additional bot, set it in **Sales bots → Edit bot**, or leave it blank
  to use the installation's linked owners.
- The owner opens the bot's private chat and sends `/admin`. Access follows the
  configured Telegram identity. Change the owner assignment or linked ID to
  replace or remove access.
- Other permitted administrators of the main bot can open **Telegram
  administration → Create sign-in code**, then send `/admin CODE` to the bot's
  private chat within three minutes. Their access expires, and the web panel can
  revoke it.

Under **Bot and content → Bot settings** choose language, display currency,
plan button format, payment window or reminder thresholds. Administrative
operations use the active session and still request action confirmation
where applicable.

In a forum group, `/admin` offers a link to the bot's private chat. Continue
to use **Telegram report topics** in Bot Settings for operational reports.
The linked owner can run `/topic_id` in each forum topic, then enter the group
and topic IDs in Bot Settings. Use **Send a test to the saved destination**
and check the topic. Use topic ID 1 for General.
The optional Backups topic receives encrypted database archives from the
nightly or web-requested backup job. Keep the encryption key in a separate
location. Archives over the Telegram upload limit remain available on the
server and the topic receives a status message.

## Check Femify subscription delivery

On an existing Femify bot, reapply the named preset as described below to fill
untouched defaults. Check the selected bot's prefix, random tag mode, stats
mode and panel subscription switch. An administrator's saved overrides win.
The bot displays remaining data and days in Telegram. FemiSub independently
controls the client list using its own `usage` setting. Choose `separate` there
to preserve the client email and show usage as an extra entry.

Monitor a dedicated status endpoint returning a JSON object with a `status`
string. Only `up`, `healthy`, `ok` and `synced` count as healthy. A login
page, redirect or unknown JSON format triggers a warning. Never use a
customer subscription URL as a health probe.

Select Femify in the dashboard. In its 3x-ui panel settings, set the
subscription base to `https://uwu.femify.shop/sub`. In Bot settings, choose
Subscription for link delivery and enable **Use current subscription base and
panel client name**. For an existing storefront, enable this option explicitly.
Check service and plan delivery overrides if a customer sees a direct config.

With an operator-owned test service, compare the copied address and QR payload
against `https://uwu.femify.shop/sub/{subId}`. Compare the displayed name to
the saved 3x-ui email including capitalization. Check the notification job
status in Jobs. Keep subscription IDs, links and QR images out of reports.

## Add another sales bot

1. Upgrade the installation normally. The migration registers support for
   additional bots without moving the original bot's records.
2. Create a separate bot in BotFather. In the main web dashboard, open
   **Sales bots → Add bot**, enter the display name and token, and select
   **Mirana** or **Femify**. Enter a separate owner Telegram ID if needed.
   Later, use **Edit bot** to change its names, owner or token. A new token
   must belong to the same Telegram bot. The running bot reloads its token.
3. Select **Manage** beside the new bot, or use the bot selector in the header.
   Configure its connection panels, locations, prices, payment card, and
   Telegram topics. You can register the same card in multiple bots. Payment
   amounts are reserved across the installation and daily card caps apply in
   each bot separately.
   Choose the default under **Bot settings → Default connection link**.
   Override it while editing a plan or an individual service. In direct config
   mode, the Mirana server needs access to the panel's raw subscription URL.
4. With Femify, review the bilingual copy and twelve subscription drafts.
   Enter a price and set at least one ready sales location before publishing
   a plan. The assigned owner can send `/admin` to that bot in private.

   For a bot that is already registered, apply the updated Femify design by
   supplying its registered username. Customized text, menu edits and
   existing plan drafts are preserved.

   ```sh
   sudo docker exec -it mirana-web python -m app.cli.femify --bot femifybot --apply
   ```
5. Return to **Main bot → Sales bots** and enable it. Disable it from the same
   page to pause Telegram updates and jobs while retaining data. An in-progress
   job can finish before the worker stops. If Telegram reports an unrelated
   webhook, disconnect that webhook in its current service first.

For full recovery or migration, use the encrypted terminal export, which
includes the registry and every bot's data. Bot-level scheduled and forum backups
contain the selected schema. Use the main bot for terminal administration and
software updates. On a local installation start either the standalone polling
command or web-embedded polling, and start the worker for queued operations.

## Rotate credentials and respond to incidents

- For a Telegram token rotation, switch to polling with `miranabot domain clear`
  if needed, revoke the old token in BotFather, and set the replacement with
  `miranabot config set TELEGRAM_BOT_TOKEN`. Re-enable the domain once the
  replacement works.
- Reset administrator credentials using the recovery procedure above.
  Rotate a VPN panel credential on that panel, then store the replacement
  in Mirana's encrypted configuration.
- The application key protects stored panel credentials, receipts, and
  administrator factors. Keep it with encrypted off-host exports. A key
  compromise requires re-encrypting stored data before changing the key.
- During an outage, use `miranabot maintenance on` when purchases should pause.
  Check service status, logs, jobs, and panel health before deciding on a
  restore or rollback.

## Host controls to verify

- Only Caddy publishes application ports. The Python application runs
  unprivileged and uses a PostgreSQL role without cluster administration
  privileges.
- Protect `/opt/mirana`, exported archives, and the Docker socket.
  The installer creates a root-owned `.env` with mode `0600`.
- Check provider firewall rules. Docker's published ports are controlled by
  its port bindings and packet filtering.
  [Docker firewall documentation](https://docs.docker.com/engine/network/packet-filtering-firewalls/)
- Verify backups, Caddy TLS renewal, log rotation, and restart behavior
  on the designated test host.
