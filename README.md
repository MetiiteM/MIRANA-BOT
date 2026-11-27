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
of available disk space. Have a Telegram bot token ready and give the server's
Linux user read access to this private repository. The installer sets up Docker
Compose as needed and installs Mirana under `/opt/mirana`.

Run the following block in Bash on the server. It installs Git if needed and
checks out a release tag before starting the installer.

```bash
(
  set -e
  repo='git@github.com:MetiiteM/MIRANA-BOT.git'
  ref='v0.5.0'
  command -v git >/dev/null || { sudo apt-get update && sudo apt-get install -y git; }
  work=$(mktemp -d)
  trap 'rm -rf -- "$work"' EXIT
  git clone --depth 1 --single-branch --branch "$ref" -- "$repo" "$work/source"
  sudo bash "$work/source/deploy/install.sh" --from-source
)
```

The installer prompts for the bot token and lets you choose a public HTTPS
domain or an SSH tunnel for panel access. Use the enrollment code it prints
to create the owner account. Once signed in, add your 3x-ui panel and publish
your first plan.

```bash
sudo botctl admin enroll
sudo botctl status
```

## Updates

Run the same install command with a newer release tag. The installer backs up
the database, applies migrations, and checks the new deployment. If a health
check fails during the upgrade, it restores the previous release and database.

## Documentation

- [Operations guide](docs/RUNBOOK.md) for Git access, HTTPS, SSH tunnels, backups,
  and rollback.
- [Development guide](docs/DEVELOPMENT.md) for local setup, testing, and the admin API.
