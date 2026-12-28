# Document Types, Lifecycle State, and Status Models

> Phase 0. The core model is in place; the type-aware navigation, per-type
> staging pages, tag catalogs, and folder bundles are later phases.

## 1. Three concepts, kept separate

| Concept | Answers | Cardinality | Values |
|---|---|---|---|
| `type` | What is this? | one | `requirement`, `document`, `file` |
| `lifecycle_state` | Is it active? | one | `active`, `staged` |
| `status` | Where is it in its own workflow? | per type | requirement: `open/in_progress/in_review/changes_requested/blocked/done/cancelled`; document: `draft/published/superseded/archived`; file: `available/staged/expired` |

`done` does not change the type. A completed requirement is still a requirement.
Staging is not a type; it is a lifecycle state, so each type has its own staging
bucket.

## 2. Type registry

`document_types.py` owns the registry:

```yaml
requirement:
  legacy_doc_type: issue
  default_view: issue
  status: open/in_progress/in_review/changes_requested/blocked/done/cancelled
  expiry_days: 0          # never expires
  sort: [status, priority, updated]
  tags_catalog: .agents/livefile/tags/requirements.yaml
document:
  legacy_doc_type: file
  default_view: native
  status: optional frontmatter
  expiry_days: 20
  sort: [updated, tags, ranking]
  tags_catalog: .agents/livefile/tags/documents.yaml
file:
  legacy_doc_type: file
  default_view: download
  status: available/staged/expired
  expiry_days: 20
  sort: [updated, format, size]
  tags_catalog: .agents/livefile/tags/files.yaml
```

Each type owns a `StatusModel` with:

```text
read(doc, text) -> raw status
label(status) -> display label
order(status) -> sort order
public_values() -> API values
```

The core does not hardcode `if type == requirement`. Future types (experiment,
dataset, video series) add a registry entry and a status model; the list,
staging, tag and lifecycle machinery stays generic.

## 3. Status aggregation

- **requirement**: parse all `ad:item` statuses in the document.
  `blocked` wins, then `in_review` (legacy `review` maps here), then
  `changes_requested`, then `in_progress`, then `open`; all `done` is `done`;
  all `cancelled` is `cancelled`.
- **document**: optional Markdown frontmatter `status`; no status if absent.
- **file**: `available` while active, `staged` when staged; `expired` reserved
  for a future expiry policy.

The requirement document remains the source of truth for item status; livefile
only reads it. Lifecycle state lives in livefile's DB because staging is a
livefile concern.

## 4. Publishing

```bash
lf publish <file> --type requirement|document|file --tags <tags>
```

- `--type requirement`: Markdown requirement document; `doc_type=issue` for the
  existing issue renderer; `expiry_days=0`.
- `--type document`: reports, guides, HTML/PDF/PPTX/Markdown; `expiry_days=20`.
- `--type file`: raw artifacts, images, video, tar/zip, folder bundles;
  `expiry_days=20`.
- `--type issue` remains a legacy alias for `--type requirement`.
- Without `--type`, the server infers from the extension (`document` for
  md/html/pdf/pptx, `file` otherwise) and the `lf` wrapper prints a warning.
  Agents should pass `--type` explicitly.

## 5. Migration

Existing rows are migrated once when `type` / `lifecycle_state` are added:

| Old | New |
|---|---|
| `doc_type=issue` | `type=requirement` |
| `doc_type=file` + `.md/.html/.pdf/.ppt(x)` | `type=document` |
| `doc_type=file` + image/video/zip/tar/code | `type=file` |
| `archived_at` non-null | `lifecycle_state=staged` |

`doc_type` and `archived_at` are kept for backward compatibility; the renderer
still uses `doc_type=issue` for the issue view.

## 6. API

```http
GET /api/types
GET /api/documents/<document_id>/status
```

`/api/types` returns the registry (type, label, legacy doc_type, default view,
status values, expiry, sort, tags catalog, capabilities).

`/api/documents/<id>/status` returns:

```json
{
  "document_id": "...",
  "type": "requirement",
  "lifecycle_state": "active",
  "status": "open",
  "status_label": "待处理",
  "status_order": 1
}
```

## 7. Phase 1/2 additions

Implemented after Phase 0:

- Type-aware catalog: `/?type=requirement|document|file`; type tabs with counts.
- Per-type staging: `/staging?type=...`; staging remains `lifecycle_state=staged`.
- Type tag catalogs: `type_tags` plus `GET/POST /api/types/<type>/tags` and
  `lf tags type-list|type-add`; catalog tag facets group documents by tag.
- Reclassify/move: `POST /api/documents/<id>/move` and `lf move`; metadata-only,
  writes `document_events`, keeps the source path, document ID and comments.
- Directory bundles: `type=file`, `view=directory`; read-only file tree and
  `/directory-file/<id>/<relpath>` with path containment.

Still out of scope:

- Automatic codebase tag discovery (the agent can call `lf tags type-add`;
  `type-list` seeds from currently used tags).
- Alias redirects on move (aliases are stable metadata; the source path does not
  change).
- Authentication/authorization and multi-tenant editing.
- Tar entry manifests (tar remains a download).
