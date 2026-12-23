"""Explicit owner-run retention: delete source rows and derived memory atomically."""

MIN_DAYS = 1
MAX_DAYS = 3650
MAX_BATCH = 500

# Run before rollout with chat writers stopped. Unknown legacy and orphan cache
# rows are removed together; original encrypted conversations are never selected.
LEGACY = """
    SELECT thread_id FROM checkpoints
    WHERE metadata->'privacy_version' IS DISTINCT FROM '1'::jsonb
    UNION
    SELECT b.thread_id FROM checkpoint_blobs b
    WHERE NOT EXISTS (SELECT 1 FROM checkpoints c WHERE c.thread_id = b.thread_id)
    UNION
    SELECT w.thread_id FROM checkpoint_writes w
    WHERE NOT EXISTS (SELECT 1 FROM checkpoints c WHERE c.thread_id = w.thread_id)
    ORDER BY thread_id LIMIT %s
"""

# Protect active turns and lock only the chosen conversations. The request budget
# is at most 60 seconds; the ten-minute grace also covers stale pending attempts.

ELIGIBLE = """
    SELECT c.id::text AS id FROM conversations c
    WHERE c.last_turn_at < clock_timestamp() - make_interval(days => %s)
      AND NOT EXISTS (
          SELECT 1 FROM conversation_turns t
          WHERE t.conversation_id = c.id AND t.status = 'pending'
            AND t.updated_at >= clock_timestamp() - interval '10 minutes'
      )
    ORDER BY c.last_turn_at, c.id LIMIT %s
"""


def prune_batch(connection, days, apply=False, limit=MAX_BATCH):
    if (
        not isinstance(days, int)
        or isinstance(days, bool)
        or not MIN_DAYS <= days <= MAX_DAYS
        or not isinstance(limit, int)
        or isinstance(limit, bool)
        or not isinstance(apply, bool)
        or not 1 <= limit <= MAX_BATCH
    ):
        raise ValueError("Invalid retention limits")
    with connection.transaction():
        suffix = " FOR UPDATE OF c SKIP LOCKED" if apply else ""
        rows = connection.execute(ELIGIBLE + suffix, (days, limit)).fetchall()
        ids = [row["id"] for row in rows]
        if not apply or not ids:
            return len(ids)
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            connection.execute(f"DELETE FROM {table} WHERE thread_id = ANY(%s)", (ids,))
        # conversation_turns are removed by the existing ON DELETE CASCADE.
        connection.execute(
            "DELETE FROM conversations WHERE id = ANY(%s::uuid[])", (ids,)
        )
    return len(ids)


def prune_legacy_batch(connection, apply=False):
    if not isinstance(apply, bool):
        raise TypeError("Invalid cleanup mode")
    with connection.transaction():
        rows = connection.execute(LEGACY, (MAX_BATCH,)).fetchall()
        ids = [row["thread_id"] for row in rows]
        if apply and ids:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                connection.execute(
                    f"DELETE FROM {table} WHERE thread_id = ANY(%s)", (ids,)
                )
    return len(ids)
