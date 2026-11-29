import ast
import hashlib
import io
import secrets
import shutil
import subprocess
import sys
import tarfile
from argparse import Namespace
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from deploy import host
from scripts import build_bundle

from app.cli import health
from app.cli.archive import seal, unseal
from app.core.errors import InvalidOperation
from app.services import release_updates


def test_health_probe_uses_the_process_readiness_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "ready"
    monkeypatch.delenv("MIRANA_READY_FILE", raising=False)
    assert health.main(["file"]) == 1
    monkeypatch.setenv("MIRANA_READY_FILE", str(marker))
    assert health.main(["file"]) == 1
    marker.touch()
    assert health.main(["file"]) == 0


def test_receipt_modules_defer_loading_vision_libraries() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys\n"
            "from app.payments import receipts\n"
            "from app.payments.verification import ocr\n"
            "assert 'cv2' not in sys.modules and 'numpy' not in sys.modules",
        ],
        check=True,
    )


def test_terminal_startup_defers_bot_and_admin_commands() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys\n"
            "from app.cli.terminal_ui import TerminalPanel\n"
            "assert TerminalPanel().current.title == 'Main menu'\n"
            "assert 'aiogram' not in sys.modules and 'app.cli.control' not in sys.modules\n"
            "assert 'app.services.checkout' not in sys.modules",
        ],
        check=True,
    )


def test_bundle_contains_web_and_migrations_without_local_data(tmp_path: Path) -> None:
    root = tmp_path / "source"
    for name in build_bundle.SOURCE_FILES:
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(build_bundle.ROOT / name, destination)
    for name in (
        "backend/app/main.py",
        "backend/app/.env",
        "backend/app/__pycache__/main.pyc",
        "backend/migrations/env.py",
        "web/src/main.tsx",
        "web/package.json",
        "backend/tests/test_private.py",
        "web/dist/index.html",
        "web/dist/assets/main.js",
        ".env",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    output = build_bundle.build(root, tmp_path / "dist", build_web=False)
    contents = output.read_bytes()
    header, payload = contents.split(b"# __MIRANA_ARCHIVE__\n", 1)
    assert hashlib.sha256(payload).hexdigest().encode() in header
    checksum = Path(f"{output}.sha256").read_bytes()
    assert checksum == f"{hashlib.sha256(contents).hexdigest()}  {output.name}\n".encode()
    assert build_bundle.build(root, output.parent, build_web=False).read_bytes() == contents
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        names = archive.getnames()
        assert "web/dist/assets/main.js" in names
        assert "web/src/main.tsx" not in names
        assert "web/package.json" not in names
        assert "backend/tests/test_private.py" not in names
        assert "backend/migrations/env.py" in names
        assert "deploy/install.sh" in names
        assert all(Path(name).name != ".env" and "__pycache__" not in name for name in names)
    ast.parse((root / "deploy/host.py").read_text(encoding="utf-8"), feature_version=(3, 10))


def test_transfer_requires_authentic_archive_before_releasing_plaintext() -> None:
    phrase = secrets.token_bytes(32)
    payload = secrets.token_bytes(1024 * 1024 + 5)
    archive = io.BytesIO()
    seal(io.BytesIO(payload), archive, phrase)
    encrypted = archive.getvalue()
    assert payload[:64] not in encrypted
    extracted = io.BytesIO()
    unseal(io.BytesIO(encrypted), extracted, phrase)
    assert extracted.getvalue() == payload
    output = io.BytesIO()
    for data, password in (
        (encrypted, secrets.token_bytes(32)),
        (encrypted[:-1], phrase),
        (encrypted[:-1] + bytes([encrypted[-1] ^ 1]), phrase),
    ):
        with pytest.raises(InvalidOperation):
            unseal(io.BytesIO(data), output, password)
        assert not output.getvalue()


def test_loopback_and_public_bindings_use_one_validated_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = host.new_env("test", "")
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.test:2375")
    monkeypatch.setenv("MIRANA_HTTP_MAPPING", "80:80")
    stack = host.Stack(tmp_path, "0.3.0", values)
    assert stack.environment()["MIRANA_HTTP_MAPPING"] == "127.0.0.1:8000:80"
    assert stack.environment()["MIRANA_HTTPS_MAPPING"] == "127.0.0.1:8443:443"
    assert stack.environment()["ADMIN_ORIGIN"] == "https://localhost:8443"
    assert stack.environment()["MIRANA_WEB_SOURCE"] == "web-build"
    compiled = stack.path / "web/dist/index.html"
    compiled.parent.mkdir(parents=True)
    compiled.write_text("<title>Mirana</title>", encoding="utf-8")
    assert stack.environment()["MIRANA_WEB_SOURCE"] == "web-prebuilt"
    assert "DOCKER_HOST" not in stack.environment()
    assert "--profile" in stack.arguments("up")
    public = host.Stack(tmp_path, "0.3.0", {**values, "MIRANA_DOMAIN": "example.test"})
    assert public.environment()["MIRANA_HTTPS_MAPPING"] == "443:443"
    assert public.webhook == "https://example.test/tg/webhook"
    assert "--profile" not in public.arguments("up")
    env = host.format_env(values).decode()
    assert host.parse_env(env) == values
    with pytest.raises(host.OperationError):
        host.parse_env(env + "DOCKER_HOST='tcp://example.test:2375'\n")
    with pytest.raises(host.OperationError):
        host.domain_name("example.test { reverse_proxy elsewhere }")


def test_status_explains_how_to_resume_unfinished_setup(tmp_path: Path) -> None:
    with pytest.raises(host.OperationError, match="Setup has not finished.*--setup"):
        host.active(tmp_path)


@pytest.mark.parametrize("local_ca", [False, True])
def test_custom_https_port_keeps_telegram_in_polling(tmp_path: Path, local_ca: bool) -> None:
    site = host.domain_settings("Panel.Example.Test", "9443", local_ca)
    values = {**host.new_env("test", ""), **site}
    stack = host.Stack(tmp_path, "0.5.7", values)
    template = stack.path / "deploy/Caddyfile.tmpl"
    template.parent.mkdir(parents=True)
    shutil.copyfile(build_bundle.ROOT / "deploy/Caddyfile.tmpl", template)
    (tmp_path / "state").mkdir()

    assert stack.origin == "https://panel.example.test:9443"
    assert stack.webhook == ""
    assert stack.public_ports == ({9443} if local_ca else {80, 9443})
    assert stack.environment()["MIRANA_HTTP_MAPPING"] == ("127.0.0.1::80" if local_ca else "80:80")
    assert stack.environment()["MIRANA_HTTPS_MAPPING"] == "9443:9443"
    assert stack.environment()["ADMIN_ORIGIN"] == stack.origin
    assert stack.environment()["TELEGRAM_MODE"] == "polling"
    assert host.parse_env(host.format_env(values).decode()) == values
    stack.render()
    config = (tmp_path / "state/Caddyfile").read_text(encoding="utf-8")
    assert stack.origin in config
    assert ("tls internal" in config) == local_ca
    assert ("disable_tlsalpn_challenge" in config) != local_ca


@pytest.mark.parametrize("value", ["0", "80", "65536", "9443:443", "8443\n"])
def test_domain_rejects_invalid_custom_ports(value: str) -> None:
    with pytest.raises(host.OperationError, match="port"):
        host.domain_settings("panel.example.test", value, False)


def test_domain_change_probes_only_new_public_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = host.Stack(tmp_path, "0.5.7", host.new_env("test", ""))
    site = host.domain_settings("panel.example.test", "8443", False)
    checked_ports = []

    def port_check(ports: set[int]) -> None:
        checked_ports.extend(ports)
        raise host.OperationError("Port conflict")

    monkeypatch.setattr(host, "check_dns", lambda _: None)
    monkeypatch.setattr(host, "check_public_ports", port_check)
    monkeypatch.setattr(host, "journal_snapshot", lambda *_: pytest.fail("Changed live services"))
    with pytest.raises(host.OperationError, match="Port conflict"):
        host.change_configuration(before, {**before.values, **site}, "domain")
    assert checked_ports == [80]


def test_polling_change_clears_previous_webhook_before_starting_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = host.domain_settings("panel.example.test", "9443", False)
    stack = host.Stack(tmp_path, "0.5.7", {**host.new_env("test", ""), **site})
    previous = "https://panel.example.test/tg/webhook"
    steps = []
    monkeypatch.setattr(host.Stack, "render", lambda _: None)
    monkeypatch.setattr(host.Stack, "internal", lambda _, *args: steps.append(args))
    monkeypatch.setattr(host.Stack, "run", lambda _, *args: steps.append(args[:1]))
    monkeypatch.setattr(host.Stack, "health", lambda _: steps.append(("health",)))
    stack.start(previous)
    assert steps == [("telegram", f"--previous={previous}"), ("up",), ("health",)]


def test_retry_reuses_images_and_update_reuses_unchanged_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = host.Stack(tmp_path, "0.5.7", host.new_env("test", ""))
    target = host.Stack(tmp_path, "0.5.8", before.values)
    for stack in (before, target):
        path = stack.path / "deploy/Dockerfile"
        path.parent.mkdir(parents=True)
        shutil.copyfile(build_bundle.ROOT / "deploy/Dockerfile", path)
    present = {"mirana-proxy:0.5.7"}
    builds = []
    tags = []

    def tag(arguments: list[str]) -> bytes:
        assert arguments[3:5] == ["image", "tag"]
        source, destination = arguments[-2:]
        tags.append((source, destination))
        present.add(destination)
        return b""

    def build(stack: host.Stack, *arguments: str) -> None:
        assert arguments == ("build", "web")
        builds.append(arguments)
        present.add(f"mirana-app:{stack.release}")

    monkeypatch.setattr(host, "image_exists", present.__contains__)
    monkeypatch.setattr(host, "checked", tag)
    monkeypatch.setattr(host.Stack, "run", build)
    target.build_images(before)
    target.build_images(before)
    assert builds == [("build", "web")]
    assert tags == [("mirana-proxy:0.5.7", "mirana-proxy:0.5.8")]


def test_setup_preserves_existing_database_without_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, source = tmp_path / "installed", tmp_path / "source"
    source.mkdir()
    (source / "VERSION").write_text("0.5.5\n", encoding="ascii")
    monkeypatch.setattr(host, "install_launcher", lambda _: None)
    monkeypatch.setattr(host, "checked", lambda *args, **kwargs: b"mirana_postgres\n")
    args = Namespace(domain=None, bot_token=None, non_interactive=True)

    with pytest.raises(host.OperationError, match="Restore the original"):
        host.apply_release(root, source, args)

    assert not (root / ".env").exists()
    assert not (root / "active").exists()


@pytest.mark.parametrize("failed_user", [None, "mirana", "mirana_maintenance"])
def test_setup_checks_database_passwords_before_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed_user: str | None
) -> None:
    commands: list[tuple[str, ...]] = []
    connections: list[str] = []
    stack = host.Stack(tmp_path, "0.5.5", host.new_env("test", ""))

    def run(_stack: host.Stack, *args: str) -> None:
        commands.append(args)

    def pg(_stack: host.Stack, shell: str, flag: str, command: str) -> None:
        assert (shell, flag) == ("sh", "-c")
        assert "-h postgres" in command
        user = command.split("-U ", 1)[1].split()[0]
        connections.append(user)
        if user == failed_user:
            raise host.OperationError("psql rejected the connection")

    monkeypatch.setattr(host.Stack, "run", run)
    monkeypatch.setattr(host.Stack, "pg", pg)
    if failed_user is None:
        stack.prepare_database()
    else:
        with pytest.raises(host.OperationError, match=f"sign in to PostgreSQL as {failed_user}"):
            stack.prepare_database()

    assert len(commands) == 1
    assert commands[0][0] == "up"
    assert commands[0][-1] == "postgres"
    assert connections == (
        ["mirana"] if failed_user == "mirana" else ["mirana", "mirana_maintenance"]
    )


def test_miranabot_launcher_follows_installed_legacy_wrapper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry, launcher = tmp_path / "botctl", tmp_path / "miranabot"
    source = tmp_path / "host.py"
    source.write_text("print('installed')\n", encoding="utf-8")
    monkeypatch.setattr(host, "ENTRY", entry)
    monkeypatch.setattr(host, "COMMAND_ENTRY", launcher)
    host.install_launcher(source)
    assert entry.read_bytes() == source.read_bytes()
    entry.write_text("print('rolled back')\n", encoding="utf-8")
    assert subprocess.check_output([sys.executable, str(launcher)], text=True) == "rolled back\n"


def test_broken_candidate_recovers_pre_update_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed, bundle = tmp_path / "installed", tmp_path / "bundle"
    for directory in ("releases", "history", "state"):
        (installed / directory).mkdir(parents=True)
    bundle.mkdir()
    (bundle / "VERSION").write_text("0.4.0\n", encoding="ascii")
    old = host.Stack(installed, "0.3.0", host.new_env("test", ""))
    host.save_env(old)
    host.mark_active(old)
    order = []

    def run(stack: host.Stack, *args: str, **_options: object) -> None:
        action = " ".join(args) if args[0] == "build" else args[0]
        order.append((stack.release, action))

    def start(stack: host.Stack, _previous: str = "") -> None:
        order.append((stack.release, "start"))
        if stack.release == "0.4.0":
            raise host.OperationError("Candidate readiness test failed.")

    def snapshot(stack: host.Stack, path: Path, _password: str) -> None:
        order.append((stack.release, "snapshot"))
        path.write_bytes(b"test")

    @contextmanager
    def unpack(
        stack: host.Stack, path: Path, _password: str
    ) -> Iterator[tuple[Path, dict[str, str], str]]:
        assert path.is_file()
        yield path, old.values, stack.release

    monkeypatch.setattr(host.Stack, "run", run)
    monkeypatch.setattr(
        host.Stack, "prepare_database", lambda stack: order.append((stack.release, "database"))
    )
    monkeypatch.setattr(host.Stack, "start", start)
    monkeypatch.setattr(
        host.Stack, "migrate", lambda stack: order.append((stack.release, "migrate"))
    )
    monkeypatch.setattr(
        host.Stack, "audit", lambda stack, action: order.append((stack.release, action))
    )
    monkeypatch.setattr(host, "install_entry", lambda _: None)
    monkeypatch.setattr(host, "update_inbox", lambda _: None)
    monkeypatch.setattr(host, "snapshot", snapshot)
    monkeypatch.setattr(host, "unpack", unpack)
    monkeypatch.setattr(host, "replace_database", lambda s, _: order.append((s.release, "restore")))
    args = Namespace(domain=None, bot_token=None, non_interactive=True)
    with pytest.raises(host.OperationError, match="Candidate readiness"):
        host.apply_release(installed, bundle, args)
    assert order[:3] == [
        ("0.3.0", "database"),
        ("0.4.0", "build web"),
        ("0.4.0", "build caddy"),
    ]
    assert order.index(("0.3.0", "snapshot")) < order.index(("0.4.0", "migrate"))
    assert order[-3:] == [("0.3.0", "restore"), ("0.3.0", "start"), ("0.3.0", "rollback")]
    assert host.active(installed) == old
    assert not (installed / "pending.json").exists()


@pytest.mark.parametrize(("version", "legacy"), [("0.5.3", True), ("0.5.4", False)])
def test_host_can_stop_both_container_layouts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, legacy: bool
) -> None:
    stack = host.Stack(tmp_path, version, host.new_env("test", ""))
    commands: list[list[str]] = []
    monkeypatch.setattr(host, "checked", lambda args, **options: commands.append(args) or b"")
    stack.stop_app()
    assert ("--profile" in commands[0]) is legacy
    assert ("bot" in commands[0]) is legacy
    assert stack.service_name("bot") == ("bot" if legacy else "web")


def test_host_web_access_opens_without_loading_container_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stack = host.Stack(tmp_path, "0.5.4", host.new_env("test", ""))
    tty = SimpleNamespace(isatty=lambda: True)
    monkeypatch.setattr(host, "sys", SimpleNamespace(stdin=tty, stdout=tty))
    monkeypatch.setattr(host, "active", lambda _: stack)
    monkeypatch.setattr(host.subprocess, "run", lambda *args, **kw: pytest.fail("Opened Docker"))
    monkeypatch.setenv("SSH_CONNECTION", "192.0.2.5 48709 93.184.216.34 2205")
    monkeypatch.setenv("SUDO_USER", "operator")
    answers = iter(("1", "1", "0", "0"))
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    host.delegate(stack, [])
    output = capsys.readouterr().out
    assert "https://localhost:8443" in output
    assert "ssh -p 2205 -N -L 8443:127.0.0.1:8443 operator@93.184.216.34" in output


def test_updates_select_the_latest_stable_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    origin = "git@github.com:owner/mirana.git"
    (tmp_path / "update-origin").write_text(origin, encoding="ascii")
    stack = host.Stack(tmp_path, "0.5.6", host.new_env("test", ""))
    refs = [("a", "v0.5.7"), ("b", "v0.5.10"), ("c", "v1.0.0-rc1"), ("d", "v99.00.1")]

    def git(*args: str) -> bytes:
        assert args == ("ls-remote", "--refs", "--tags", "--", origin)
        return "".join(f"{digit * 40}\trefs/tags/{ref}\n" for digit, ref in refs).encode("ascii")

    monkeypatch.setattr(host, "git_update", git)
    assert host.latest_release(stack) == ("v0.5.10", "b" * 40)


def test_timer_rejects_a_changed_tag_without_installing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = host.Stack(tmp_path, "0.5.6", host.new_env("test", ""))
    (tmp_path / "state").mkdir()
    (tmp_path / "telegram-updates").touch()
    monkeypatch.setattr(host, "active", lambda _: stack)
    monkeypatch.setattr(host, "queued_release", lambda _: ("v0.5.7", "a" * 40))
    monkeypatch.setattr(host, "latest_release", lambda _: ("v0.5.7", "b" * 40))
    monkeypatch.setattr(
        host, "install_git_release", lambda *args: pytest.fail("Installed moved tag")
    )
    with pytest.raises(host.OperationError, match="release changed"):
        host.refresh_updates(stack, from_timer=True)
    assert host.read_json(tmp_path / "state/update.json")["phase"] == "failed"


def test_git_update_rejects_mismatched_clone_before_executing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = host.Stack(tmp_path, "0.5.6", host.new_env("test", ""))
    monkeypatch.setattr(host, "update_origin", lambda _: "git@github.com:owner/mirana.git")
    monkeypatch.setattr(host, "preflight", lambda _: None)
    commands = []

    def git(*args: str) -> bytes:
        commands.append(args)
        return b"" if args[0] == "clone" else b"b" * 40

    monkeypatch.setattr(host, "git_update", git)
    monkeypatch.setattr(host, "apply_release", lambda *args: pytest.fail("Installed altered tag"))
    with pytest.raises(host.OperationError, match="release changed"):
        host.install_git_release(stack, ("v0.5.7", "a" * 40))
    assert len(commands) == 2


def test_timer_ignores_a_duplicate_request_after_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = host.Stack(tmp_path, "0.5.7", host.new_env("test", ""))
    (tmp_path / "state").mkdir()
    (tmp_path / "telegram-updates").touch()
    host.update_status(stack)
    monkeypatch.setattr(host, "queued_release", lambda _: ("v0.5.7", "a" * 40))
    monkeypatch.setattr(host, "latest_release", lambda _: pytest.fail("Refreshed an installed tag"))

    host.refresh_updates(stack, from_timer=True)

    assert host.read_json(tmp_path / "state/update.json")["phase"] == "ready"


@pytest.mark.asyncio
async def test_update_bridge_is_opt_in_and_does_not_replace_a_pending_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack = host.Stack(tmp_path, "0.5.6", host.new_env("test", ""))
    (tmp_path / "state").mkdir()
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(release_updates, "STATUS", tmp_path / "state/update.json")
    monkeypatch.setattr(release_updates, "INBOX", inbox)
    candidate = ("v0.5.7", "a" * 40)
    host.update_status(stack, candidate)
    with pytest.raises(InvalidOperation):
        await release_updates.request(*candidate)
    (tmp_path / "telegram-updates").touch()
    host.update_status(stack, candidate)
    with pytest.raises(InvalidOperation):
        await release_updates.request(candidate[0], "b" * 40)
    await release_updates.request(*candidate)
    status = await release_updates.status()
    assert status is not None and status.phase == "queued"
    with pytest.raises(InvalidOperation):
        await release_updates.request(*candidate)
    assert (inbox / "request").read_text(encoding="ascii") == " ".join(candidate) + "\n"
