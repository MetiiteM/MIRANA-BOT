# Decisions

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
