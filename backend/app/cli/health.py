"""Container probes that use only the standard library."""

import sys
from collections.abc import Sequence
from http.client import HTTPConnection, HTTPException

from app.core.readiness import ready_path


def probe_web() -> bool:
    connection = HTTPConnection("127.0.0.1", 8000, timeout=3)
    try:
        connection.request("GET", "/readyz")
        with connection.getresponse() as response:
            return response.status == 200
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def main(args: Sequence[str]) -> int:
    if args == ["web"]:
        return int(not probe_web())
    if args == ["file"]:
        ready = ready_path()
        return int(ready is None or not ready.is_file())
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
