"""Weighted display order for catalogue tags and documents.

Score = comments * w_comments + opens * w_opens + recency * w_recency
where recency decays linearly over ``recency_days``.  Manual boosts and pins
live in ``tag_weights``; algorithm weights live in
``~/.config/livefile/ranking.json``.

The catalogue defaults to score order but accepts ``?sort=time|name``.  The
review page ``/ranking`` shows every component so the order can be audited or
adjusted without guessing.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import lifecycle
import tags as tagging

DEFAULT_WEIGHTS = {
    "comments": 3.0,
    "opens": 1.0,
    "recency": 10.0,
    "recency_days": 30.0,
}


def weights_path() -> Path:
    return Path.home() / ".config" / "livefile" / "ranking.json"


def load_weights() -> dict:
    weights = dict(DEFAULT_WEIGHTS)
    try:
        data = json.loads(weights_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return weights
    for key in weights:
        try:
            if key in data:
                weights[key] = float(data[key])
        except (TypeError, ValueError):
            pass
    return weights


def save_default_weights() -> Path:
    path = weights_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(DEFAULT_WEIGHTS, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return path


def _max_ts(*values):
    parsed = [lifecycle.parse_ts(value) for value in values if value]
    parsed = [item for item in parsed if item]
    return max(parsed) if parsed else None


def project_key(name: str) -> str:
    for kind, key in tagging.match_tag(name):
        if kind == tagging.PROJECT:
            return key
    return tagging.tag_key(name)


def document_stats(db, archived: bool | None = None, weights: dict | None = None) -> dict:
    weights = weights or load_weights()
    if archived is None:
        condition = "1=1"
    elif archived:
        condition = "archived_at IS NOT NULL"
    else:
        condition = "archived_at IS NULL"
    docs = {}
    for row in db.execute(
        "SELECT id, name, registered_at, last_opened_at, open_count, archived_at "
        f"FROM documents WHERE {condition}"
    ):
        docs[row["id"]] = {
            "id": row["id"],
            "name": row["name"],
            "archived": bool(row["archived_at"]),
            "comments": 0,
            "opens": row["open_count"] or 0,
            "last_opened": row["last_opened_at"],
            "last_comment": None,
            "registered": row["registered_at"],
        }
    for row in db.execute(
        "SELECT document_id, COUNT(*) AS n, MAX(created_at) AS last "
        "FROM comments WHERE deleted_at IS NULL GROUP BY document_id"
    ):
        doc = docs.get(row["document_id"])
        if doc:
            doc["comments"] = row["n"]
            doc["last_comment"] = row["last"]

    now = datetime.now(timezone.utc)
    for doc in docs.values():
        last = _max_ts(doc["last_opened"], doc["last_comment"], doc["registered"])
        doc["last_activity"] = last.isoformat() if last else None
        doc["last_ts"] = last.timestamp() if last else 0.0
        recency = 0.0
        if last:
            days = max(0.0, (now - last).total_seconds() / 86400)
            window = max(1.0, float(weights["recency_days"]))
            recency = max(0.0, 1.0 - days / window) * float(weights["recency"])
        doc["recency"] = recency
        doc["score"] = round(
            doc["comments"] * float(weights["comments"])
            + doc["opens"] * float(weights["opens"])
            + recency,
            2,
        )
    return docs


def _pool_add(pool: dict, key: str, name: str, kind: str, doc: dict) -> None:
    stat = pool.get(key)
    if stat is None:
        stat = {
            "key": key, "name": name, "kind": kind, "doc_ids": set(),
            "comments": 0, "opens": 0, "score": 0.0, "last_ts": 0.0,
            "last_activity": None, "boost": 0.0, "pinned": 0,
            "active": 0, "staged": 0,
        }
        pool[key] = stat
    if doc["id"] in stat["doc_ids"]:
        return
    stat["doc_ids"].add(doc["id"])
    stat["comments"] += doc["comments"]
    stat["opens"] += doc["opens"]
    stat["score"] += doc["score"]
    if doc.get("archived"):
        stat["staged"] += 1
    else:
        stat["active"] += 1
    if doc["last_ts"] > stat["last_ts"]:
        stat["last_ts"] = doc["last_ts"]
        stat["last_activity"] = doc["last_activity"]


def snapshot(db, archived: bool | None = None) -> dict:
    """Ranking snapshot.

    ``archived=None`` includes every document in the tag aggregates, so moving
    a document to staging does not change tag/category order.  The catalogue
    still only renders active documents.  ``archived=True/False`` is available
    for scoped views.
    """
    weights = load_weights()
    docs = document_stats(db, archived=archived, weights=weights)
    if archived is None:
        condition = "1=1"
    else:
        condition = "d.archived_at IS NOT NULL" if archived else "d.archived_at IS NULL"

    projects: dict = {}
    for row in db.execute(
        "SELECT DISTINCT a.project AS name, a.document_id FROM aliases a "
        f"JOIN documents d ON d.id=a.document_id WHERE {condition}"
    ):
        doc = docs.get(row["document_id"])
        if doc:
            _pool_add(projects, project_key(row["name"]), row["name"], "project", doc)

    topics: dict = {}
    for row in db.execute(
        "SELECT t.tag_key, t.name, t.kind, t.document_id FROM document_tags t "
        f"JOIN documents d ON d.id=t.document_id WHERE {condition} AND t.kind != 'project'"
    ):
        doc = docs.get(row["document_id"])
        if doc:
            _pool_add(topics, row["tag_key"], row["name"], row["kind"], doc)

    categories: dict = {}
    for row in db.execute(
        "SELECT a.project, a.category, a.document_id FROM aliases a "
        f"JOIN documents d ON d.id=a.document_id WHERE {condition}"
    ):
        doc = docs.get(row["document_id"])
        if doc:
            _pool_add(categories, (row["project"], row["category"]),
                      row["category"], "category", doc)

    manual = {
        row["tag_key"]: row for row in db.execute(
            "SELECT tag_key, boost, pinned FROM tag_weights"
        )
    }
    for pool in (projects, topics, categories):
        for key, stat in pool.items():
            override = manual.get(key)
            if override:
                stat["boost"] = float(override["boost"] or 0)
                stat["pinned"] = int(override["pinned"] or 0)
                stat["score"] += stat["boost"]
            stat["documents"] = len(stat["doc_ids"])
    category_names = {name for (_, name) in categories}
    for stat in projects.values():
        stat["catalog_use"] = "project"
    for stat in topics.values():
        stat["catalog_use"] = "category" if stat["name"] in category_names else "-"

    return {
        "weights": weights,
        "weights_path": str(weights_path()),
        "docs": docs,
        "projects": projects,
        "topics": topics,
        "categories": categories,
    }


def order_key(stat: dict, sort: str = "score", name: str | None = None):
    label = (name or stat.get("name") or "").casefold()
    pinned = 1 if stat.get("pinned") else 0
    if sort == "name":
        return (-pinned, label)
    if sort == "time":
        return (-pinned, -(stat.get("last_ts") or 0), label)
    return (-pinned, -(stat.get("score") or 0), label)


def doc_key(doc: dict, sort: str = "score", label: str | None = None):
    name = (label or doc.get("name") or "").casefold()
    if sort == "name":
        return (name,)
    if sort == "time":
        return (-(doc.get("last_ts") or 0), name)
    return (-(doc.get("score") or 0), name)


def set_boost(db, tag_key: str, value: float) -> None:
    db.execute(
        "INSERT INTO tag_weights(tag_key, boost, pinned, updated_at) VALUES(?,?,0,?) "
        "ON CONFLICT(tag_key) DO UPDATE SET boost=excluded.boost, updated_at=excluded.updated_at",
        (tag_key, float(value), lifecycle.now_iso()),
    )


def set_pin(db, tag_key: str, pinned: bool = True) -> None:
    db.execute(
        "INSERT INTO tag_weights(tag_key, boost, pinned, updated_at) VALUES(?,0,?,?) "
        "ON CONFLICT(tag_key) DO UPDATE SET pinned=excluded.pinned, updated_at=excluded.updated_at",
        (tag_key, 1 if pinned else 0, lifecycle.now_iso()),
    )


def reset_tag(db, tag_key: str) -> None:
    db.execute("DELETE FROM tag_weights WHERE tag_key=?", (tag_key,))


# --- Document quality ---------------------------------------------------------
# Working files (skill scaffolds, proposals, per-folder READMEs, scratch notes)
# are useful to their author but should not lead the portal. They keep their
# score, minus a penalty, so a pinned or boosted document still wins.
LOW_QUALITY_NAMES = frozenset({
    'readme.md', 'proposal.md', 'plan.md', 'notes.md', 'todo.md', 'write-tests.md',
})
LOW_QUALITY_PREFIXES = ('draft', 'wip', 'tmp', 'scratch')
LOW_QUALITY_SEGMENTS = frozenset({
    'skills', 'entry', 'scratch', 'tmp', 'temp', 'draft', 'drafts', 'wip',
    'node_modules', '__pycache__', '.git', '.agents', 'old', 'archive',
})
QUALITY_PENALTY_EACH = 25.0
QUALITY_PENALTY_MAX = 60.0


def quality_signals(path, name, summary='', size=None):
    """Return the reasons a document looks like a working file, newest first.

    The signals are deliberately explicit and path based: the portal must be able
    to explain why a document is demoted, and the ranking page shows the flags.
    """
    flags = []
    filename = (name or '').strip().lower()
    if filename in LOW_QUALITY_NAMES or filename.startswith(LOW_QUALITY_PREFIXES):
        flags.append('name')
    parts = [part.lower() for part in str(path or '').replace('\\', '/').split('/') if part]
    if any(part in LOW_QUALITY_SEGMENTS for part in parts[:-1]):
        flags.append('path')
    if not (summary or '').strip():
        flags.append('no-summary')
    if isinstance(size, int) and 0 < size < 1024:
        flags.append('tiny')
    return flags


def quality_penalty(flags):
    """Score penalty for a list of quality flags."""
    if not flags:
        return 0.0
    return min(QUALITY_PENALTY_MAX, QUALITY_PENALTY_EACH * len(flags))
