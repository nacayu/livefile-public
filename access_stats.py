"""Read-only administrator access statistics.

``summarize(db_path)`` reports who reached which document, based on the
``access_log`` event table and the ``documents``/``aliases`` catalogue tables
defined in ``server.py``.  It opens the database read-only and never writes.

Definitions that callers must not confuse:

* ``event_count`` (per user and in totals) is the number of ``access_log``
  rows.  One page view can emit several rows (the document read plus asset,
  thumbnail and other asset-style reads), so it is an event count, not a page
  view count.
* ``open_count`` comes from ``documents.open_count``, the counter maintained by
  ``lifecycle.record_open``.  Asset requests never contribute to it, so it is
  the page-open count and is independent of ``access_log``.

Actor identifiers are stored in a few shapes: ``admin:<email>`` for admin
sessions and ``<email> (via <token>)`` for token-based reads.  Both are
normalised to the bare email while preserving the email's original case.
Nothing is inferred about account names.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

LIMIT = 100

_VIA_SUFFIX = re.compile(r"\s*\(via\s+[^)]*\)\s*$", re.IGNORECASE)
_ADMIN_PREFIX = "admin:"


def normalize_actor(actor: str) -> str:
    """Return the bare email for an ``access_log.actor`` value.

    Strips the ``admin:`` prefix and a trailing `` (via ...)`` suffix.  The
    email's original case is preserved; ordering is handled by the caller.
    """
    value = (actor or "").strip()
    if value.startswith(_ADMIN_PREFIX):
        value = value[len(_ADMIN_PREFIX):].strip()
    value = _VIA_SUFFIX.sub("", value).strip()
    return value


def _empty() -> dict:
    return {
        "users": [],
        "documents": [],
        "totals": {
            "user_count": 0,
            "document_count": 0,
            "event_count": 0,
            "open_count": 0,
        },
    }


def _connect_readonly(db_path):
    """Open ``db_path`` read-only, or return None when it does not exist."""
    path = Path(db_path).expanduser()
    if not path.exists():
        return None
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _tables(connection) -> set[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row["name"] for row in rows}


def summarize(db_path) -> dict:
    """Summarise access_log and documents for the admin page.

    Returns ``{'users': [...], 'documents': [...], 'totals': {...}}``.
    ``users`` and ``documents`` are capped at ``LIMIT`` (100) each after
    sorting by ``last_access`` descending and a stable secondary key;
    ``totals`` counts the full data set, not the truncated lists.  An empty or
    missing database returns empty lists and zero totals without writing.
    """
    connection = _connect_readonly(db_path)
    if connection is None:
        return _empty()
    try:
        tables = _tables(connection)
        if "access_log" not in tables or "documents" not in tables:
            return _empty()

        users: dict[str, dict] = {}
        documents: dict[str, dict] = {}
        event_count = 0

        for row in connection.execute(
            "SELECT document_id, actor, created_at FROM access_log"
        ):
            actor = normalize_actor(row["actor"])
            document_id = row["document_id"]
            created_at = row["created_at"]
            event_count += 1

            user = users.get(actor)
            if user is None:
                user = users[actor] = {
                    "actor": actor,
                    "document_ids": set(),
                    "event_count": 0,
                    "last_access": None,
                }
            user["document_ids"].add(document_id)
            user["event_count"] += 1
            if created_at and (user["last_access"] is None or created_at > user["last_access"]):
                user["last_access"] = created_at

            document = documents.get(document_id)
            if document is None:
                document = documents[document_id] = {
                    "actors": set(),
                    "last_access": None,
                }
            document["actors"].add(actor)
            if created_at and (document["last_access"] is None or created_at > document["last_access"]):
                document["last_access"] = created_at

        alias_titles = {
            row["document_id"]: row["title"]
            for row in connection.execute(
                "SELECT document_id, MIN(title) AS title FROM aliases GROUP BY document_id"
            )
        }

        document_rows = []
        open_count_total = 0
        for row in connection.execute(
            "SELECT id, name, open_count FROM documents"
        ):
            document_id = row["id"]
            open_count = row["open_count"] or 0
            open_count_total += open_count
            access = documents.get(document_id)
            document_rows.append({
                "document_id": document_id,
                "name": row["name"],
                "title": alias_titles.get(document_id) or row["name"],
                "user_count": len(access["actors"]) if access else 0,
                "open_count": open_count,
                "last_access": access["last_access"] if access else None,
            })

        user_rows = [
            {
                "actor": user["actor"],
                "document_count": len(user["document_ids"]),
                "event_count": user["event_count"],
                "last_access": user["last_access"],
            }
            for user in users.values()
        ]

        user_rows.sort(key=lambda item: item["actor"])
        user_rows.sort(key=lambda item: item["last_access"] or "", reverse=True)
        document_rows.sort(key=lambda item: item["document_id"])
        document_rows.sort(key=lambda item: item["title"] or "")
        document_rows.sort(key=lambda item: item["last_access"] or "", reverse=True)

        return {
            "users": user_rows[:LIMIT],
            "documents": document_rows[:LIMIT],
            "totals": {
                "user_count": len(users),
                "document_count": len(document_rows),
                "event_count": event_count,
                "open_count": open_count_total,
            },
        }
    except sqlite3.Error:
        return _empty()
    finally:
        connection.close()


__all__ = ["LIMIT", "normalize_actor", "summarize"]
