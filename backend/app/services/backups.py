import asyncio
import base64
import hmac
import os
import re
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_bytes
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import lock_key
from app.core.errors import ConfigurationError, InvalidOperation
from app.models import Job
from app.services import audit, defaults, topic_reports
from app.services.settings import SettingsStore

BACKUP = "operations.backup"
_MAGIC = b"MIRANA-DB\x01"
_NONCE_SIZE = 12
_TAG_SIZE = 16
_CHUNK_SIZE = 1024 * 1024
_FILENAME = re.compile(r"mirana-[0-9]{8}T[0-9]{6}Z-[0-9]+\.mbak")


def directory(settings: Settings) -> Path | None:
    root = settings.backup_dir
    if root is None and settings.app_environment == "development":
        root = Path(".local/backups")
    return root / settings.storefront.schema if root and settings.storefront else root


def secondary_directory(settings: Settings) -> Path | None:
    root = settings.backup_secondary_dir
    return root / settings.storefront.schema if root and settings.storefront else root


def postgres_executable(settings: Settings, command: str) -> str:
    search = str(settings.postgres_bin_dir) if settings.postgres_bin_dir is not None else None
    found = shutil.which(command, path=search)
    if found is None:
        raise ConfigurationError("Install PostgreSQL client tools or set POSTGRES_BIN_DIR.")
    return found


def postgres_environment(dsn: SecretStr) -> dict[str, str]:
    url = make_url(dsn.get_secret_value())
    if (
        url.drivername not in {"postgresql", "postgresql+asyncpg"}
        or not url.host
        or not url.database
    ):
        raise ConfigurationError("Use a PostgreSQL URL with a host and database name.")
    env = {name: value for name, value in os.environ.items() if not name.startswith("PG")}
    env.update(
        PGHOST=url.host,
        PGPORT=str(url.port or 5432),
        PGDATABASE=url.database,
        PGCONNECT_TIMEOUT="10",
    )
    if url.username:
        env["PGUSER"] = url.username
    if url.password:
        env["PGPASSWORD"] = url.password
    ssl = url.query.get("sslmode") or url.query.get("ssl")
    if ssl in {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}:
        env["PGSSLMODE"] = str(ssl)
    return env


def _key(settings: Settings) -> bytes:
    if settings.app_encryption_key is None:
        raise ConfigurationError(
            "Configure APP_ENCRYPTION_KEY before creating or restoring a backup."
        )
    return hmac.digest(
        base64.urlsafe_b64decode(settings.app_encryption_key.get_secret_value()),
        b"mirana:database-backup:v1",
        "sha256",
    )


def archives(path: Path) -> list[Path]:
    if not path.is_dir():
        return []
    return sorted(
        (
            item
            for item in path.iterdir()
            if _FILENAME.fullmatch(item.name) and item.is_file() and not item.is_symlink()
        ),
        reverse=True,
    )


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()


async def dump(settings: Settings, target: Path, *, schema: str | None = None) -> None:
    if settings.database_url is None:
        raise ConfigurationError("Configure DATABASE_URL before creating a backup.")
    key = _key(settings)
    args = [
        postgres_executable(settings, "pg_dump"),
        "--format=custom",
        "--no-password",
        "--exclude-table-data=*.telegram_admin_access",
        "--exclude-table-data=*.storefronts",
        "--lock-wait-timeout=10s",
    ]
    if schema is not None:
        args.extend(("--schema", schema))
    else:
        args.append("--exclude-schema=mirana_bot_*")
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=postgres_environment(settings.database_url),
    )
    assert proc.stdout is not None
    try:
        with tempfile.NamedTemporaryFile(
            dir=target.parent, prefix=".backup-", delete=False
        ) as output:
            partial = Path(output.name)
            try:
                nonce = token_bytes(_NONCE_SIZE)
                header = _MAGIC + nonce
                cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
                cipher.authenticate_additional_data(header)
                await asyncio.to_thread(output.write, header)
                while chunk := await proc.stdout.read(_CHUNK_SIZE):
                    await asyncio.to_thread(output.write, cipher.update(chunk))
                if await proc.wait() != 0:
                    raise InvalidOperation("PostgreSQL backup failed.")
                await asyncio.to_thread(output.write, cipher.finalize() + cipher.tag)
                await asyncio.to_thread(output.flush)
                await asyncio.to_thread(os.fsync, output.fileno())
                output.close()
                await asyncio.to_thread(partial.replace, target)
            finally:
                output.close()
                partial.unlink(missing_ok=True)
    finally:
        await _terminate(proc)


def _decrypt(settings: Settings, archive: Path, output: BinaryIO) -> None:
    with archive.open("rb") as source:
        header = source.read(len(_MAGIC) + _NONCE_SIZE)
        if len(header) != len(_MAGIC) + _NONCE_SIZE or not header.startswith(_MAGIC):
            raise InvalidOperation("This is not a Mirana backup.")
        size = os.fstat(source.fileno()).st_size - len(header) - _TAG_SIZE
        if size <= 0:
            raise InvalidOperation("The backup is incomplete.")
        source.seek(-_TAG_SIZE, os.SEEK_END)
        tag = source.read(_TAG_SIZE)
        source.seek(len(header))
        cipher = Cipher(
            algorithms.AES(_key(settings)), modes.GCM(header[len(_MAGIC) :], tag)
        ).decryptor()
        cipher.authenticate_additional_data(header)
        try:
            while size:
                chunk = source.read(min(size, _CHUNK_SIZE))
                if not chunk:
                    raise InvalidOperation("The backup is incomplete.")
                output.write(cipher.update(chunk))
                size -= len(chunk)
            output.write(cipher.finalize())
        except InvalidTag:
            raise InvalidOperation("The backup key is incorrect or the file has changed.") from None


async def restore(settings: Settings, archive: Path, target: SecretStr) -> None:
    env = postgres_environment(target)
    if settings.database_url is not None:
        source = postgres_environment(settings.database_url)

        def location(value: dict[str, str]) -> tuple[str, str, str]:
            host = value["PGHOST"].lower().rstrip(".")
            if host in {"localhost", "127.0.0.1", "::1"}:
                host = "loopback"
            return host, value["PGPORT"], value["PGDATABASE"]

        if location(source) == location(env):
            raise InvalidOperation("Restore into a separate database.")
    with tempfile.TemporaryDirectory(prefix="mirana-restore-") as temporary:
        verified = Path(temporary) / "verified.dump"

        def verify() -> None:
            with verified.open("wb") as target_file:
                _decrypt(settings, archive, target_file)

        await asyncio.to_thread(verify)
        check = await asyncio.create_subprocess_exec(
            postgres_executable(settings, "psql"),
            "--no-psqlrc",
            "--no-password",
            "--tuples-only",
            "--no-align",
            "--command",
            "SELECT NOT EXISTS (SELECT FROM pg_catalog.pg_class c "
            "JOIN pg_catalog.pg_namespace n ON c.relnamespace=n.oid "
            "WHERE left(n.nspname,3) <> 'pg_' AND n.nspname <> 'information_schema')",
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            result, _ = await check.communicate()
            if check.returncode or result.strip() != b"t":
                raise InvalidOperation("Restore requires a reachable empty database.")
        finally:
            await _terminate(check)
        proc = await asyncio.create_subprocess_exec(
            postgres_executable(settings, "pg_restore"),
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-acl",
            "--no-password",
            "--dbname",
            env["PGDATABASE"],
            str(verified),
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            if await proc.wait() != 0:
                raise InvalidOperation(
                    "Restore failed. Use an empty database with sufficient permissions."
                )
        finally:
            await _terminate(proc)


def _prune(path: Path, now: datetime, days: int) -> None:
    cutoff = now.timestamp() - timedelta(days=days).total_seconds()
    items = archives(path)
    for item in items[1:]:
        if item.stat().st_mtime < cutoff:
            item.unlink(missing_ok=True)


def _replicate(source: Path, target: Path) -> None:
    if target == source.resolve():
        return
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".backup-", delete=False) as stream:
        partial = Path(stream.name)
        try:
            with source.open("rb") as original:
                shutil.copyfileobj(original, stream, _CHUNK_SIZE)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            partial.replace(target)
        finally:
            stream.close()
            partial.unlink(missing_ok=True)


def archive_for_job(settings: Settings, job: Job) -> Path:
    target = directory(settings)
    if target is None:
        raise ConfigurationError("Configure BACKUP_DIR before creating backups.")
    stamp = job.created_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return target / f"mirana-{stamp}-{job.id}.mbak"


def encrypted_archive_size(path: Path) -> int:
    if path.is_symlink():
        raise InvalidOperation("The backup path must identify a generated archive.")
    with path.open("rb") as archive:
        if archive.read(len(_MAGIC)) != _MAGIC:
            raise InvalidOperation("The backup is not a Mirana encrypted archive.")
        return os.fstat(archive.fileno()).st_size


async def run(db: AsyncSession, job: Job, settings: Settings) -> None:
    await lock_key(db, "operations", "backup")
    path = archive_for_job(settings, job)
    target = path.parent
    await asyncio.to_thread(target.mkdir, parents=True, exist_ok=True)
    if not await asyncio.to_thread(path.is_file):
        await dump(
            settings, path, schema=settings.storefront.schema if settings.storefront else None
        )
    secondary = secondary_directory(settings)
    if secondary is not None:
        await asyncio.to_thread(secondary.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(_replicate, path, (secondary / path.name).resolve())
    retention = await SettingsStore().get(db, defaults.BACKUP_RETENTION_DAYS)
    for folder in (target, secondary):
        if folder is not None:
            await asyncio.to_thread(_prune, folder, datetime.now(UTC), retention)
    await audit.log(
        db,
        actor=audit.SYSTEM,
        action="backup.completed",
        entity="backup",
        entity_id=job.id,
        after={"archive": path.name, "secondary_copy": secondary is not None},
    )
    if settings.telegram_bot_token is not None:
        await topic_reports.enqueue(
            db,
            "backups",
            "topic_backup_ready",
            str(job.id),
            job_type=topic_reports.DELIVER_BACKUP,
            backup=job.id,
        )
