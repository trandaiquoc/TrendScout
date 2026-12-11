"""Explicit, read-only SQLite to private-file operational-state migration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.storage.local_state_migration import migrate_local_sqlite_state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True,
                        help="legacy state.sqlite path; opened read-only")
    parser.add_argument("--destination", type=Path, required=True,
                        help="private file-state directory")
    args = parser.parse_args()
    result = migrate_local_sqlite_state(args.source, args.destination)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
