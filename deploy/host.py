#!/usr/bin/python3
"""Linux host entry point for miranabot. Uses only the system Python."""

import argparse
import base64
import errno
import getpass
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any, BinaryIO

ROOT = Path("/opt/mirana")
ENTRY = Path("/usr/local/bin/botctl")
COMMAND_ENTRY = Path("/usr/local/bin/miranabot")
RECOVERY_UNIT = Path("/etc/systemd/system/mirana-recovery.service")
UPDATE_UNITS = RECOVERY_UNIT.parent
GIT_ORIGIN = re.compile(r"git@github\.com:[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}")
UPDATE_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})")
UPDATE_HASH = re.compile(r"[0-9a-f]{40}")
GIT_COMMAND = [
    "git",
    "-c",
    "core.sshCommand=ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectTimeout=8",
]
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{25,}")
DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
SERVICES = ("caddy", "web", "worker", "bot", "postgres")
EMBEDDED_POLLING_RELEASE = (0, 5, 4)
OPTIMIZED_RELEASE = (0, 5, 7)
DOMAIN_OPTIONS = ("MIRANA_DOMAIN_PORT", "MIRANA_DOMAIN_TLS")
CONFIG_KEYS = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_PROXY_URL", "TELEGRAM_API_BASE_URL", "LOG_LEVEL")
LOCAL_KEYS = (
    "POSTGRES_PASSWORD",
    "POSTGRES_ADMIN_PASSWORD",
    "LOCAL_ARCHIVE_KEY",
    "MIRANA_INSTANCE",
    "MIRANA_DOMAIN",
)
REQUIRED_KEYS = {
    *LOCAL_KEYS,
    "APP_ENCRYPTION_KEY",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_WEBHOOK_SECRET",
}
OPTIONAL_KEYS = {*CONFIG_KEYS, "ADMIN_IP_ALLOWLIST", *DOMAIN_OPTIONS} - REQUIRED_KEYS
PG_MAINTENANCE = "mirana_maintenance"
PG_VOLUME = "mirana_postgres"
LOCAL_ORIGIN = "https://localhost:8443"


class OperationError(Exception):
    pass


def checked(
    args: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    stdin: BinaryIO | None = None,
    stdout: BinaryIO | None = None,
    capture: bool = False,
) -> bytes:
    result = subprocess.run(
        args,
        env=env,
        stdin=stdin,
        stdout=subprocess.PIPE if capture else stdout,
        stderr=None,
        check=False,
    )
    if result.returncode:
        raise OperationError(f"{Path(args[0]).name} failed (exit {result.returncode}).")
    return result.stdout or b""


def sync_directory(path: Path) -> None:
    if os.name == "posix":
        directory = os.open(path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def write(path: Path, data: bytes, mode: int = 0o600) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as output:
        staged = Path(output.name)
        try:
            staged.chmod(mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            staged.replace(path)
            sync_directory(path.parent)
        finally:
            output.close()
            staged.unlink(missing_ok=True)


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, object]) -> None:
    write(path, json.dumps(data).encode("utf-8"))


def parse_env(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if (
            not separator
            or key in result
            or key not in REQUIRED_KEYS | OPTIONAL_KEYS
            or value[:1] != "'"
            or value[-1:] != "'"
            or "'" in value[1:-1]
            or "\x00" in value
        ):
            raise OperationError("The Mirana environment file is invalid.")
        result[key] = value[1:-1]
    if not REQUIRED_KEYS.issubset(result):
        raise OperationError("The Mirana environment file is incomplete.")
    for key in ("POSTGRES_PASSWORD", "POSTGRES_ADMIN_PASSWORD"):
        if not re.fullmatch(r"[0-9a-f]{64}", result[key]):
            raise OperationError("The database credential format is invalid.")
    return result


def format_env(data: dict[str, str]) -> bytes:
    if any(any(character in value for character in "\r\n'\x00") for value in data.values()):
        raise OperationError("Settings must be single-line values without single quotes.")
    return "".join(f"{key}='{value}'\n" for key, value in sorted(data.items())).encode()


def new_env(token: str, domain: str) -> dict[str, str]:
    return {
        "APP_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "LOCAL_ARCHIVE_KEY": secrets.token_urlsafe(48),
        "MIRANA_DOMAIN": domain,
        "MIRANA_INSTANCE": secrets.token_hex(16),
        "POSTGRES_PASSWORD": secrets.token_hex(32),
        "POSTGRES_ADMIN_PASSWORD": secrets.token_hex(32),
        "TELEGRAM_BOT_TOKEN": token,
        "TELEGRAM_WEBHOOK_SECRET": secrets.token_urlsafe(32),
    }


def domain_name(value: str) -> str:
    try:
        value = value.strip().rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise OperationError("Enter a valid public domain name.") from None
    parts = value.split(".")
    if (
        len(value) > 253
        or len(parts) < 2
        or parts[-1].isdigit()
        or any(not DOMAIN_LABEL.fullmatch(part) for part in parts)
    ):
        raise OperationError("Enter a valid public domain name.")
    return value


def check_dns(domain: str) -> None:
    try:
        records = socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise OperationError("The domain does not resolve yet.") from None
    if not records or any(not ipaddress.ip_address(row[4][0]).is_global for row in records):
        raise OperationError("The domain must resolve to public addresses.")


def domain_port(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,5}", value):
        port = int(value)
        if port == 443 or 1024 <= port <= 65535:
            return port
    raise OperationError("Choose port 443 or a custom HTTPS port from 1024 to 65535.")


def domain_settings(name: str, port: str | None, local_ca: bool) -> dict[str, str]:
    if not name:
        if port is not None or local_ca:
            raise OperationError("Set a domain when choosing a public HTTPS port or certificate.")
        return {"MIRANA_DOMAIN": ""}
    https = domain_port(port if port is not None else "443")
    if https == 443 and local_ca:
        raise OperationError("Choose a custom HTTPS port to use the local certificate authority.")
    return {
        "MIRANA_DOMAIN": domain_name(name),
        "MIRANA_DOMAIN_PORT": str(https),
        "MIRANA_DOMAIN_TLS": "local" if local_ca else "public",
    }


def check_public_ports(ports: set[int]) -> None:
    families = [(socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")]
    for port in sorted(ports):
        for family, address in families:
            try:
                with socket.socket(family) as listener:
                    if family == socket.AF_INET6:
                        listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    listener.bind((address, port))
            except OSError as error:
                if family == socket.AF_INET6 and error.errno in (
                    errno.EAFNOSUPPORT,
                    errno.EPROTONOSUPPORT,
                    errno.EADDRNOTAVAIL,
                ):
                    continue
                raise OperationError(
                    f"Cannot bind TCP port {port}. Choose a free port or keep the SSH tunnel."
                ) from None


def version_of(value: str) -> tuple[int, ...]:
    if not VERSION.fullmatch(value):
        raise OperationError("The bundle version is invalid.")
    return tuple(int(part) for part in value.split("."))


def option_token(value: str | None, non_interactive: bool) -> str:
    value = value or os.environ.get("MIRANA_BOT_TOKEN")
    if not value and not non_interactive and sys.stdin.isatty():
        value = getpass.getpass("Telegram bot token: ").strip()
    if not value or not TOKEN.fullmatch(value):
        raise OperationError("Supply a valid Telegram bot token for the first install.")
    return value


def confirm(message: str, *, yes: bool = False) -> bool:
    return yes or input(f"{message}\n1) Yes  2) No [2]: ").strip() == "1"


def image_exists(image: str) -> bool:
    result = checked(
        [
            "docker",
            "--context",
            "default",
            "image",
            "ls",
            "--filter",
            f"reference={image}",
            "--format",
            "{{.Repository}}:{{.Tag}}",
        ],
        capture=True,
    )
    return image.encode("ascii") in result.splitlines()


@dataclass(frozen=True)
class Stack:
    root: Path
    release: str
    values: dict[str, str]

    @property
    def path(self) -> Path:
        version_of(self.release)
        return self.root / "releases" / self.release

    @property
    def domain(self) -> str:
        value = self.values["MIRANA_DOMAIN"]
        return domain_name(value) if value else ""

    @property
    def origin(self) -> str:
        if not self.domain:
            return LOCAL_ORIGIN
        suffix = f":{self.https_port}" if self.https_port != 443 else ""
        return f"https://{self.domain}{suffix}"

    @property
    def https_port(self) -> int:
        return domain_port(self.values.get("MIRANA_DOMAIN_PORT", "443")) if self.domain else 8443

    @property
    def local_ca(self) -> bool:
        mode = self.values.get("MIRANA_DOMAIN_TLS", "public")
        if mode not in {"local", "public"}:
            raise OperationError("The web panel certificate mode is invalid.")
        return not self.domain or mode == "local"

    @property
    def public_ports(self) -> set[int]:
        if not self.domain:
            return set()
        return {self.https_port} if self.local_ca else {80, self.https_port}

    @property
    def webhook(self) -> str:
        if self.domain and self.https_port == 443 and not self.local_ca:
            return f"{self.origin}/tg/webhook"
        return ""

    @property
    def optimized(self) -> bool:
        return version_of(self.release) >= OPTIMIZED_RELEASE

    @property
    def proxy_recipe(self) -> str:
        dockerfile = (self.path / "deploy/Dockerfile").read_text(encoding="utf-8")
        return dockerfile.rsplit("\nFROM ", 1)[-1]

    @property
    def has_polling_service(self) -> bool:
        return version_of(self.release) < EMBEDDED_POLLING_RELEASE

    def service_name(self, service: str) -> str:
        return "web" if service == "bot" and not self.has_polling_service else service

    def arguments(self, *args: str, polling: bool = False) -> list[str]:
        return [
            "docker",
            "--context",
            "default",
            "compose",
            "--project-name",
            "mirana",
            "--env-file",
            str(self.root / ".env"),
            "-f",
            str(self.path / "deploy/docker-compose.yml"),
            *(
                ["--profile", "polling"]
                if self.has_polling_service and (polling or not self.webhook)
                else []
            ),
            *args,
        ]

    def environment(self) -> dict[str, str]:
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("COMPOSE_", "DOCKER_"))
        }
        environment.update(self.values)
        environment.update(
            MIRANA_RELEASE=self.release,
            MIRANA_WEB_SOURCE=(
                "web-prebuilt" if (self.path / "web/dist/index.html").is_file() else "web-build"
            ),
            MIRANA_ROOT=str(self.root),
            MIRANA_HTTP_MAPPING=(
                "80:80"
                if 80 in self.public_ports
                else "127.0.0.1::80"
                if self.domain
                else "127.0.0.1:8000:80"
            ),
            MIRANA_HTTPS_MAPPING=(
                f"{self.https_port}:{self.https_port}" if self.domain else "127.0.0.1:8443:443"
            ),
            TELEGRAM_MODE="webhook" if self.webhook else "polling",
            ADMIN_ORIGIN=self.origin,
            TELEGRAM_PROXY_URL=self.values.get("TELEGRAM_PROXY_URL", ""),
            TELEGRAM_API_BASE_URL=self.values.get(
                "TELEGRAM_API_BASE_URL", "https://api.telegram.org"
            ),
            ADMIN_IP_ALLOWLIST=self.values.get("ADMIN_IP_ALLOWLIST", "[]"),
            LOG_LEVEL=self.values.get("LOG_LEVEL", "INFO"),
        )
        return environment

    def run(
        self,
        *args: str,
        polling: bool = False,
        capture: bool = False,
        stdin: BinaryIO | None = None,
        stdout: BinaryIO | None = None,
    ) -> bytes:
        return checked(
            self.arguments(*args, polling=polling),
            env=self.environment(),
            stdin=stdin,
            stdout=stdout,
            capture=capture,
        )

    def app(self, *args: str, tty: bool = False, capture: bool = False) -> bytes:
        return self.run(
            "run",
            "--rm",
            "--no-deps",
            *([] if tty else ["-T"]),
            "web",
            *args,
            capture=capture,
        )

    def internal(self, *args: str, capture: bool = False, running: bool = False) -> bytes:
        if running and self.optimized:
            return self.run(
                "exec", "-T", "web", "python", "-m", "app.cli.deployment", *args, capture=capture
            )
        return self.app("python", "-m", "app.cli.deployment", *args, capture=capture)

    def audit(self, action: str) -> None:
        self.internal(
            "audit",
            action,
            running=action in {"install", "update", "start", "domain", "configuration", "rollback"},
        )

    def ca(self) -> bytes:
        return self.run(
            "exec", "-T", "caddy", "cat", "/data/caddy/pki/authorities/local/root.crt", capture=True
        )

    def render(self) -> None:
        template = (self.path / "deploy/Caddyfile.tmpl").read_text(encoding="utf-8")
        instance = self.values["MIRANA_INSTANCE"]
        if not re.fullmatch(r"[0-9a-f]{32}", instance):
            raise OperationError("The installation ID is invalid.")
        tls = "tls internal" if self.local_ca else ""
        if self.domain and not self.local_ca and self.https_port != 443:
            tls = "tls {\n\t\tissuer acme {\n\t\t\tdisable_tlsalpn_challenge\n\t\t}\n\t}"
        text = (
            template.replace("@SITE@", self.origin if self.domain else "localhost")
            .replace("\t@TLS@\n", f"\t{tls}\n" if tls else "")
            .replace("@INSTANCE@", instance)
        )
        write(self.root / "state/Caddyfile", text.encode("utf-8"), 0o644)

    def health(self) -> None:
        deadline = time.monotonic() + 150
        context = None
        while time.monotonic() < deadline:
            try:
                if context is None:
                    candidate = ssl.create_default_context()
                    if self.local_ca:
                        candidate.load_verify_locations(cadata=self.ca().decode("ascii"))
                    context = candidate
                connection = http.client.HTTPSConnection(
                    self.domain or "localhost",
                    self.https_port,
                    timeout=5,
                    context=context,
                )
                try:
                    connection.request("GET", "/readyz")
                    response = connection.getresponse()
                    if (
                        response.status == 200
                        and response.getheader("X-Mirana-Instance")
                        == self.values["MIRANA_INSTANCE"]
                    ):
                        return
                finally:
                    connection.close()
            except (OSError, http.client.HTTPException, OperationError):
                pass
            time.sleep(3)
        raise OperationError("The Caddy HTTPS health check timed out. Check DNS and TCP ports.")

    def start(self, previous: str = "") -> None:
        self.render()
        if not self.optimized:
            self.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "postgres")
        telegram = ("telegram", f"--previous={previous}")
        if not self.webhook:
            self.internal(*telegram)
        self.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "120", "--remove-orphans")
        self.health()
        if self.webhook:
            self.internal(*telegram, running=True)

    def stop_app(self) -> None:
        services = ("caddy", "web", "worker")
        self.run("stop", *services, *(["bot"] if self.has_polling_service else []), polling=True)

    def pg(
        self, *args: str, stdin: BinaryIO | None = None, stdout: BinaryIO | None = None
    ) -> bytes:
        return self.run("exec", "-T", "postgres", *args, stdin=stdin, stdout=stdout)

    def prepare_database(self) -> None:
        self.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "postgres")
        for user, variable in (
            ("mirana", "POSTGRES_APP_PASSWORD"),
            (PG_MAINTENANCE, "POSTGRES_PASSWORD"),
        ):
            try:
                self.pg(
                    "sh",
                    "-c",
                    f'PGCONNECT_TIMEOUT=5 PGPASSWORD="${variable}" exec psql -X -w -h postgres '
                    f'-U {user} -d mirana -c "SELECT 1" >/dev/null',
                )
            except OperationError:
                raise OperationError(
                    f"Could not sign in to PostgreSQL as {user}. If this server has an existing "
                    "Mirana database, restore the original /opt/mirana/.env or recover its "
                    "credentials before retrying."
                ) from None

    def migrate(self) -> None:
        if self.optimized:
            self.internal("bootstrap")
        else:
            self.app("botctl", "migrate")
            self.app("botctl", "seed")

    def owner_exists(self, *, running: bool = False) -> bool:
        return self.internal("owners-exist", capture=True, running=running).strip() == b"yes"

    def build_images(self, previous: "Stack | None") -> None:
        if not self.optimized or not image_exists(f"mirana-app:{self.release}"):
            print("Preparing the Mirana application image...", flush=True)
            self.run("build", "web")
        destination = f"mirana-proxy:{self.release}"
        if self.optimized and image_exists(destination):
            return
        if self.optimized and previous and self.proxy_recipe == previous.proxy_recipe:
            source = f"mirana-proxy:{previous.release}"
            if image_exists(source):
                checked(["docker", "--context", "default", "image", "tag", source, destination])
                return
        print("Preparing the Mirana HTTPS proxy image...", flush=True)
        self.run("build", "caddy")

    def archive(self, operation: str, passphrase: str, source: Path, destination: Path) -> None:
        password_line = base64.b64encode(passphrase.encode()) + b"\n"
        with destination.open("wb") as output, source.open("rb") as input_file:
            args = self.arguments(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "web",
                "python",
                "-m",
                "app.cli.archive",
                operation,
            )
            with subprocess.Popen(
                args, env=self.environment(), stdin=subprocess.PIPE, stdout=output
            ) as process:
                assert process.stdin is not None
                try:
                    with process.stdin:
                        process.stdin.write(password_line)
                        shutil.copyfileobj(input_file, process.stdin)
                except BrokenPipeError:
                    pass
                if process.wait() != 0:
                    raise OperationError("The archive operation failed.")
            output.flush()
            os.fsync(output.fileno())


def save_env(stack: Stack) -> None:
    write(stack.root / ".env", format_env(stack.values))


def snapshot(stack: Stack, destination: Path, passphrase: str) -> None:
    with TemporaryDirectory(dir=stack.root / "history") as temp:
        work = Path(temp)
        (work / "environment").write_bytes(format_env(stack.values))
        (work / "version").write_text(stack.release, encoding="ascii")
        dump = work / "database"
        with dump.open("wb") as target:
            stack.pg(
                "pg_dump",
                "-U",
                PG_MAINTENANCE,
                "-d",
                "mirana",
                "-Fc",
                "--no-owner",
                "--no-acl",
                "--exclude-table-data=*.telegram_admin_access",
                "--lock-wait-timeout=10s",
                stdout=target,
            )
        archive = work / "transfer.tar"
        with tarfile.open(archive, "w") as output:
            for name in ("database", "environment", "version"):
                output.add(work / name, arcname=name)
        with NamedTemporaryFile(dir=destination.parent, delete=False) as target:
            partial = Path(target.name)
        try:
            stack.archive("seal", passphrase, archive, partial)
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)


@contextmanager
def unpack(
    stack: Stack, source: Path, passphrase: str
) -> Iterator[tuple[Path, dict[str, str], str]]:
    with TemporaryDirectory(dir=stack.root / "history") as temp:
        work = Path(temp)
        archive = work / "transfer.tar"
        stack.archive("unseal", passphrase, source, archive)
        with tarfile.open(archive, "r:") as tar:
            required = {"database", "environment", "version"}
            files = tar.getmembers()
            if (
                len(files) != 3
                or {item.name for item in files} != required
                or any(not item.isfile() for item in files)
            ):
                raise OperationError("The archive contents are invalid.")
            for item in files:
                if item.name != "database" and item.size > 64 * 1024:
                    raise OperationError("The archive metadata is invalid.")
                data = tar.extractfile(item)
                assert data is not None
                with data, (work / item.name).open("wb") as target:
                    shutil.copyfileobj(data, target)
        values = parse_env((work / "environment").read_text(encoding="utf-8"))
        version = (work / "version").read_text(encoding="ascii")
        version_of(version)
        yield work / "database", values, version


def drop_db(stack: Stack, name: str) -> None:
    stack.pg("dropdb", "-U", PG_MAINTENANCE, "--if-exists", "--force", name)


def replace_database(stack: Stack, dump: Path) -> None:
    suffix = secrets.token_hex(8)
    staged, previous = f"mirana_restore_{suffix}", f"mirana_before_{suffix}"
    stack.pg("createdb", "-U", PG_MAINTENANCE, "--template=template0", "--owner=mirana", staged)
    try:
        with dump.open("rb") as source:
            stack.pg(
                "pg_restore",
                "-U",
                PG_MAINTENANCE,
                "--role=mirana",
                "--no-owner",
                "--no-acl",
                "--single-transaction",
                "--exit-on-error",
                "-d",
                staged,
                stdin=source,
            )
        stack.pg(
            "psql",
            "-X",
            "-U",
            PG_MAINTENANCE,
            "--set",
            "ON_ERROR_STOP=1",
            "-d",
            "postgres",
            "--single-transaction",
            "-c",
            f"ALTER DATABASE mirana RENAME TO {previous}",
            "-c",
            f"ALTER DATABASE {staged} RENAME TO mirana",
        )
        drop_db(stack, previous)
    finally:
        drop_db(stack, staged)


def active(root: Path) -> Stack:
    marker, env = root / "active", root / ".env"
    if not marker.is_file():
        raise OperationError(
            "Setup has not finished. From the existing Git checkout run "
            "bash deploy/install.sh --setup, or rerun the installer bundle."
        )
    if not env.is_file():
        raise OperationError("Restore the original /opt/mirana/.env before starting Mirana.")
    release = marker.read_text(encoding="ascii").strip()
    return Stack(root, release, parse_env(env.read_text(encoding="utf-8")))


def mark_active(stack: Stack) -> None:
    write(stack.root / "active", (stack.release + "\n").encode("ascii"))


def release_traffic(root: Path) -> None:
    (root / "pending.json").unlink(missing_ok=True)
    sync_directory(root)
    (root / "state/paused").unlink(missing_ok=True)


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)


def snapshot_path(root: Path) -> Path:
    return root / "history" / f"mirana-{stamp()}.mmove"


def restore_snapshot(stack: Stack, path: Path, previous_webhook: str) -> None:
    stack.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "postgres")
    with unpack(stack, path, stack.values["LOCAL_ARCHIVE_KEY"]) as (dump, values, version):
        if version != stack.release or values != stack.values:
            raise OperationError("The rollback archive does not match the previous deployment.")
        replace_database(stack, dump)
    save_env(stack)
    stack.start(previous_webhook)
    mark_active(stack)


def recover(root: Path) -> None:
    journal = root / "pending.json"
    if not journal.exists():
        if (root / "active").is_file():
            release_traffic(root)
        return
    data = read_json(journal)
    current = Stack(root, data["attempted"], parse_env((root / ".env").read_text(encoding="utf-8")))
    current.stop_app()
    previous = Stack(root, data["previous"], current.values)
    if data["archive"] is None:
        previous.start()
        release_traffic(root)
        return
    local_key = current.values["LOCAL_ARCHIVE_KEY"]
    previous_archive = Path(data["archive"])
    previous.run("up", "-d", "--no-build", "--wait", "--wait-timeout", "90", "postgres")
    with unpack(previous, previous_archive, local_key) as (dump, values, version):
        if version != previous.release:
            raise OperationError("The recovery archive does not match the previous release.")
        previous = Stack(root, version, values)
        replace_database(previous, dump)
    save_env(previous)
    previous.start(data["attempted_webhook"])
    mark_active(previous)
    install_entry(previous)
    previous.audit("rollback")
    release_traffic(root)
    print(f"Recovered Mirana {previous.release}.", flush=True)


def journal_snapshot(current: Stack, attempted: Stack) -> Path:
    archive = snapshot_path(current.root)
    journal = current.root / "pending.json"
    values = {
        "previous": current.release,
        "attempted": attempted.release,
        "archive": None,
        "attempted_webhook": attempted.webhook,
    }
    write_json(journal, values)
    current.stop_app()
    write(current.root / "state/paused", b"paused\n", 0o644)
    snapshot(current, archive, current.values["LOCAL_ARCHIVE_KEY"])
    write_json(journal, {**values, "archive": str(archive)})
    return archive


def install_launcher(source: Path) -> None:
    write(ENTRY, source.read_bytes(), 0o755)
    launcher = (
        "#!/usr/bin/env python3\nfrom runpy import run_path\n"
        f"run_path({str(ENTRY)!r}, run_name='__main__')\n"
    )
    write(COMMAND_ENTRY, launcher.encode("utf-8"), 0o755)


def install_entry(stack: Stack) -> None:
    if version_of(stack.release) < (0, 5, 6) and (stack.root / "telegram-updates").is_file():
        set_telegram_updates(stack, False)
    install_launcher(stack.path / "deploy/host.py")
    unit = (
        "[Unit]\nDescription=Recover an interrupted Mirana deployment\n"
        "After=docker.service\nRequires=docker.service\n"
        "[Service]\nType=oneshot\nExecStart=/usr/local/bin/miranabot _recover\n"
        "[Install]\nWantedBy=multi-user.target\n"
    )
    write(RECOVERY_UNIT, unit.encode(), 0o644)
    checked(["systemctl", "daemon-reload"])
    checked(["systemctl", "enable", "mirana-recovery.service"])


def issue_enrollment(stack: Stack, *, running: bool = False) -> None:
    marker = stack.root / "enrollment.json"
    if stack.owner_exists(running=running):
        marker.unlink(missing_ok=True)
        return
    code = secrets.token_urlsafe(16)
    write_json(
        marker, {"digest": hashlib.sha256(code.encode()).hexdigest(), "expires": time.time() + 900}
    )
    print(
        "Run sudo miranabot admin enroll within 15 minutes. Enter this one-time code when prompted."
    )
    print(code)


def enroll(stack: Stack) -> None:
    marker = stack.root / "enrollment.json"
    if stack.owner_exists():
        marker.unlink(missing_ok=True)
        raise OperationError("An administrator is already enrolled.")
    if not marker.is_file():
        raise OperationError("Create a new setup code with miranabot admin enrollment-code.")
    record = read_json(marker)
    supplied = getpass.getpass("One-time enrollment code: ")
    digest = hashlib.sha256(supplied.encode()).hexdigest()
    if record["expires"] < time.time() or not hmac.compare_digest(record["digest"], digest):
        raise OperationError("The one-time enrollment code is invalid or expired.")
    stack.app("botctl", "create-owner", tty=True)
    if stack.owner_exists():
        marker.unlink()


def prompt_domain() -> dict[str, str] | None:
    name = input("Public domain name: ").strip()
    selected = choose("HTTPS port", ["443 (standard)", "8443", "Enter a custom port"])
    if selected is None:
        return None
    port = domain_port(
        input("Custom HTTPS port: ").strip() if selected == 2 else ("443", "8443")[selected]
    )
    local_ca = False
    if port != 443:
        certificate = choose(
            "HTTPS certificate",
            ["Public certificate (requires TCP 80)", "Local CA (only the selected port)"],
        )
        if certificate is None:
            return None
        local_ca = certificate == 1
    return domain_settings(name, str(port), local_ca)


def choose_domain(args: argparse.Namespace) -> dict[str, str]:
    if args.domain is not None:
        return domain_settings(args.domain, args.https_port, args.local_ca)
    if not args.non_interactive and sys.stdin.isatty():
        if input("1) Configure a domain  2) Use the SSH tunnel [2]: ").strip() == "1":
            return prompt_domain() or {"MIRANA_DOMAIN": ""}
    return {"MIRANA_DOMAIN": ""}


def apply_release(root: Path, source: Path, args: argparse.Namespace) -> None:
    release = (source / "VERSION").read_text(encoding="ascii").strip()
    version_of(release)
    old = active(root) if (root / "active").is_file() else None
    fresh = old is None and not (root / ".env").is_file()
    if old is None:
        install_launcher(source / "deploy/host.py")
    if old is not None:
        if version_of(release) < version_of(old.release):
            raise OperationError("Use miranabot rollback for an older release.")
        if args.domain is not None or args.bot_token is not None:
            raise OperationError(
                "Use miranabot domain or config to change settings after installation."
            )
        if release == old.release:
            old.start()
            install_entry(old)
            issue_enrollment(old, running=True)
            print(f"Mirana {release} is running at {old.origin}.")
            return
        values = old.values
    elif (root / ".env").is_file():
        values = parse_env((root / ".env").read_text(encoding="utf-8"))
        if args.domain is not None:
            values.update(domain_settings(args.domain, args.https_port, args.local_ca))
        supplied = args.bot_token or os.environ.get("MIRANA_BOT_TOKEN")
        if supplied:
            values["TELEGRAM_BOT_TOKEN"] = option_token(supplied, args.non_interactive)
    else:
        volumes = checked(
            [
                "docker",
                "--context",
                "default",
                "volume",
                "ls",
                "--filter",
                f"name={PG_VOLUME}",
                "--format",
                "{{.Name}}",
            ],
            capture=True,
        )
        if PG_VOLUME.encode("ascii") in volumes.splitlines():
            raise OperationError(
                "Found the existing Mirana PostgreSQL volume. Restore the original "
                "/opt/mirana/.env before retrying setup."
            )
        token = option_token(args.bot_token, args.non_interactive)
        values = {**new_env(token, ""), **choose_domain(args)}
    stack = Stack(root, release, values)
    if stack.domain:
        check_dns(stack.domain)
        if fresh:
            check_public_ports(stack.public_ports)
    update_inbox(root)
    if not stack.path.is_dir():
        with TemporaryDirectory(dir=stack.path.parent) as temporary:
            staged = Path(temporary) / "release"
            shutil.copytree(
                source, staged, ignore=shutil.ignore_patterns("source.tar.gz", "docker.asc")
            )
            staged.replace(stack.path)
    save_env(stack)
    (old or stack).prepare_database()
    stack.build_images(old)
    archive = None
    try:
        if old is not None:
            archive = journal_snapshot(old, stack)
        else:
            write(root / "state/paused", b"paused\n", 0o644)
        stack.migrate()
        stack.start(old.webhook if old is not None else "")
        stack.audit("update" if old is not None else "install")
        install_entry(stack)
        mark_active(stack)
        if old is not None and archive is not None:
            write_json(root / "rollback.json", {"release": old.release, "archive": str(archive)})
        release_traffic(root)
    except (OperationError, KeyboardInterrupt, OSError):
        if (root / "pending.json").is_file():
            recover(root)
        elif old is not None:
            old.start()
        else:
            stack.stop_app()
        raise
    issue_enrollment(stack, running=True)
    print(f"Mirana {release} is running at {stack.origin}.")
    if not stack.domain:
        print("Reach the localhost panel over SSH. See miranabot domain status for the address.")


def change_configuration(before: Stack, values: dict[str, str], action: str) -> Stack:
    after = Stack(before.root, before.release, values)
    if after.domain and (after.origin != before.origin or after.local_ca != before.local_ca):
        check_dns(after.domain)
        before_ports = before.public_ports or {8000, before.https_port}
        check_public_ports(after.public_ports - before_ports)
    after.internal("validate")
    try:
        journal_snapshot(before, after)
        save_env(after)
        after.start(before.webhook)
        after.audit(action)
        release_traffic(before.root)
    except (OperationError, KeyboardInterrupt, OSError):
        recover(before.root)
        raise
    return after


def restore_file(stack: Stack, source: Path, *, transferring: bool) -> None:
    password = (
        getpass.getpass("Transfer passphrase: ")
        if transferring
        else stack.values["LOCAL_ARCHIVE_KEY"]
    )
    with unpack(stack, source, password) as (dump, values, version):
        if version != stack.release:
            raise OperationError("Install the same Mirana release as the archive before restoring.")
        if transferring:
            incoming_webhook = Stack(stack.root, version, values).webhook
            values.update({key: stack.values[key] for key in LOCAL_KEYS})
            for key in DOMAIN_OPTIONS:
                values.pop(key, None)
                if key in stack.values:
                    values[key] = stack.values[key]
        else:
            incoming_webhook = stack.webhook
        target = Stack(stack.root, stack.release, values)
        if (
            target.values["TELEGRAM_BOT_TOKEN"] != stack.values["TELEGRAM_BOT_TOKEN"]
            and stack.webhook
        ):
            raise OperationError("Switch to the SSH tunnel before restoring a different bot.")
        target.internal("validate")
        try:
            journal_snapshot(stack, target)
            replace_database(stack, dump)
            save_env(target)
            target.start(incoming_webhook)
            target.audit("import" if transferring else "restore")
            release_traffic(stack.root)
        except (OperationError, KeyboardInterrupt, OSError):
            if (stack.root / "pending.json").is_file():
                recover(stack.root)
            else:
                stack.start()
            raise


def rollback(stack: Stack) -> None:
    rollback_file = stack.root / "rollback.json"
    if not rollback_file.is_file():
        raise OperationError("There is no previous installation to roll back to.")
    record = read_json(rollback_file)
    path = Path(record["archive"])
    old = Stack(stack.root, record["release"], stack.values)
    with unpack(old, path, stack.values["LOCAL_ARCHIVE_KEY"]) as (_, values, version):
        if version != old.release:
            raise OperationError("The rollback archive has the wrong version.")
    old = Stack(stack.root, old.release, values)
    try:
        journal_snapshot(stack, old)
        restore_snapshot(old, path, stack.webhook)
        old.audit("rollback")
        install_entry(old)
        rollback_file.unlink()
        release_traffic(stack.root)
    except (OperationError, KeyboardInterrupt, OSError):
        if (stack.root / "pending.json").is_file():
            recover(stack.root)
        else:
            stack.start()
        raise


@contextmanager
def host_lock(root: Path, *, blocking: bool = True) -> Iterator[None]:
    import fcntl

    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if root.is_symlink() or root.stat().st_mode & 0o077 or root.stat().st_uid != 0:
        raise OperationError("The installation directory must be private and owned by root.")
    for name in ("history", "releases", "state", "transfer"):
        (root / name).mkdir(exist_ok=True, mode=0o755 if name == "state" else 0o700)
    (root / "state").chmod(0o755)
    with (root / "lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise OperationError(
                "Mirana is applying a change. Open management after it finishes."
            ) from None
        yield


def installer_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mirana installer")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--git-origin", default="")
    parser.add_argument("--domain")
    parser.add_argument("--https-port")
    parser.add_argument("--local-ca", action="store_true")
    parser.add_argument("--bot-token")
    parser.add_argument("--non-interactive", action="store_true")
    return parser


def update_inbox(root: Path) -> Path:
    inbox = root / "update-requests"
    inbox.mkdir(mode=0o700, exist_ok=True)
    if inbox.is_symlink():
        raise OperationError("Invalid update request directory.")
    inbox.chmod(0o700)
    os.chown(inbox, 10001, 10001)
    return inbox


def update_origin(root: Path) -> str:
    path = root / "update-origin"
    origin = path.read_text(encoding="ascii").strip() if path.is_file() else ""
    if not GIT_ORIGIN.fullmatch(origin):
        raise OperationError("Set the private GitHub SSH repository in the Updates menu.")
    return origin


def git_update(*args: str, stdout: BinaryIO | None = None) -> bytes:
    try:
        result = subprocess.run(
            [*GIT_COMMAND, *args],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
            stdout=stdout if stdout else subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise OperationError("Could not reach GitHub with the server's SSH access.") from None
    if result.returncode:
        raise OperationError("GitHub update failed. Check the server's read-only SSH access.")
    return result.stdout or b""


def latest_release(stack: Stack) -> tuple[str, str] | None:
    refs = git_update("ls-remote", "--refs", "--tags", "--", update_origin(stack.root))
    versions: list[tuple[tuple[int, ...], str, str]] = []
    current = version_of(stack.release)
    for line in refs.decode("ascii", errors="ignore").splitlines():
        revision, _, ref = line.partition("\t")
        tag = ref.removeprefix("refs/tags/")
        if UPDATE_TAG.fullmatch(tag) and UPDATE_HASH.fullmatch(revision):
            version = version_of(tag[1:])
            if version > current:
                versions.append((version, tag, revision))
    if not versions:
        return None
    _, tag, revision = max(versions)
    return tag, revision


def update_status(
    stack: Stack, candidate: tuple[str, str] | None = None, phase: str = "ready"
) -> None:
    tag, revision = candidate or ("", "")
    data = {
        "current": stack.release,
        "tag": tag,
        "revision": revision,
        "phase": phase,
        "telegram": (stack.root / "telegram-updates").is_file(),
    }
    write(
        stack.root / "state/update.json",
        json.dumps(data).encode("utf-8"),
        0o644,
    )


def install_git_release(stack: Stack, candidate: tuple[str, str]) -> None:
    tag, revision = candidate
    if not UPDATE_TAG.fullmatch(tag) or not UPDATE_HASH.fullmatch(revision):
        raise OperationError("The GitHub release reference is invalid.")
    preflight(argparse.Namespace(domain=None, bot_token=None))
    staged = stack.root / "releases" / tag[1:]
    marker = staged / ".git-release"
    if staged.exists() and (
        not marker.is_file() or marker.read_text(encoding="ascii").strip() != revision
    ):
        raise OperationError("This version is already staged from a different source.")
    with TemporaryDirectory(dir=stack.root) as temporary:
        work = Path(temporary)
        checkout, archive, source = work / "checkout", work / "runtime.tar", work / "runtime"
        git_update(
            "clone",
            "--no-checkout",
            "--depth",
            "1",
            "--branch",
            tag,
            "--",
            update_origin(stack.root),
            str(checkout),
        )
        ref = f"refs/tags/{tag}"
        actual = git_update("-C", str(checkout), "rev-parse", ref).decode("ascii").strip()
        if actual != revision:
            raise OperationError("The release changed on GitHub. Check for updates again.")
        with archive.open("wb") as output:
            git_update(
                "-C",
                str(checkout),
                "archive",
                ref,
                "--",
                ".dockerignore",
                ".env.example",
                "VERSION",
                "alembic.ini",
                "pyproject.toml",
                "deploy",
                "backend/app",
                "backend/migrations",
                "web/dist",
                stdout=output,
            )
        source.mkdir()
        checked(["tar", "-xf", str(archive), "-C", str(source)])
        if (source / "VERSION").read_text(encoding="ascii").strip() != tag[1:]:
            raise OperationError("The release version does not match its tag.")
        (source / ".git-release").write_text(revision + "\n", encoding="ascii")
        apply_release(
            stack.root,
            source,
            argparse.Namespace(domain=None, bot_token=None, non_interactive=True),
        )


def queued_release(root: Path) -> tuple[str, str] | None:
    request = root / "update-requests" / "request"
    try:
        fd = os.open(request, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            message = handle.read(100) if stat.S_ISREG(info.st_mode) else b""
    except OSError:
        message = b""
    try:
        request.unlink(missing_ok=True)
    except IsADirectoryError:
        return None
    tag, _, revision = message.decode("ascii", errors="replace").strip().partition(" ")
    return (
        (tag, revision) if UPDATE_TAG.fullmatch(tag) and UPDATE_HASH.fullmatch(revision) else None
    )


def refresh_updates(stack: Stack, *, from_timer: bool = False) -> None:
    status = stack.root / "state/update.json"
    requested = None
    if from_timer:
        if not (stack.root / "telegram-updates").is_file():
            return
        requested = queued_release(stack.root)
        if requested is not None and version_of(requested[0][1:]) <= version_of(stack.release):
            requested = None
        if (
            requested is None
            and status.is_file()
            and time.time() - status.stat().st_mtime < 1800
            and read_json(status).get("phase") != "running"
        ):
            return
    try:
        if requested is not None:
            update_status(stack, requested, "running")
        available = latest_release(stack)
        if requested is not None:
            if requested != available:
                raise OperationError("The requested release changed. Check for updates again.")
            install_git_release(stack, requested)
            stack = active(stack.root)
            available = None
        update_status(stack, available)
    except (OperationError, OSError, ValueError, tarfile.TarError, KeyboardInterrupt):
        update_status(active(stack.root), phase="failed")
        raise


def set_telegram_updates(stack: Stack, enabled: bool) -> None:
    marker = stack.root / "telegram-updates"
    if enabled:
        available = latest_release(stack)
        service = (
            "[Unit]\nDescription=Check Mirana releases and process approved updates\n"
            "[Service]\nType=oneshot\nTimeoutStartSec=infinity\n"
            "ExecStart=/usr/local/bin/miranabot _check_updates\n"
        )
        timer = (
            "[Unit]\nDescription=Mirana release updates\n[Timer]\n"
            "OnBootSec=1min\nOnUnitInactiveSec=1min\n[Install]\nWantedBy=timers.target\n"
        )
        write(UPDATE_UNITS / "mirana-update.service", service.encode(), 0o644)
        write(UPDATE_UNITS / "mirana-update.timer", timer.encode(), 0o644)
        checked(["systemctl", "daemon-reload"])
        queued_release(stack.root)
        checked(["systemctl", "enable", "--now", "mirana-update.timer"])
        write(marker, b"enabled\n")
        update_status(stack, available)
    else:
        marker.unlink(missing_ok=True)
        queued_release(stack.root)
        checked(["systemctl", "disable", "--now", "mirana-update.timer"])
        update_status(stack, phase="unchecked")


def updates_menu(stack: Stack) -> None:
    selected = choose(
        "Updates",
        [
            "Check and install from GitHub",
            "Update from a bundle",
            "Private Git repository",
            "Telegram update access",
        ],
    )
    if selected is None:
        return
    if selected == 1:
        host_menu(stack, 29)
        return
    with host_lock(stack.root):
        recover(stack.root)
        stack = active(stack.root)
        if selected == 0:
            available = latest_release(stack)
            update_status(stack, available)
            if available is None:
                print(f"Mirana {stack.release} is up to date.")
            elif confirm(f"Install {available[0]} from the private repository?"):
                try:
                    update_status(stack, available, "running")
                    install_git_release(stack, available)
                except (OperationError, OSError, ValueError, tarfile.TarError, KeyboardInterrupt):
                    update_status(active(stack.root), phase="failed")
                    raise
                update_status(active(stack.root))
        elif selected == 2:
            origin = input("Private GitHub SSH URL: ").strip()
            if not GIT_ORIGIN.fullmatch(origin):
                raise OperationError(
                    "Enter a GitHub SSH URL such as git@github.com:owner/repo.git."
                )
            if confirm(f"Use {origin} as the Mirana release source?"):
                git_update("ls-remote", "--refs", "--tags", "--", origin)
                queued_release(stack.root)
                write(stack.root / "update-origin", (origin + "\n").encode("ascii"))
                refresh_updates(stack)
        else:
            enabled = (stack.root / "telegram-updates").is_file()
            if confirm(f"{'Disable' if enabled else 'Enable'} owner updates from Telegram?"):
                set_telegram_updates(stack, not enabled)


def preflight(args: argparse.Namespace) -> None:
    site = domain_settings(
        args.domain or "", getattr(args, "https_port", None), getattr(args, "local_ca", False)
    )
    if site["MIRANA_DOMAIN"]:
        check_dns(site["MIRANA_DOMAIN"])
    if args.bot_token and not TOKEN.fullmatch(args.bot_token):
        raise OperationError("The Telegram bot token format is invalid.")
    if shutil.disk_usage(ROOT.parent).free < 3 * 1024**3:
        raise OperationError("At least 3 GiB of free disk space is required.")
    entries = Path("/proc/meminfo").read_text(encoding="ascii")
    capacities = [
        int(line.split()[1])
        for line in entries.splitlines()
        if line.startswith(("MemTotal:", "SwapTotal:"))
    ]
    if sum(capacities) < 1024**2:
        raise OperationError("At least 1 GiB of RAM plus swap is required.")


def operator_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="miranabot", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "backup", "rollback", "stop", "start", "_recover"):
        sub.add_parser(name)
    sub.add_parser("updates", help="Open GitHub, bundle and Telegram update options.")
    sub.add_parser("web-setup", help="Set up the web panel and first owner.")
    logs = sub.add_parser("logs")
    logs.add_argument("service", nargs="?", choices=SERVICES)
    logs.add_argument("-f", "--follow", action="store_true")
    restart = sub.add_parser("restart")
    restart.add_argument("service", nargs="?", choices=SERVICES)
    for name in ("update", "restore", "export", "import"):
        options = sub.add_parser(name)
        if name == "export":
            options.add_argument("file", nargs="?", type=Path)
        else:
            options.add_argument("file", type=Path)
    domain = sub.add_parser("domain")
    domain.add_argument("action", choices=("status", "set", "clear", "certificate"))
    domain.add_argument("domain", nargs="?")
    domain.add_argument("--port")
    domain.add_argument("--local-ca", action="store_true")
    config = sub.add_parser("config")
    config.add_argument("action", choices=("get", "set"))
    config.add_argument("key", choices=CONFIG_KEYS)
    admin = sub.add_parser("admin")
    admin.add_argument("action", choices=("enroll", "enrollment-code"))
    return parser


def local_admin(stack: Stack, args: argparse.Namespace) -> None:
    if args.action == "enroll":
        enroll(stack)
    elif confirm("Replace the first-owner enrollment code?"):
        issue_enrollment(stack)


def manage_domain(stack: Stack, args: argparse.Namespace) -> None:
    if args.action == "status":
        print(stack.origin)
        if stack.local_ca:
            connection = os.environ.get("SSH_CONNECTION", "").split()
            address, port = "SERVER_IP", ""
            user = os.environ.get("SUDO_USER", "root")
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+", user):
                user = "root"
            if len(connection) == 4:
                try:
                    server_ip = ipaddress.ip_address(connection[2])
                    if server_ip.is_global:
                        address = str(server_ip)
                    if connection[3].isdigit() and 1 <= int(connection[3]) <= 65535:
                        port = f"-p {int(connection[3])} " if connection[3] != "22" else ""
                except ValueError:
                    pass
            certificate = "miranabot domain certificate"
            if user != "root":
                certificate = f"sudo {certificate}"
            print("On your computer, download and trust the local CA:")
            print(f"ssh {port}{user}@{address} '{certificate}' > mirana-local-ca.crt")
            if not stack.domain:
                print("Keep this SSH tunnel open, then open the URL above:")
                print(f"ssh {port}-N -L 8443:127.0.0.1:8443 {user}@{address}")
        return
    if args.action == "certificate":
        if not stack.local_ca:
            raise OperationError("Public mode uses a publicly trusted ACME certificate.")
        sys.stdout.buffer.write(stack.ca())
        return
    if args.action == "set" and not args.domain:
        raise OperationError("Enter miranabot domain set example.com --port 8443.")
    settings = domain_settings(
        args.domain if args.action == "set" else "", args.port, args.local_ca
    )
    set_domain(stack, settings)


def set_domain(stack: Stack, settings: dict[str, str]) -> None:
    values = {key: value for key, value in stack.values.items() if key not in DOMAIN_OPTIONS}
    candidate = Stack(stack.root, stack.release, {**values, **settings})
    if (candidate.origin, candidate.local_ca) == (stack.origin, stack.local_ca):
        print(stack.origin)
    elif confirm(f"Switch the Mirana web panel to {candidate.origin}?"):
        result = change_configuration(stack, candidate.values, "domain")
        manage_domain(result, argparse.Namespace(action="status"))


def command(stack: Stack, args: argparse.Namespace) -> None:
    if args.command == "status":
        print(f"Mirana {stack.release} · {stack.origin}", flush=True)
        stack.run("ps", "--format", "table {{.Name}}\t{{.Status}}")
    elif args.command == "restart" and confirm("Restart the selected Mirana services?"):
        stack.run("restart", *([stack.service_name(args.service)] if args.service else []))
        stack.health()
        stack.audit("restart")
    elif args.command == "stop" and confirm("Stop the web panel, polling and worker?"):
        stack.audit("stop")
        stack.stop_app()
    elif args.command == "start" and confirm("Start the Mirana application services?"):
        stack.start()
        stack.audit("start")
    elif args.command == "domain":
        manage_domain(stack, args)
    elif args.command == "admin":
        local_admin(stack, args)
    elif args.command == "config":
        if args.action == "get":
            value = stack.values.get(args.key)
            print("Configured" if value and args.key != "LOG_LEVEL" else value or "Not configured")
        elif confirm(f"Change {args.key} and restart Mirana?"):
            if args.key == "LOG_LEVEL":
                levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
                selection = choose("Log level", levels)
                if selection is None:
                    return
                value = levels[selection]
            else:
                value = getpass.getpass(f"{args.key} (empty to clear an optional value): ")
            if args.key == "TELEGRAM_BOT_TOKEN" and (not TOKEN.fullmatch(value) or stack.webhook):
                raise OperationError(
                    "Use a valid token. Switch to the local tunnel for token rotation."
                )
            change_configuration(stack, {**stack.values, args.key: value}, "configuration")
    elif args.command in {"backup", "export"} and confirm("Create the encrypted archive?"):
        destination = snapshot_path(stack.root)
        passphrase = stack.values["LOCAL_ARCHIVE_KEY"]
        if args.command == "export":
            destination = (
                args.file.resolve()
                if args.file
                else stack.root / "transfer" / f"mirana-{stamp()}.mmove"
            )
            if destination.exists():
                raise OperationError("Use a new archive filename.")
            passphrase = getpass.getpass("Transfer passphrase (at least 12 bytes): ")
            if (
                passphrase != getpass.getpass("Repeat passphrase: ")
                or len(passphrase.encode()) < 12
            ):
                raise OperationError("The archive passphrases do not match or are too short.")
        snapshot(stack, destination, passphrase)
        stack.audit(args.command)
        print(destination)
    elif args.command in {"restore", "import"} and confirm(
        "Replace the current database and settings?"
    ):
        restore_file(stack, args.file.resolve(strict=True), transferring=args.command == "import")
    elif args.command == "rollback" and confirm(
        "Restore the previous release and its database snapshot?"
    ):
        rollback(stack)


def choose(title: str, choices: list[str], *, exit_label: str = "Back") -> int | None:
    page = 0
    while True:
        start = page * 7
        items = choices[start : start + 7]
        print(f"\nMirana  •  {title}")
        for index, item in enumerate(items, 1):
            print(f"{index}) {item[:74]}")
        if not items:
            print("No files available.")
        if page:
            print("8) Previous page")
        if start + 7 < len(choices):
            print("9) Next page")
        answer = input(f"0) {exit_label} [0]: ").strip()
        if answer in ("", "0"):
            return None
        if answer == "8" and page:
            page -= 1
        elif answer == "9" and start + 7 < len(choices):
            page += 1
        elif answer in "1234567" and len(answer) == 1 and int(answer) <= len(items):
            return start + int(answer) - 1


def choose_file(directory: Path, suffix: str) -> Path | None:
    files = sorted(
        (
            path
            for path in directory.glob(f"mirana-*{suffix}")
            if path.is_file() and not path.is_symlink()
        ),
        reverse=True,
    )
    index = choose(f"Select a {suffix} file", [path.name for path in files])
    return files[index] if index is not None else None


def web_setup_menu(stack: Stack) -> None:
    selected = choose(
        "Web panel setup",
        [
            "Address and connection",
            "Public HTTPS domain",
            "Private SSH tunnel",
            "First owner enrollment",
            "Link an owner to Telegram",
        ],
    )
    if selected is None:
        return
    if selected == 4:
        print(
            "In the web panel, bind the owner's Telegram ID under Administrators.\n"
            "Then open Telegram administration, confirm your identity and use the one-time command."
        )
        return
    if selected == 0:
        manage_domain(stack, argparse.Namespace(action="status"))
        return
    with host_lock(stack.root):
        recover(stack.root)
        stack = active(stack.root)
        if selected == 3:
            if stack.owner_exists():
                print("The owner is enrolled. Use the web panel address to sign in.")
            elif confirm("Create an enrollment code for the first web administrator?"):
                issue_enrollment(stack)
                enroll(stack)
            return
        settings = prompt_domain() if selected == 1 else {"MIRANA_DOMAIN": ""}
        if settings is not None:
            set_domain(stack, settings)


def host_menu(stack: Stack, code: int) -> bool:
    # The container can request only one of these fixed host menus via its exit status.
    if 21 <= code <= 24:
        options = {21: ("--follow",), 22: ("web",), 23: ("worker",), 24: ()}
        if code == 24:
            data = stack.run("logs", "--no-color", "--tail", "100", capture=True)
            for line in data.decode("utf-8", errors="replace").splitlines():
                if re.search(r"\b(?:error|critical|fatal)\b", line, re.IGNORECASE):
                    print(line[:240])
        else:
            stack.run("logs", "--tail", "100", *options[code])
        return True
    if code == 29:
        file = choose_file(stack.root / "transfer", ".run")
        if file is not None and confirm(f"Update from {file.name}?"):
            checked(["bash", str(file), "--non-interactive"])
        return True
    if code == 34:
        updates_menu(stack)
        return True
    selections = {
        20: ["status"],
        25: ["backup"],
        27: ["export"],
        30: ["rollback"],
    }
    if code in (26, 28):
        folder = "history" if code == 26 else "transfer"
        file = choose_file(stack.root / folder, ".mmove")
        if file is None:
            return False
        args = ["restore" if code == 26 else "import", str(file)]
    elif code == 31:
        web_setup_menu(stack)
        return True
    elif code == 32:
        selected = choose("Telegram and logging", list(CONFIG_KEYS))
        if selected is None:
            return False
        args = ["config", "set", CONFIG_KEYS[selected]]
    elif code == 33:
        available = [
            service
            for service in SERVICES
            if service != "bot" or (stack.has_polling_service and not stack.webhook)
        ]
        selected = choose("Restart", ["All services", *available])
        if selected is None:
            return False
        args = ["restart", *([available[selected - 1]] if selected else [])]
    elif code in selections:
        args = selections[code]
    else:
        raise OperationError(f"The terminal panel exited with status {code}.")
    with host_lock(stack.root):
        recover(stack.root)
        command(active(stack.root), operator_parser().parse_args(args))
    return True


def delegate(stack: Stack, argv: list[str]) -> None:
    tty = sys.stdin.isatty() and sys.stdout.isatty()
    if argv:
        stack.run("exec", *([] if tty else ["-T"]), "web", "botctl", *argv)
        return
    if not tty:
        raise OperationError("An interactive SSH terminal is required. Try ssh -t.")
    while True:
        stack = active(stack.root)
        print(f"Mirana {stack.release} · {stack.origin}")
        selected = choose(
            "Server",
            [
                "Web panel setup",
                "Management console",
                "Container status",
                "Updates",
            ],
            exit_label="Exit",
        )
        if selected is None:
            return
        try:
            if selected == 0:
                web_setup_menu(stack)
                display = True
            elif selected == 1:
                terminal = (
                    ("python", "-m", "app.cli.terminal_ui") if stack.optimized else ("botctl",)
                )
                invocation = stack.arguments("exec", "-e", "MIRANA_HOST_PANEL=1", "web", *terminal)
                code = subprocess.run(invocation, env=stack.environment(), check=False).returncode
                display = code != 0 and host_menu(stack, code)
            elif selected == 3:
                updates_menu(stack)
                display = True
            else:
                display = host_menu(stack, 20)
        except KeyboardInterrupt:
            display = True
        except OperationError as error:
            print(f"Mirana: {error}", file=sys.stderr)
            display = True
        if display:
            input("0) Back to server menu [0]: ")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv[:1] == ["preflight"]:
            preflight(installer_parser().parse_args(argv[1:]))
            return 0
        if os.geteuid() != 0:
            raise OperationError("Run miranabot with sudo.")
        os.umask(0o077)
        if argv[:1] == ["apply"]:
            args = installer_parser().parse_args(argv[1:])
            if args.source is None:
                raise OperationError("Use the self-extracting Mirana bundle.")
            with host_lock(ROOT):
                recover(ROOT)
                apply_release(ROOT, args.source, args)
                origin = ROOT / "update-origin"
                if GIT_ORIGIN.fullmatch(args.git_origin) and not origin.is_file():
                    write(origin, (args.git_origin + "\n").encode("ascii"))
                update_status(active(ROOT), phase="unchecked")
            return 0
        if argv[:1] in (["--help"], ["-h"]):
            operator_parser().print_help()
            print("Run miranabot without arguments for the terminal panel.")
            print("Other commands: doctor, maintenance, admin, panel, payments, users, jobs.")
            return 0
        if argv[:1] == ["update"]:
            args = operator_parser().parse_args(argv)
            if confirm("Run this Mirana update bundle?"):
                checked(["bash", str(args.file.resolve(strict=True)), "--non-interactive"])
            return 0
        with host_lock(ROOT, blocking=bool(argv)):
            recover(ROOT)
            if argv[:1] == ["_recover"]:
                return 0
            stack = active(ROOT)
            if argv == ["_check_updates"]:
                refresh_updates(stack, from_timer=True)
                return 0
        if argv in (["updates"], ["web-setup"]):
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise OperationError("Open this menu in an interactive SSH terminal.")
            (updates_menu if argv[0] == "updates" else web_setup_menu)(stack)
        elif argv[:1] == ["logs"]:
            args = operator_parser().parse_args(argv)
            stack.run(
                "logs",
                "--tail",
                "100",
                *(["--follow"] if args.follow else []),
                *([stack.service_name(args.service)] if args.service else []),
            )
        elif (
            argv
            and argv[0]
            in {
                "status",
                "backup",
                "rollback",
                "restart",
                "domain",
                "restore",
                "export",
                "import",
                "config",
                "stop",
                "start",
            }
            or argv[:2] in (["admin", "enroll"], ["admin", "enrollment-code"])
        ):
            with host_lock(ROOT):
                recover(ROOT)
                command(active(ROOT), operator_parser().parse_args(argv))
        else:
            delegate(stack, argv)
    except KeyboardInterrupt:
        return 130
    except (OperationError, OSError, ValueError, KeyError, EOFError, tarfile.TarError) as error:
        message = str(error) if isinstance(error, OperationError) else type(error).__name__
        print(f"Mirana: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
