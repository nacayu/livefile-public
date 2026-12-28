"""Per-document retention: open tracking, countdown, staging and restore.

A document is shown in the catalogue while ``archived_at`` is NULL.  Opening
the reader updates ``last_opened_at``.  When the configured number of days
passes without an open, the document moves to staging; its aliases and tags
are not touched, so the staging view keeps the same project/category/tags.

Manual archive/restore and per-document day counts are available through
``lf lifecycle``.  The catalogue sweeps lazily on each request, so expired
documents disappear even without a cron job.  ``lf lifecycle sweep-missing``
is the separate, cron-driven sweep that stages documents whose source file
has stayed unreachable for ``MISSING_GRACE_HOURS``.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timedelta, timezone

DEFAULT_DAYS = 20
MAX_DAYS = 3650
MISSING_GRACE_HOURS = 24


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value):
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def base_opened(document):
    return parse_ts(document["last_opened_at"]) or parse_ts(document["registered_at"])


def due_at(document):
    base = base_opened(document)
    if not base:
        return None
    days = int(document["expiry_days"] if document["expiry_days"] is not None else DEFAULT_DAYS)
    if days <= 0:
        return None
    return base + timedelta(days=days)


def remaining_days(document, now=None) -> int | None:
    due = due_at(document)
    if not due:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0, math.ceil((due - now).total_seconds() / 86400))


def touch(db, document_id: str) -> None:
    db.execute(
        "UPDATE documents SET last_opened_at=?, open_count=open_count+1 WHERE id=?",
        (now_iso(), document_id),
    )


def archive(db, document_id: str, reason: str = "manual") -> bool:
    cursor = db.execute(
        "UPDATE documents SET archived_at=?, archive_reason=?, lifecycle_state='staged' "
        "WHERE id=? AND archived_at IS NULL",
        (now_iso(), reason, document_id),
    )
    return cursor.rowcount > 0


def restore(db, document_id: str) -> bool:
    cursor = db.execute(
        "UPDATE documents SET archived_at=NULL, archive_reason=NULL, lifecycle_state='active', "
        "last_opened_at=? WHERE id=? AND archived_at IS NOT NULL",
        (now_iso(), document_id),
    )
    return cursor.rowcount > 0


def restore_all(db) -> int:
    cursor = db.execute(
        "UPDATE documents SET archived_at=NULL, archive_reason=NULL, lifecycle_state='active', "
        "last_opened_at=? WHERE archived_at IS NOT NULL",
        (now_iso(),),
    )
    return cursor.rowcount


def _valid_days(days) -> int:
    days = int(days)
    if days < 1 or days > MAX_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_DAYS}")
    return days


def set_days(db, document_id: str, days: int) -> bool:
    days = _valid_days(days)
    cursor = db.execute("UPDATE documents SET expiry_days=? WHERE id=?", (days, document_id))
    return cursor.rowcount > 0


def renew(db, document_id: str, days=None) -> bool:
    """Reset the retention clock of an active document.

    Only documents with ``archived_at`` NULL are renewed.  ``days=None`` keeps
    the current ``expiry_days``; a number changes it after the same 1..MAX_DAYS
    check used by :func:`set_days`.  Staged or unknown documents are left
    untouched and yield ``False``.
    """
    if days is None:
        cursor = db.execute(
            "UPDATE documents SET last_opened_at=? WHERE id=? AND archived_at IS NULL",
            (now_iso(), document_id),
        )
    else:
        days = _valid_days(days)
        cursor = db.execute(
            "UPDATE documents SET last_opened_at=?, expiry_days=? "
            "WHERE id=? AND archived_at IS NULL",
            (now_iso(), days, document_id),
        )
    return cursor.rowcount > 0


def archive_expired(db, now=None) -> list[tuple[str, str, int]]:
    now = now or datetime.now(timezone.utc)
    expired: list[tuple[str, str, int]] = []
    rows = db.execute(
        "SELECT id, name, registered_at, last_opened_at, expiry_days "
        "FROM documents WHERE archived_at IS NULL"
    ).fetchall()
    for row in rows:
        due = due_at(row)
        if due is None or now < due:
            continue
        db.execute(
            "UPDATE documents SET archived_at=?, archive_reason='expired', lifecycle_state='staged' "
            "WHERE id=? AND archived_at IS NULL",
            (now_iso(), row["id"]),
        )
        expired.append((row["id"], row["name"], max(0, (now - due).days)))
    return expired


def counts(db) -> dict:
    now = datetime.now(timezone.utc)
    active = staged = soon = 0
    for row in db.execute(
        "SELECT registered_at, last_opened_at, expiry_days, archived_at FROM documents"
    ):
        if row["archived_at"]:
            staged += 1
            continue
        active += 1
        remaining = remaining_days(row, now)
        if remaining is not None and remaining <= 7:
            soon += 1
    return {"active": active, "staged": staged, "expiring_7d": soon}


def status(db) -> list[str]:
    lines = []
    for row in db.execute(
        "SELECT id, name, registered_at, last_opened_at, expiry_days "
        "FROM documents WHERE archived_at IS NULL ORDER BY name"
    ):
        remaining = remaining_days(row)
        base = row["last_opened_at"] or row["registered_at"] or "-"
        lines.append(f"active\t{remaining}\t{base}\t{row['name']}\t{row['id']}")
    for row in db.execute(
        "SELECT id, name, archived_at, archive_reason FROM documents "
        "WHERE archived_at IS NOT NULL ORDER BY archived_at DESC"
    ):
        lines.append(
            f"staged\t{row['archived_at']}\t{row['archive_reason']}\t{row['name']}\t{row['id']}"
        )
    return lines


def source_status(path) -> str:
    """Whether the reader can still read a registered source path.

    Mirrors ``server.open_checked``: the registered path is already resolved,
    so a symlink or a changed realpath makes the reader answer 404.
    """
    if not os.path.lexists(path):
        return "missing"
    if os.path.islink(path) or os.path.realpath(path) != path:
        return "changed"
    if os.path.isdir(path):
        return "ok" if os.access(path, os.R_OK | os.X_OK) else "unreadable"
    if not os.path.isfile(path):
        return "not-regular"
    if not os.access(path, os.R_OK):
        return "unreadable"
    return "ok"


def sweep_missing(db, grace_hours=MISSING_GRACE_HOURS, now=None, dry_run=False) -> dict:
    """Stage documents whose source has been unreachable for the grace period.

    The first sighting only records ``source_missing_since``; staging happens
    once the source stays unreachable for ``grace_hours``.  A source that
    comes back clears the marker and stays active.  Nothing is restored
    automatically once a document has been staged.
    """
    now = now or datetime.now(timezone.utc)
    grace = timedelta(hours=max(0, int(grace_hours)))
    report = {"checked": 0, "newly_missing": [], "within_grace": [], "staged": [], "recovered": []}
    rows = db.execute(
        "SELECT id, name, path, source_missing_since FROM documents WHERE archived_at IS NULL"
    ).fetchall()
    for row in rows:
        report["checked"] += 1
        status_value = source_status(row["path"])
        if status_value == "ok":
            if row["source_missing_since"]:
                report["recovered"].append({"id": row["id"], "name": row["name"], "path": row["path"]})
                if not dry_run:
                    db.execute(
                        "UPDATE documents SET source_missing_since=NULL WHERE id=?", (row["id"],)
                    )
            continue
        entry = {
            "id": row["id"], "name": row["name"], "path": row["path"], "status": status_value,
        }
        since = parse_ts(row["source_missing_since"])
        if since is None:
            report["newly_missing"].append(entry)
            if not dry_run:
                db.execute(
                    "UPDATE documents SET source_missing_since=? WHERE id=?",
                    (now.isoformat(timespec="seconds"), row["id"]),
                )
        elif now - since >= grace:
            report["staged"].append(entry)
            if not dry_run:
                archive(db, row["id"], "source-missing")
        else:
            report["within_grace"].append(entry)
    return report


def lost_documents(db, now=None) -> list[dict]:
    """Documents whose registered source is missing now or was staged for it.

    The reader keeps the original absolute path and filename so an agent can go
    back to the source location and search from there. A source that returns
    makes the document restorable but does not move it automatically.
    """
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        "SELECT d.id, d.name, d.path, d.registered_at, d.last_opened_at, "
        "d.archived_at, d.archive_reason, d.lifecycle_state, d.source_missing_since, "
        "(SELECT a.alias FROM aliases a WHERE a.document_id=d.id ORDER BY LENGTH(a.alias), a.alias LIMIT 1) AS alias, "
        "(SELECT a.title FROM aliases a WHERE a.document_id=d.id ORDER BY LENGTH(a.alias), a.alias LIMIT 1) AS title, "
        "(SELECT a.project FROM aliases a WHERE a.document_id=d.id ORDER BY LENGTH(a.alias), a.alias LIMIT 1) AS project, "
        "(SELECT a.category FROM aliases a WHERE a.document_id=d.id ORDER BY LENGTH(a.alias), a.alias LIMIT 1) AS category "
        "FROM documents d WHERE d.source_missing_since IS NOT NULL OR d.archive_reason='source-missing'"
    ).fetchall()
    items = []
    for row in rows:
        status = source_status(row['path'])
        archived = bool(row['archived_at'])
        if status == 'ok' and not archived:
            continue
        since = parse_ts(row['source_missing_since']) or parse_ts(row['archived_at'])
        days = max(0, (now - since).days) if since else None
        items.append({
            'document_id': row['id'],
            'name': row['name'],
            'path': row['path'],
            'search_root': os.path.dirname(row['path']),
            'search_name': os.path.basename(row['path']) or row['name'],
            'alias': row['alias'],
            'title': row['title'] or row['name'],
            'project': row['project'],
            'category': row['category'],
            'state': 'staged' if archived else 'missing',
            'source_status': status,
            'can_restore': status == 'ok',
            'missing_since': row['source_missing_since'] or row['archived_at'],
            'days_missing': days,
            'archived_at': row['archived_at'],
            'registered_at': row['registered_at'],
            'last_opened_at': row['last_opened_at'],
        })
    items.sort(key=lambda item: (item['days_missing'] is None, -(item['days_missing'] or 0), item['path'] or ''))
    return items


def mark_missing_sites(db, dry_run=False) -> dict:
    """Flag site roots that no longer exist so the portal stops linking them."""
    report = {"marked": [], "still_missing": [], "cleared": []}
    for row in db.execute("SELECT name, root, missing_since FROM sites").fetchall():
        if os.path.isdir(row["root"]):
            if row["missing_since"]:
                report["cleared"].append(row["name"])
                if not dry_run:
                    db.execute("UPDATE sites SET missing_since=NULL WHERE name=?", (row["name"],))
            continue
        if row["missing_since"]:
            report["still_missing"].append(row["name"])
            continue
        report["marked"].append(row["name"])
        if not dry_run:
            db.execute(
                "UPDATE sites SET missing_since=? WHERE name=?", (now_iso(), row["name"])
            )
    return report


def drop_dead_previews(db, dry_run=False) -> dict:
    """Drop cached thumbnails whose source is gone; ``lf previews rebuild`` restores them."""
    removed = []
    rows = db.execute(
        "SELECT p.document_id, p.image_path, d.path FROM previews p "
        "JOIN documents d ON d.id = p.document_id"
    ).fetchall()
    for row in rows:
        if source_status(row["path"]) == "ok":
            continue
        removed.append({"document_id": row["document_id"], "image_path": row["image_path"]})
        if dry_run:
            continue
        db.execute("DELETE FROM previews WHERE document_id=?", (row["document_id"],))
        if row["image_path"]:
            try:
                os.unlink(row["image_path"])
            except OSError:
                pass
    return {"removed": removed}
