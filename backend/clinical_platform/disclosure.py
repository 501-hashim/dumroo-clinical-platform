"""Prevent small intersections and differences across released patient sets."""

from collections import defaultdict
from contextvars import ContextVar
from uuid import uuid4

from .db import connect
from .privacy import secret, token


BLOCK_REASON = ContextVar("disclosure_block_reason", default=None)

def allowed(dataset, groups):
    """Split prior anonymous partitions only when every resulting cell is safe.

    The caller passes internal pseudonyms, never a model's proposed identifiers.
    All groups in one response are assessed together, including denominators.
    """
    BLOCK_REASON.set(None)
    if not groups or any(len(group) < 10 for group in groups):
        BLOCK_REASON.set("small_group")
        return False
    key = secret()
    memberships = defaultdict(int)
    for bit, group in enumerate(groups):
        for pid in group:
            memberships[token(key, "disclosure", pid)] |= 1 << bit
    with connect() as audit:
        audit.execute("SET LOCAL lock_timeout = '5s'")
        family = audit.execute(
            "SELECT family FROM datasets WHERE id=%s", (dataset,)
        ).fetchone()[0]
        audit.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))", ("release:" + family,)
        )
        prior = dict(
            audit.execute(
                "SELECT member_key,bucket FROM disclosure_partitions WHERE family=%s",
                (family,),
            ).fetchall()
        )
        cells = defaultdict(list)
        for member in prior.keys() | memberships.keys():
            cells[prior.get(member), memberships.get(member, 0)].append(member)
        if any(len(cell) < 10 for cell in cells.values()):
            BLOCK_REASON.set("release_history")
            return False
        # Keep one existing label per old bucket. Only persist splits or new members.
        kept = set()
        changes = []
        for (bucket, _), members in cells.items():
            if bucket is not None and bucket not in kept:
                kept.add(bucket)
                continue
            label = uuid4()
            changes.append((family, members, label))
        with audit.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO disclosure_partitions(family,member_key,bucket)
                SELECT %s,unnest(%s::text[]),%s
                ON CONFLICT (family,member_key) DO UPDATE SET bucket=excluded.bucket
            """,
                changes,
            )
    return True
