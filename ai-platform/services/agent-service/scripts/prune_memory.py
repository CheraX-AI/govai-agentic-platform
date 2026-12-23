"""Preview source retention or legacy derived-memory cleanup; --apply deletes."""

import argparse
import os
import sys
from pathlib import Path

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

import psycopg
from psycopg.rows import dict_row

from app.conversations.retention import (
    MAX_DAYS,
    MIN_DAYS,
    prune_batch,
    prune_legacy_batch,
)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--days", type=int)
    mode.add_argument("--legacy-checkpoints", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(arguments)
    if args.days is not None and not MIN_DAYS <= args.days <= MAX_DAYS:
        parser.error("--days must be between 1 and 3650")
    owner_url = os.environ.get("AGENT_MEMORY_OWNER_DATABASE_URL")
    if not owner_url:
        print("Set AGENT_MEMORY_OWNER_DATABASE_URL in the owner job environment.")
        return 2
    try:
        with psycopg.connect(
            owner_url, connect_timeout=5, autocommit=True, row_factory=dict_row
        ) as connection:
            if args.legacy_checkpoints:
                count = prune_legacy_batch(connection, apply=args.apply)
            else:
                count = prune_batch(connection, args.days, apply=args.apply)
    except (psycopg.Error, OSError):
        # Database errors can contain connection details; report no exception text.
        print(
            "Retention operation failed; verify owner permissions and database availability."
        )
        return 1
    action = "Deleted" if args.apply else "Eligible in this batch (dry run):"
    kind = "derived-memory threads" if args.legacy_checkpoints else "conversations"
    print(f"{action} {count} {kind}. Batch limit: 500.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
