import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from app.main import create_app

WEB = Path(__file__).resolve().parents[1] / "web"


def main() -> int:
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if npm is None:
        raise SystemExit("Install Node.js and npm to generate the administrator API types.")
    with TemporaryDirectory() as directory:
        schema = Path(directory) / "admin-openapi.json"
        schema.write_text(json.dumps(create_app().openapi()), encoding="utf-8")
        return subprocess.run(
            [npm, "run", "generate:api", "--", str(schema), "-o", "src/api/schema.d.ts"],
            cwd=WEB,
            check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
