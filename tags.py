"""Deterministic tag inference and canonical matching for livefile.

The catalogue's project/category columns are the visible tag system.  This
module keeps them consistent and fills them automatically:

* every tag has a stable key: NFKC -> casefold -> separators folded to '-'
* variants such as ``Cosmos3``/``cosmos3`` or ``VLM SFT``/``VLM-SFT`` collapse
  to one key
* tags are inferred from the source path, title, headings, and the optional
  publisher hints (``--project`` / ``--category``)
* an unknown explicit hint becomes a new tag and is remembered, so later
  variants match it without a code change

No model call is involved.  The same input always yields the same tags.
"""
from __future__ import annotations

import html
import re
import unicodedata
from pathlib import Path

PROJECT = "project"
TOPIC = "topic"
TYPE = "type"
KIND_ORDER = {PROJECT: 0, TOPIC: 1, TYPE: 2}
UNCATEGORIZED = "uncategorized"

# key, display name, kind, aliases
VOCAB = (
    # projects / spaces
    ("cosmos3", "Cosmos3", PROJECT, ("cosmos 3", "cosmos-3")),
    ("rvg", "RVG", PROJECT, ()),
    ("lsm", "LSM", PROJECT, ()),
    ("vlm-sft", "VLM-SFT", PROJECT, ("vlm sft", "vlm_sft", "vlm-sft")),
    ("occ-noise", "Occ-Noise", PROJECT, ("occ noise", "occnoise", "occ_noise")),
    ("research-wiki", "Research Wiki", PROJECT, ("research wiki", "research_wiki")),
    ("external-llm", "外部大模型", PROJECT, ("external llm", "external-llm", "extllm", "外部大模型")),
    ("docs-hub", "文档中心", PROJECT, ("docs hub", "docs-hub", "hub", "文档中心")),
    ("rl-qa-tree", "DA/NDA QA-Tree RL", PROJECT,
     ("da/nda qa-tree rl", "da-nda-qa-tree-rl", "qa-tree", "qa tree", "rl-qa-tree")),
    # topics / sub-areas
    ("ar", "AR", TOPIC, ("augmented reality",)),
    ("harness", "Harness", TOPIC, ()),
    ("unified-schema", "Unified Schema", TOPIC, ("unified schema", "unified_schema", "unified-schema")),
    ("rvg-migration", "RVG 迁移", TOPIC, ("rvg 迁移", "rvg migration", "rvg-migration")),
    ("weather", "Weather", TOPIC, ("天气",)),
    ("rl-practice", "RL 实践", TOPIC, ("rl", "rl 实践", "rl practice", "rl-practice")),
    ("agent-harness", "Agent Harness", TOPIC,
     ("agent harness", "agent-harness", "runtime-agnostic", "agent 运行时")),
    # document types
    ("architecture", "架构与设计", TYPE, ("架构", "architecture", "design", "设计")),
    ("review", "设计评审", TYPE, ("评审", "reviews", "review")),
    ("audit", "审计", TYPE, ("audit",)),
    ("guide", "使用指南", TYPE, ("指南", "guide")),
    ("config", "配置与使用", TYPE, ("配置", "config", "configuration")),
    ("compatibility", "兼容性", TYPE, ("compatibility", "compat")),
    ("analysis", "分析", TYPE, ("analysis",)),
    ("summary", "经验总结", TYPE, ("总结", "summary")),
    ("survey", "研究综述", TYPE, ("综述", "survey")),
    ("framework", "框架与模型", TYPE, ("框架", "framework")),
    ("site", "文档站点", TYPE, ("站点", "site")),
    ("practice", "实践", TYPE, ("practice",)),
)

# A raw hint that legitimately means more than one tag.
GROUPS = {
    "harness-lsm": ((PROJECT, "lsm"), (TOPIC, "harness")),
    "da-nda-qa-tree-rl": ((PROJECT, "rl-qa-tree"),),
}

TEXT_EXTS = {
    ".html", ".htm", ".md", ".markdown", ".txt", ".json", ".jsonl", ".csv",
    ".tsv", ".yaml", ".yml", ".xml", ".py", ".sh", ".toml", ".ini", ".log",
}
CJK_RE = re.compile(r"[\u3400-\u9fff]")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
H1_RE = re.compile(r"^\s*#\s+(.+?)\s*$", re.M)
TAG_RE = re.compile(r"<[^>]+>")


def tag_key(value: object) -> str:
    """Return the stable canonical key for a raw tag value."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[\s_/\\|]+", "-", text)
    text = re.sub(r"[^0-9a-z\u3400-\u9fff-]+", "", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text


def normalize_text(value: object) -> str:
    """Fold separators for token matching without deleting punctuation."""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("&", " and ")
    return re.sub(r"[\s_/\\|]+", "-", text)


def _build_index() -> dict[str, list[tuple[str, str]]]:
    index: dict[str, list[tuple[str, str]]] = {}
    for key, name, kind, aliases in VOCAB:
        for raw in (name, *aliases):
            alias_key = tag_key(raw)
            if alias_key:
                index.setdefault(alias_key, []).append((kind, key))
    for alias_key, targets in GROUPS.items():
        index[alias_key] = list(targets)
    return index


INDEX = _build_index()


def _has_cjk(value: str) -> bool:
    return bool(CJK_RE.search(value))


def _db_aliases(db) -> dict[str, list[tuple[str, str]]]:
    if db is None:
        return {}
    result: dict[str, list[tuple[str, str]]] = {}
    for row in db.execute("SELECT alias_key, tag_key, kind FROM tag_aliases"):
        result.setdefault(row["alias_key"], []).append((row["kind"], row["tag_key"]))
    return result


def alias_index(db=None) -> dict[str, list[tuple[str, str]]]:
    index = {key: list(value) for key, value in INDEX.items()}
    for alias_key, targets in _db_aliases(db).items():
        bucket = index.setdefault(alias_key, [])
        for target in targets:
            if target not in bucket:
                bucket.append(target)
    return index


def tag_info(key: str, db=None) -> tuple[str, str]:
    for vocab_key, name, kind, _ in VOCAB:
        if vocab_key == key:
            return name, kind
    if db is not None:
        row = db.execute(
            "SELECT name, kind FROM tag_aliases WHERE tag_key=? ORDER BY rowid LIMIT 1",
            (key,),
        ).fetchone()
        if row:
            return row["name"], row["kind"]
    return key, PROJECT


def match_tag(raw: object, db=None) -> list[tuple[str, str]]:
    """Return [(kind, key)] for an exact canonical or remembered alias."""
    alias_key = tag_key(raw)
    if not alias_key:
        return []
    found = alias_index(db).get(alias_key)
    return list(found) if found else []


def scan(text: object, db=None) -> list[tuple[str, str]]:
    """Find known tags mentioned in free text.

    ASCII aliases require token boundaries; CJK aliases shorter than three
    characters are only matched exactly (through match_tag), because they are
    too common as substrings (e.g. "设计" inside "设计评审").
    """
    normalized = normalize_text(text)
    if not normalized:
        return []
    found: list[tuple[str, str]] = []
    for alias_key, targets in alias_index(db).items():
        if not alias_key:
            continue
        if _has_cjk(alias_key):
            if len(alias_key) < 3:
                continue
            if alias_key in normalized:
                found.extend(targets)
        else:
            pattern = r"(?<![a-z0-9])" + re.escape(alias_key) + r"(?![a-z0-9])"
            if re.search(pattern, normalized):
                found.extend(targets)
    return found


def read_head(path: str | Path, limit: int = 32768) -> str:
    """Read a small text prefix; binary formats contribute no text tags."""
    source = Path(path)
    if source.suffix.lower() not in TEXT_EXTS:
        return ""
    try:
        data = source.read_bytes()[:limit]
    except OSError:
        return ""
    for encoding in ("utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def infer_title(path: str | Path, head: str = "") -> str:
    match = TITLE_RE.search(head)
    if match:
        title = html.unescape(TAG_RE.sub("", match.group(1))).strip()
        if title:
            return title
    match = H1_RE.search(head)
    if match:
        return match.group(1).strip()
    return Path(path).stem


def canonical_category(raw: object, db=None) -> str:
    """Canonical display name for a publisher-supplied category.

    A category is usually a document type or a topic.  Keep that intent
    instead of replacing it with whatever dimension won the inference, so
    reindexing is idempotent and "文档站点" does not turn into "Harness" just
    because the source path mentions Harness.
    """
    value = str(raw or "").strip()
    if not value:
        return ""
    matches = match_tag(value, db)
    for kind, key in matches:
        if kind in (TOPIC, TYPE):
            return tag_info(key, db)[0]
    if matches:
        return tag_info(matches[0][1], db)[0]
    return value


def remember_alias(db, raw: object, key: str, name: str, kind: str) -> None:
    alias_key = tag_key(raw)
    if not alias_key or not key:
        return
    db.execute(
        "INSERT INTO tag_aliases(alias_key, tag_key, name, kind) VALUES(?,?,?,?) "
        "ON CONFLICT(alias_key, tag_key) DO UPDATE SET name=excluded.name, kind=excluded.kind",
        (alias_key, key, name, kind),
    )


def infer_tags(db, path: str | Path, title: str = "", project: str = "",
               category: str = "", head: str = "", learn: bool = True,
               alias_path: str = "") -> dict:
    """Infer canonical tags and the catalogue's project/category values."""
    candidates: dict[str, dict] = {}

    def add(kind: str, key: str, confidence: float, source: str, name: str | None = None) -> None:
        if not key:
            return
        display, real_kind = tag_info(key, db)
        item = {
            "key": key,
            "name": name or display,
            "kind": kind or real_kind,
            "confidence": confidence,
            "source": source,
        }
        prior = candidates.get(key)
        if prior is None or confidence > prior["confidence"]:
            candidates[key] = item

    def add_explicit(raw: str, kind: str) -> None:
        raw = (raw or "").strip()
        if not raw:
            return
        matched = match_tag(raw, db)
        if matched:
            for matched_kind, key in matched:
                add(matched_kind, key, 1.0, "manual")
            return
        key = tag_key(raw)
        if not key:
            return
        add(kind, key, 1.0, "manual", raw)
        if learn:
            remember_alias(db, raw, key, raw, kind)

    add_explicit(project, PROJECT)
    add_explicit(category, TYPE)

    # The alias path is curated (project/topic hierarchy); the source path is
    # only a fallback because build directories often contain unrelated names.
    if alias_path:
        alias_parts = Path(alias_path).parts
        for segment in alias_parts[:-1][-5:]:
            for kind, key in match_tag(segment, db):
                add(kind, key, 0.95, "path")
    parts = Path(str(path).replace("\\", "/")).parts
    for segment in parts[:-1][-5:]:
        for kind, key in match_tag(segment, db):
            add(kind, key, 0.9, "path")

    resolved_title = (title or "").strip() or infer_title(path, head)
    for kind, key in scan(resolved_title, db):
        add(kind, key, 0.75, "title")

    def best(kind: str, sources: set[str] | None = None):
        items = [
            item for item in candidates.values()
            if item["kind"] == kind and (sources is None or item["source"] in sources)
        ]
        return max(items, key=lambda item: item["confidence"]) if items else None

    primary_project = best(PROJECT)
    if primary_project is None:
        primary_project = {
            "key": UNCATEGORIZED, "name": "未分类", "kind": PROJECT,
            "confidence": 0.0, "source": "default",
        }
        candidates[UNCATEGORIZED] = primary_project

    primary_type = best(TYPE)
    primary_topic = best(TOPIC)
    # Prefer a structural topic (path or explicit hint) over a document type,
    # so "cosmos3/ar/*" groups under AR and "harness/review/*" under Harness.
    # A topic only mentioned in the title stays a secondary chip.
    primary_category = (
        best(TOPIC, {"manual", "path"})
        or best(TYPE, {"manual", "path"})
        or primary_topic
        or primary_type
    )
    if primary_category is None:
        primary_category = {
            "key": UNCATEGORIZED, "name": "未分类", "kind": TYPE,
            "confidence": 0.0, "source": "default",
        }
        candidates[UNCATEGORIZED + ":type"] = primary_category

    tags = sorted(
        candidates.values(),
        key=lambda item: (KIND_ORDER.get(item["kind"], 9), -item["confidence"], item["name"]),
    )
    return {
        "project": primary_project,
        "category": primary_category,
        "tags": tags,
        "title": resolved_title,
    }


def store_tags(db, document_id: str, tags: list[dict]) -> None:
    db.execute("DELETE FROM document_tags WHERE document_id=?", (document_id,))
    for item in tags:
        db.execute(
            "INSERT OR REPLACE INTO document_tags"
            "(document_id, tag_key, name, kind, source, confidence) VALUES(?,?,?,?,?,?)",
            (document_id, item["key"], item["name"], item["kind"],
             item["source"], float(item["confidence"])),
        )


def auto_tag_document(db, document_id: str, title: str = "", project: str = "",
                      category: str = "", learn: bool = True) -> dict | None:
    row = db.execute("SELECT id, path, name FROM documents WHERE id=?", (document_id,)).fetchone()
    if not row:
        return None
    head = read_head(row["path"])
    result = infer_tags(db, row["path"], title, project, category, head, learn=learn)
    store_tags(db, document_id, result["tags"])
    return result


def list_counts(db) -> list[tuple[str, str, int]]:
    return [
        (row["kind"], row["name"], row["n"])
        for row in db.execute(
            "SELECT kind, name, COUNT(*) AS n FROM document_tags "
            "GROUP BY kind, name ORDER BY kind, n DESC, name"
        )
    ]


def reindex(db, apply: bool = False) -> list[str]:
    """Canonicalise existing aliases; dry-run unless apply is true."""
    rows = db.execute(
        "SELECT a.alias, a.title, a.project, a.category, a.document_id, "
        "d.path, d.name AS filename FROM aliases a "
        "JOIN documents d ON d.id = a.document_id ORDER BY a.alias"
    ).fetchall()
    by_document: dict[str, list] = {}
    for row in rows:
        by_document.setdefault(row["document_id"], []).append(row)

    report: list[str] = []
    for document_id, aliases in by_document.items():
        aliases.sort(key=lambda item: len(item["alias"]))
        primary = aliases[0]
        head = read_head(primary["path"])
        result = infer_tags(
            db, primary["path"], primary["title"], primary["project"],
            primary["category"], head, learn=apply, alias_path=primary["alias"],
        )
        project_name = result["project"]["name"]
        category_name = canonical_category(primary["category"], db) or result["category"]["name"]
        if category_name == "未分类":
            category_name = result["category"]["name"]
        tags = ", ".join(item["name"] for item in result["tags"])
        report.append(
            f"{primary['alias']}: project {primary['project']!r} -> {project_name!r}; "
            f"category {primary['category']!r} -> {category_name!r}; tags [{tags}]"
        )
        if apply:
            for row in aliases:
                db.execute(
                    "UPDATE aliases SET project=?, category=? WHERE alias=?",
                    (project_name, category_name, row["alias"]),
                )
            store_tags(db, document_id, result["tags"])
    return report
