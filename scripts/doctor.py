import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.doctor import run_doctor  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run_doctor())
