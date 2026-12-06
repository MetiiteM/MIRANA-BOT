from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

from app.core.storefront import StorefrontScope

_SHARED_TARGETS = {"admins", "admin_sessions"}
_SHARED_TABLES = _SHARED_TARGETS | {
    "admin_challenges",
    "admin_passkeys",
    "admin_rate_limits",
    "admin_recovery_codes",
    "permissions",
    "role_permissions",
    "roles",
    "storefronts",
}


def set_search_path(connection: Connection, schema: str) -> None:
    name = connection.dialect.identifier_preparer.quote_identifier(schema)
    connection.execute(
        text("SELECT pg_catalog.set_config('search_path', :path, true)"), {"path": name}
    )


def bind_shared_identity(connection: Connection, scope: StorefrontScope) -> None:
    operations = Operations(MigrationContext.configure(connection))
    foreign_keys = inspect(connection).get_multi_foreign_keys(
        schema=scope.schema, postgresql_ignore_search_path=True
    )
    for (_, name), constraints in foreign_keys.items():
        if name in _SHARED_TABLES:
            continue
        for key in constraints:
            target = key["referred_table"]
            constraint = key["name"]
            if (
                target not in _SHARED_TARGETS
                or key["referred_schema"] not in {None, scope.schema}
                or constraint is None
            ):
                continue
            operations.drop_constraint(constraint, name, type_="foreignkey", schema=scope.schema)
            operations.create_foreign_key(
                constraint,
                name,
                target,
                key["constrained_columns"],
                key["referred_columns"],
                source_schema=scope.schema,
                referent_schema=scope.installation_schema,
                **key.get("options", {}),
            )
