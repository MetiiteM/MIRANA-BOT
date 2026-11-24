import asyncio
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def run_tool(executable: str, args: Sequence[str]) -> str | None:
    try:
        result = subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=8,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def check_executable(
    name: str, command: str, hint: str, *, search_dir: Path | None = None
) -> Check:
    executable = shutil.which(command, path=str(search_dir) if search_dir else None)
    version = run_tool(executable, ["--version"]) if executable else None
    return Check(name, bool(version), version.splitlines()[0] if version else hint)


def check_node() -> Check:
    executable = shutil.which("node")
    version = (
        run_tool(
            executable,
            [
                "-p",
                "process.release.lts && Number(process.versions.node.split('.')[0]) >= 22 "
                "? process.version : ''",
            ],
        )
        if executable
        else None
    )
    return Check("Node.js LTS", bool(version), version or "Install Node.js 22 LTS or newer.")


def check_tesseract(configured_path: Path | None) -> Check:
    executable = str(configured_path) if configured_path else shutil.which("tesseract")
    languages = run_tool(executable, ["--list-langs"]) if executable else None
    if languages is None:
        return Check("Tesseract fas", False, "Install Tesseract OCR or set TESSERACT_PATH.")
    if "fas" not in languages.splitlines():
        return Check(
            "Tesseract fas", False, "Install fas.traineddata in Tesseract's tessdata directory."
        )
    return Check("Tesseract fas", True, "Persian language data is present.")


def check_runtime() -> list[Check]:
    try:
        from pydantic import ValidationError

        from app.core.config import Settings
        from app.core.db import create_engine, database_is_ready
        from app.core.telegram import check_telegram
    except ModuleNotFoundError:
        return [
            check_executable(
                "PostgreSQL", "psql", "Install PostgreSQL and add its bin folder to PATH."
            ),
            check_tesseract(None),
            Check("Runtime", False, 'Install project dependencies with pip install -e ".[dev]".'),
        ]

    try:
        settings = Settings()
    except ValidationError:
        return [Check("Configuration", False, "Correct the invalid environment settings in .env.")]

    checks = [
        check_executable(
            "PostgreSQL",
            "psql",
            "Install PostgreSQL or set POSTGRES_BIN_DIR.",
            search_dir=settings.postgres_bin_dir,
        ),
        check_tesseract(settings.tesseract_path),
    ]

    async def check_connections() -> list[Check]:
        connections: list[Check] = []
        if settings.database_url is not None:
            engine = create_engine(settings, pooled=False)
            try:
                ok = await database_is_ready(engine)
            finally:
                await engine.dispose()
            connections.append(
                Check(
                    "Database connection",
                    ok,
                    "SELECT 1 succeeded." if ok else "Check DATABASE_URL and start PostgreSQL.",
                )
            )
        telegram = await check_telegram(settings)
        connections.append(Check("Telegram", telegram.ok, telegram.detail))
        return connections

    return [*checks, *asyncio.run(check_connections())]


def run_doctor() -> int:
    checks = [
        Check("Python", sys.version_info >= (3, 12), f"{sys.version.split()[0]} (requires 3.12+)."),
        check_node(),
        check_executable("Git", "git", "Install Git and add it to PATH."),
        *check_runtime(),
    ]
    for check in checks:
        status = "OK" if check.ok else "FAIL"
        print(f"[{status}] {check.name} - {check.detail}")
    return int(not all(check.ok for check in checks))
