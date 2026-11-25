import argparse
import asyncio
import getpass
from pathlib import Path

from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.services.backups import restore


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Restore a verified backup to a separate PostgreSQL database."
    )
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    target = SecretStr(getpass.getpass("Separate restore database URL: "))
    if input("Restore into the supplied database? 1 yes / 2 no [2]: ").strip() != "1":
        return 0
    try:
        asyncio.run(restore(Settings(), args.archive, target))
    except (AppError, OSError, ValueError) as error:
        print(str(error) if isinstance(error, AppError) else "Unable to restore this archive.")
        return 1
    print("Backup restored successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
