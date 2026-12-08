import secrets
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import CreateSchema

from app.core.admin_credentials import hash_password
from app.core.config import TOKEN_PATTERN, Settings
from app.core.db import lock_key
from app.core.errors import ConfigurationError, InvalidOperation, NotFound
from app.core.security import SecretBox
from app.core.storefront import IDENTITY_SCHEMA, MAX_STOREFRONTS, StorefrontScope
from app.core.storefront_migrations import bind_shared_identity, set_search_path
from app.models import Admin, Role, Storefront
from app.services import audit
from app.services.seed import seed

Preset = Literal["standard", "femify"]


def token_id(token: SecretStr | None) -> int | None:
    if token is None or not TOKEN_PATTERN.fullmatch(token.get_secret_value()):
        return None
    return int(token.get_secret_value().partition(":")[0])


async def list_bots(db: AsyncSession, *, enabled_only: bool = False) -> list[Storefront]:
    statement = select(Storefront).order_by(Storefront.created_at, Storefront.bot_id)
    if enabled_only:
        statement = statement.where(Storefront.enabled.is_(True))
    return list(await db.scalars(statement))


async def other_schemas(db: AsyncSession) -> list[str]:
    scope: StorefrontScope | None = db.info.get("storefront")
    ids = list(await db.scalars(select(Storefront.bot_id)))
    if not ids:
        return []
    installation = (
        scope.installation_schema if scope else await db.scalar(select(func.current_schema()))
    )
    if not installation:
        raise ConfigurationError("The installation schema is unavailable.")
    schemas = [installation] if scope else []
    schemas.extend(
        StorefrontScope(bot_id, installation).schema
        for bot_id in ids
        if scope is None or scope.bot_id != bot_id
    )
    return schemas


async def configuration(db: AsyncSession, root: Settings, row: Storefront) -> Settings:
    installation_schema = await db.scalar(select(func.current_schema()))
    if not installation_schema:
        raise ConfigurationError("The installation schema is unavailable.")
    cipher = SecretBox(root)
    token = cipher.decrypt(row.token_enc)
    if token_id(token) != row.bot_id or row.bot_id == token_id(root.telegram_bot_token):
        raise ConfigurationError("The additional bot has an invalid installation identity.")
    return root.for_storefront(
        StorefrontScope(row.bot_id, installation_schema),
        token,
        cipher.decrypt(row.webhook_secret_enc),
    )


def _migrate(connection: Connection, scope: StorefrontScope) -> None:
    config = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
    config.attributes["connection"] = connection
    connection.execute(CreateSchema(scope.schema))
    set_search_path(connection, scope.schema)
    command.upgrade(config, "head")
    bind_shared_identity(connection, scope)


async def create(
    db: AsyncSession,
    settings: Settings,
    *,
    actor: audit.Actor,
    token: SecretStr,
    username: str,
    label: str,
    preset: Preset,
    owner_telegram_id: int | None = None,
    telegram_name: str | None = None,
) -> Storefront:
    bot_id = token_id(token)
    label = label.strip()
    if (
        db.info.get("storefront") is not None
        or not bot_id
        or bot_id == token_id(settings.telegram_bot_token)
        or not label
        or len(label) > 80
        or not label.isprintable()
    ):
        raise InvalidOperation("Choose a new Telegram bot and a storefront name.")

    await lock_key(db, "storefronts", "registry")
    if await db.get(Storefront, bot_id) is not None:
        raise InvalidOperation("This Telegram bot is already registered.")
    count = await db.scalar(select(func.count()).select_from(Storefront))
    if count is None or count >= MAX_STOREFRONTS:
        raise InvalidOperation("The installation has reached its storefront limit.")

    await _register_owner(db, owner_telegram_id)
    cipher = SecretBox(settings)
    row = Storefront(
        bot_id=bot_id,
        label=label,
        username=username,
        telegram_name=telegram_name,
        owner_telegram_id=owner_telegram_id,
        token_enc=cipher.encrypt(token),
        webhook_secret_enc=cipher.encrypt(SecretStr(secrets.token_urlsafe(32))),
        enabled=False,
    )
    db.add(row)
    await db.flush()
    scoped = await configuration(db, settings, row)
    scope = scoped.storefront
    assert scope is not None
    connection = await db.connection()
    previous = await db.scalar(select(func.current_setting("search_path")))
    await connection.run_sync(_migrate, scope)
    await connection.execution_options(
        schema_translate_map={IDENTITY_SCHEMA: scope.installation_schema}
    )
    async with (
        AsyncSession(
            bind=connection, info={"storefront": scope}, join_transaction_mode="create_savepoint"
        ) as scoped_db,
        scoped_db.begin(),
    ):
        await seed(scoped_db)
        if preset == "femify":
            from app.services import femify

            await femify.prepare(scoped_db)
    await db.execute(select(func.set_config("search_path", previous, True)))
    await audit.log(
        db,
        actor=actor,
        action="storefront.create",
        entity="storefront",
        entity_id=bot_id,
        after={
            "label": label,
            "username": username,
            "preset": preset,
            "owner_assigned": owner_telegram_id is not None,
        },
    )
    return row


async def _register_owner(db: AsyncSession, telegram_id: int | None) -> None:
    if telegram_id is None:
        return
    await lock_key(db, "storefronts", f"owner:{telegram_id}")
    admin = await db.scalar(select(Admin).where(Admin.telegram_id == telegram_id))
    if admin is not None:
        if admin.status != "active":
            raise InvalidOperation("Choose an active Telegram owner.")
        return
    role_id = await db.scalar(select(Role.id).where(Role.key == "operator"))
    if role_id is None:
        raise ConfigurationError("The operator role is unavailable.")
    db.add(
        Admin(
            username=f"tg-owner-{secrets.token_hex(12)}",
            telegram_id=telegram_id,
            role_id=role_id,
            telegram_only=True,
            password_hash=await hash_password(SecretStr(secrets.token_urlsafe(32))),
        )
    )


async def update_identity(
    db: AsyncSession,
    settings: Settings,
    row: Storefront,
    *,
    actor: audit.Actor,
    label: str,
    telegram_name: str | None,
    owner_telegram_id: int | None,
    token: SecretStr | None,
    username: str,
) -> None:
    label = label.strip()
    if not label or len(label) > 80 or not label.isprintable():
        raise InvalidOperation("Enter a storefront label.")
    await _register_owner(db, owner_telegram_id)
    row.label, row.telegram_name = label, telegram_name
    row.owner_telegram_id, row.username = owner_telegram_id, username
    if token is not None:
        if token_id(token) != row.bot_id:
            raise InvalidOperation("Replacement tokens must belong to the same Telegram bot.")
        cipher = SecretBox(settings)
        row.token_enc = cipher.encrypt(token)
        row.webhook_secret_enc = cipher.encrypt(SecretStr(secrets.token_urlsafe(32)))
        row.credential_version += 1
    await audit.log(
        db,
        actor=actor,
        action="storefront.identity",
        entity="storefront",
        entity_id=row.bot_id,
        after={
            "label": label,
            "telegram_name": telegram_name,
            "owner_assigned": owner_telegram_id is not None,
            "credentials_changed": token is not None,
        },
    )


async def configure(
    db: AsyncSession, bot_id: int, *, actor: audit.Actor, enabled: bool
) -> Storefront:
    row = await db.get(Storefront, bot_id, with_for_update=True)
    if row is None:
        raise NotFound("The storefront does not exist.")
    if row.enabled != enabled:
        row.enabled = enabled
        await audit.log(
            db,
            actor=actor,
            action="storefront.status",
            entity="storefront",
            entity_id=bot_id,
            after={"enabled": enabled},
        )
    return row
