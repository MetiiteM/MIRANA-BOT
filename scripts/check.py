import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run(label: str, command: list[str], *, cwd: Path = ROOT) -> bool:
    print(f"\n{label}", flush=True)
    try:
        return subprocess.run(command, cwd=cwd, check=False).returncode == 0
    except OSError:
        print(f"Unable to start {command[0]}.", file=sys.stderr)
        return False


def audit_python(python: str) -> bool:
    with TemporaryDirectory() as directory:
        requirements = Path(directory) / "installed.txt"
        with requirements.open("w", encoding="utf-8") as target:
            result = subprocess.run(
                [
                    python,
                    "-m",
                    "pip",
                    "list",
                    "--local",
                    "--exclude",
                    "mirana-bot",
                    "--format=freeze",
                ],
                cwd=ROOT,
                stdout=target,
                check=False,
            )
        if result.returncode != 0:
            return False
        return run(
            "Python dependency audit",
            [
                python,
                "-m",
                "pip_audit",
                "--strict",
                "--no-deps",
                "--disable-pip",
                "-r",
                str(requirements),
            ],
        )


def main() -> int:
    python = sys.executable
    results = [
        run("Ruff lint", [python, "-m", "ruff", "check", "."]),
        run("Ruff format", [python, "-m", "ruff", "format", "--check", "."]),
        run("Mypy", [python, "-m", "mypy"]),
        run("Pytest", [python, "-m", "pytest"]),
        audit_python(python),
    ]
    web = ROOT / "web"
    if (web / "package.json").is_file():
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if npm is None:
            print("Install npm to run the frontend checks.", file=sys.stderr)
            results.append(False)
        else:
            results.extend(
                [
                    run("Frontend lint", [npm, "run", "lint"], cwd=web),
                    run("Frontend tests", [npm, "run", "test"], cwd=web),
                    run("Frontend dependency audit", [npm, "audit"], cwd=web),
                ]
            )
    else:
        print("\nFrontend checks are pending a web/package.json.")
    return int(not all(results))


if __name__ == "__main__":
    raise SystemExit(main())
