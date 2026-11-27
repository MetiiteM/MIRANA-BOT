"""Build the Windows- or Linux-generated Mirana self-extracting installer."""

import argparse
import gzip
import hashlib
import re
import shutil
import subprocess
import tarfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
VERSION_FORMAT = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
SOURCE_FILES = (
    ".dockerignore",
    ".env.example",
    "VERSION",
    "alembic.ini",
    "pyproject.toml",
    "README.md",
    "docs/DEVELOPMENT.md",
    "docs/RUNBOOK.md",
    "deploy/Caddyfile.tmpl",
    "deploy/Dockerfile",
    "deploy/docker-compose.yml",
    "deploy/host.py",
    "deploy/init-db.sql",
    "deploy/install.sh",
    "web/index.html",
    "web/package.json",
    "web/package-lock.json",
    "web/tsconfig.json",
    "web/vite.config.ts",
)
SOURCE_TREES = ("backend/app", "backend/migrations", "web/src", "web/dist")


def bundle_files(root: Path) -> Iterator[Path]:
    for name in SOURCE_FILES:
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing regular bundle input: {name}")
        yield path
    for name in SOURCE_TREES:
        directory = root / name
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"Missing bundle directory: {name}")
        for path in sorted(directory.rglob("*")):
            parts = path.relative_to(directory).parts
            if any(part.startswith(".") or part == "__pycache__" for part in parts):
                continue
            if path.is_symlink():
                raise ValueError(f"Unexpected link in bundle input: {path.relative_to(root)}")
            if path.is_file() and path.suffix not in {".pyc", ".pyo"}:
                yield path


def write_archive(root: Path, archive: Path) -> str:
    with (
        archive.open("wb") as output,
        gzip.GzipFile(filename="", fileobj=output, mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w|", format=tarfile.PAX_FORMAT) as tar,
    ):
        for path in bundle_files(root):
            name = PurePosixPath(*path.relative_to(root).parts).as_posix()
            info = tarfile.TarInfo(name=name)
            info.mode = 0o644
            info.size = path.stat().st_size
            with path.open("rb") as source:
                tar.addfile(info, source)
    with archive.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def build(root: Path, output_dir: Path, *, build_web: bool = True) -> Path:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not VERSION_FORMAT.fullmatch(version):
        raise ValueError("VERSION must contain a numeric major.minor.patch version.")
    if build_web:
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if npm is None:
            raise ValueError("Install npm to build the panel.")
        subprocess.run([npm, "run", "build"], cwd=root / "web", check=True)
    if not (root / "web/dist/index.html").is_file():
        raise ValueError("The built web panel is missing web/dist/index.html.")
    output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / f"mirana-{version}.run"
    with TemporaryDirectory(dir=output_dir) as temp:
        staging = Path(temp)
        archive = staging / "source.tar.gz"
        digest = write_archive(root, archive)
        header = (root / "deploy/install.sh").read_text(encoding="utf-8")
        if header.count("@ARCHIVE_SHA256@") != 1 or not header.endswith("# __MIRANA_ARCHIVE__\n"):
            raise ValueError("The installer is missing its archive placeholder.")
        bundled = staging / destination.name
        with bundled.open("wb") as output, archive.open("rb") as source:
            output.write(header.replace("@ARCHIVE_SHA256@", digest).encode("utf-8"))
            shutil.copyfileobj(source, output)
        with bundled.open("rb") as source:
            checksum = hashlib.file_digest(source, "sha256").hexdigest()
        checksum_file = staging / f"{destination.name}.sha256"
        checksum_file.write_text(
            f"{checksum}  {destination.name}\n", encoding="ascii", newline="\n"
        )
        bundled.chmod(0o755)
        bundled.replace(destination)
        checksum_file.replace(output_dir / checksum_file.name)
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--skip-web-build", action="store_true", help="Use the existing web/dist.")
    options = parser.parse_args()
    try:
        print(build(ROOT, options.output.resolve(), build_web=not options.skip_web_build))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Bundle build failed: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
