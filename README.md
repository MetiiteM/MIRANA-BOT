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
- Manage separate sales bots, including a Femify preset, from one dashboard.
- Monitor panel health and manage encrypted backups with `miranabot`.

## Quick start

Supported hosts run Ubuntu 22.04 LTS, 24.04 LTS, 26.04 LTS, or 26.10.
Have a Telegram bot token and set up
[read-only GitHub access](docs/RUNBOOK.md#install-from-a-private-git-repository)
for the Linux user running the command.

Paste this single command into an interactive Bash session on the server.

```bash
git clone -b v0.5.12 git@github.com:MetiiteM/MIRANA-BOT && bash MIRANA-BOT/deploy/install.sh --setup
```

The installer checks the host, sets up Docker Compose as needed, and installs
Mirana under `/opt/mirana`. On first install, it asks for the bot token and
whether to use a public HTTPS domain or an SSH tunnel. The command then opens
owner enrollment using the printed one-time code and shows service status.
Once signed in, add a 3x-ui panel, configure a location, and publish a plan.
Release tags include a compiled web panel. Firewall rules are managed by the
host operator.

Run `miranabot` for the terminal menu and `miranabot status` for service status.
Use `miranabot web-setup` to choose an HTTPS port for the dashboard.

Mirana runs four containers: `mirana-web`, `mirana-worker`, `mirana-db`, and
`mirana-proxy`. The web service handles Telegram updates in both domain and
SSH tunnel mode.

## Updates

Open **Updates** in `miranabot` to install a tagged release from the private
repository. The [operations guide](docs/RUNBOOK.md#update-and-roll-back) covers
the first update from an older installation and enabling updates in Telegram.

## Documentation

- [Operations guide](docs/RUNBOOK.md) for Git access, HTTPS, SSH tunnels, backups,
  and rollback.
- [Development guide](docs/DEVELOPMENT.md) for local setup, testing, and the admin API.
