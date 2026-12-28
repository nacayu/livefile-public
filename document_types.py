"""Document type registry and per-type status models (Phase 0).

The livefile core only knows a type key, a lifecycle state and a generic status
interface. Each type owns its status vocabulary and how it is read; the core does
not branch on ``requirement``/``document``/``file``.

Source of truth:
- requirement status: ``ad:item`` metadata in the requirement document;
- document status: optional Markdown frontmatter ``status``;
- file status: lifecycle availability;
- future types: add a registry entry and a StatusModel implementation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import issue

DOCUMENT_SUFFIXES = {'.md', '.markdown', '.html', '.htm', '.pdf', '.pptx', '.ppt'}


def infer_type(path) -> str:
    return 'document' if Path(path).suffix.lower() in DOCUMENT_SUFFIXES else 'file'


class StatusModel:
    key = ''
    label = ''
    values = {}
    default = None

    def read(self, doc, text=None):
        return self.default

    def label_for(self, status):
        if status is None:
            return ''
        entry = self.values.get(str(status))
        return entry['label'] if entry else str(status)

    def order_for(self, status):
        if status is None:
            return 999
        entry = self.values.get(str(status))
        return entry.get('order', 999) if entry else 999

    def public_values(self):
        return [
            {'value': key, 'label': entry['label'], 'order': entry.get('order', 999)}
            for key, entry in self.values.items()
        ]


class RequirementStatus(StatusModel):
    key = 'requirement'
    label = '需求状态'
    default = None
    values = {
        'open': {'label': '待处理', 'order': 1},
        'in_progress': {'label': '进行中', 'order': 2},
        'in_review': {'label': '待审核', 'order': 3},
        'changes_requested': {'label': '已退回修改', 'order': 4},
        'blocked': {'label': '阻塞', 'order': 5},
        'done': {'label': '已完成', 'order': 6},
        'cancelled': {'label': '已取消', 'order': 7},
    }

    def read(self, doc, text=None):
        if text is None:
            try:
                text = Path(doc['path']).read_text(encoding='utf-8', errors='replace')
            except OSError:
                return None
        statuses = [str(item.get('status') or 'open') for item in issue.parse_items(text)]
        if not statuses:
            return None
        if 'blocked' in statuses:
            return 'blocked'
        if 'in_review' in statuses or 'review' in statuses:
            return 'in_review'
        if 'changes_requested' in statuses:
            return 'changes_requested'
        if 'in_progress' in statuses:
            return 'in_progress'
        if all(status == 'done' for status in statuses):
            return 'done'
        if all(status == 'cancelled' for status in statuses):
            return 'cancelled'
        return 'open'


class DocumentStatus(StatusModel):
    key = 'document'
    label = '文档状态'
    default = None
    values = {
        'draft': {'label': '草稿', 'order': 1},
        'published': {'label': '已发布', 'order': 2},
        'superseded': {'label': '已替代', 'order': 3},
        'archived': {'label': '已归档', 'order': 4},
    }

    def read(self, doc, text=None):
        if Path(doc['path']).suffix.lower() not in ('.md', '.markdown'):
            return None
        if text is None:
            try:
                text = Path(doc['path']).read_text(encoding='utf-8', errors='replace')
            except OSError:
                return None
        meta, _ = issue.parse_frontmatter(text)
        return meta.get('status') or None


class FileStatus(StatusModel):
    key = 'file'
    label = '文件状态'
    default = 'available'
    values = {
        'available': {'label': '可用', 'order': 1},
        'staged': {'label': '已暂存', 'order': 2},
        'expired': {'label': '已过期', 'order': 3},
    }

    def read(self, doc, text=None):
        if doc.get('lifecycle_state') == 'staged':
            return 'staged'
        return 'available'


@dataclass(frozen=True)
class TypeSpec:
    key: str
    label: str
    legacy_doc_type: str
    default_view: str
    status_model: StatusModel
    expiry_days: int
    sort: tuple = ()
    tags_catalog: str = ''
    capabilities: dict = field(default_factory=dict)

    def public(self):
        return {
            'key': self.key,
            'label': self.label,
            'legacy_doc_type': self.legacy_doc_type,
            'default_view': self.default_view,
            'status': {
                'key': self.status_model.key,
                'label': self.status_model.label,
                'values': self.status_model.public_values(),
            },
            'expiry_days': self.expiry_days,
            'sort': list(self.sort),
            'tags_catalog': self.tags_catalog,
            'capabilities': self.capabilities,
        }


TYPES = {
    'requirement': TypeSpec(
        key='requirement',
        label='需求',
        legacy_doc_type='issue',
        default_view='issue',
        status_model=RequirementStatus(),
        expiry_days=0,
        sort=('status', 'priority', 'updated'),
        tags_catalog='.agents/livefile/tags/requirements.yaml',
        capabilities={'comments': 'selection', 'questionnaire': True, 'refresh_poll': True},
    ),
    'document': TypeSpec(
        key='document',
        label='文档',
        legacy_doc_type='file',
        default_view='native',
        status_model=DocumentStatus(),
        expiry_days=20,
        sort=('updated', 'tags', 'ranking'),
        tags_catalog='.agents/livefile/tags/documents.yaml',
        capabilities={'comments': 'selection'},
    ),
    'file': TypeSpec(
        key='file',
        label='文件',
        legacy_doc_type='file',
        default_view='download',
        status_model=FileStatus(),
        expiry_days=20,
        sort=('updated', 'format', 'size'),
        tags_catalog='.agents/livefile/tags/files.yaml',
        capabilities={'comments': 'full_or_none'},
    ),
}


def spec(type_key):
    return TYPES.get(type_key) or TYPES['document']


def status_info(doc, text=None):
    model = spec(doc.get('type')).status_model
    value = model.read(doc, text)
    return {
        'status': value,
        'status_label': model.label_for(value),
        'status_order': model.order_for(value),
    }


def public_specs():
    return [spec.public() for spec in TYPES.values()]
