# Mirana Bot

Mirana Bot is a self-hosted Telegram storefront for VPN subscriptions. It pairs a
Telegram bot for customers with a Persian-first web dashboard for managing
plans, payments, and connections to 3x-ui panels.

## Features

- Sell, renew, and link existing 3x-ui subscriptions. Customers can check usage
  and expiry and retrieve their connection link or QR code in Telegram.
- Accept card-to-card transfers with receipt review, and manage customer wallets.
- Manage plans, orders, customers, support tickets, and bot menus from the web
  dashboard.
- Monitor panel health and manage encrypted backups with `botctl`.

## Quick start

Use Ubuntu 22.04 or 24.04 LTS with at least 1 GiB of RAM plus swap and 3 GiB
of available disk space. Have a Telegram bot token, `sudo` access, and a
[read-only GitHub deploy key](docs/RUNBOOK.md#install-from-a-private-git-repository)
ready for the Linux user running the command.

Paste this single command into an interactive Bash session on the server.

```bash
bash -ec 'if ! command -v git >/dev/null || ! command -v ssh >/dev/null; then sudo apt-get update && sudo apt-get install -y git openssh-client; fi; work=$(mktemp -d); cleanup() { rm -rf -- "$work"; }; trap cleanup EXIT; git clone --depth 1 --branch "$1" -- git@github.com:MetiiteM/MIRANA-BOT.git "$work/source"; sudo bash "$work/source/deploy/install.sh" --from-source; if sudo test -f /opt/mirana/enrollment.json; then sudo botctl admin enroll; fi; sudo botctl status' -- v0.5.0
```

The installer checks the host, sets up Docker Compose as needed, and installs
Mirana under `/opt/mirana`. On first install, it asks for the bot token and
whether to use a public HTTPS domain or an SSH tunnel. The command then opens
owner enrollment using the printed one-time code and shows service status.
Once signed in, add a 3x-ui panel, configure a location, and publish a plan.

## Updates

Run the same command with a newer release tag in place of `v0.5.0`. The installer
backs up the database, applies migrations, and checks the new deployment. If a
health check fails during the upgrade, it restores the previous release and
database.

## Documentation

- [Operations guide](docs/RUNBOOK.md) for Git access, HTTPS, SSH tunnels, backups,
  and rollback.
- [Development guide](docs/DEVELOPMENT.md) for local setup, testing, and the admin API.
