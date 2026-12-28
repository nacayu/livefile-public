"""Parse and render active-dev requirement documents for livefile.

The requirement file is the master. This module only reads it and produces HTML
or JSON; it never writes the source.
"""
import hashlib
import html
import json
import os
import re
import tempfile
import fcntl
from datetime import datetime, timezone
from pathlib import Path

import markdown
from bs4 import BeautifulSoup

SECTION_KEYS = {
    '1': 'goal',
    '2': 'requirements',
    '3': 'scope',
    '4': 'caveats',
    '5': 'acceptance',
    '6': 'test_results',
    '7': 'activity',
    '8': 'review',
}
SECTION_LABELS = {
    'goal': '1. 目标',
    'requirements': '2. 需求',
    'scope': '3. 开发内容',
    'caveats': '4. 注意事项',
    'acceptance': '5. 验收标准',
    'test_results': '6. 测试结果',
    'activity': '7. 开发记录',
    'review': '8. 审核',
}
DEFINITION_SECTIONS = ('goal', 'requirements', 'scope', 'caveats', 'acceptance')
ITEM_RE = re.compile(r'<!--\s*ad:item\s*(\{.*?\})\s*-->', re.S)
END_RE = re.compile(r'<!--\s*/ad:item\s*-->')
HEADING_RE = re.compile(r'^##\s+(.+?)\s*$', re.M)
SECTION_RE = re.compile(r'^###\s+(\d+)\.\s*(.+?)\s*$', re.M)
COMPACT_RE = re.compile(
    r'^\s*(?:[-*]\s*)?(?:\*\*)?(目标|需求|开发内容|验收|注意|类型|范围|背景|开发记录|测试结果|审核)(?:\*\*)?\s*[：:]?\s*(.*)$',
    re.M,
)
COMPACT_KEYS = {
    '目标': 'goal',
    '需求': 'requirements',
    '开发内容': 'scope',
    '验收': 'acceptance',
    '注意': 'caveats',
    '类型': 'type_label',
    '范围': 'scope_label',
    '背景': 'context',
    '开发记录': 'activity',
    '测试结果': 'test_results',
    '审核': 'review',
}
KIND_LABELS = {
    'fix': '修复',
    'feature': '新增',
    'optimize': '优化',
    'refactor': '重构',
    'test': '测试',
    'docs': '文档',
    'other': '其他',
}
REVERSE_KIND = {value: key for key, value in KIND_LABELS.items()}
STATUS_LABELS = {
    'open': '待处理',
    'in_progress': '进行中',
    'in_review': '待审核',
    'review': '待审核',
    'changes_requested': '已退回修改',
    'blocked': '阻塞',
    'done': '已完成',
    'cancelled': '已取消',
}
DEFINITION_SECTIONS = ('goal', 'requirements', 'scope', 'caveats', 'acceptance',
                       'context', 'type_label', 'scope_label')
CATALOG_RE = re.compile(r'<!--\s*ad:catalog:start\s*-->(.*?)<!--\s*ad:catalog:end\s*-->', re.S)
CATALOG_ROW_RE = re.compile(r'^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*$', re.M)
STATUS_RE = re.compile(r'[^a-z0-9_-]')


def parse_frontmatter(text):
    if not text.startswith('---'):
        return {}, text
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return {}, text
    end = None
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            end = index
            break
    if end is None:
        return {}, text
    meta = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if value.lower() in ('null', '~'):
            value = None
        meta[key] = value
    return meta, '\n'.join(lines[end + 1:])


def parse_background(text):
    match = re.search(r'^##\s+背景\s*$(.*?)(?=^##\s+|\Z)', text, re.M | re.S)
    return match.group(1).strip() if match else ''


def parse_catalog(text):
    match = CATALOG_RE.search(text)
    if not match:
        return []
    rows = []
    for line in match.group(1).splitlines():
        row = CATALOG_ROW_RE.match(line.strip())
        if not row:
            continue
        cells = [cell.strip() for cell in row.groups()]
        if cells[0].lower() == 'id' or set(cells[0]) <= {'-'}:
            continue
        rows.append({'id': cells[0], 'label': cells[1], 'note': cells[2], 'path': cells[3]})
    return rows


def _title_before(text, position):
    match = None
    for match in HEADING_RE.finditer(text, 0, position):
        pass
    return match.group(1).strip() if match else ''


def _parse_compact(block):
    sections = {}
    matches = list(COMPACT_RE.finditer(block))
    for index, match in enumerate(matches):
        key = COMPACT_KEYS.get(match.group(1))
        if not key:
            continue
        start = match.end()
        stop = matches[index + 1].start() if index + 1 < len(matches) else len(block)
        text = (match.group(2) + '\n' + block[start:stop]).strip()
        if text:
            sections[key] = text
    return sections


def parse_items(text):
    _, body = parse_frontmatter(text)
    items = []
    for match in ITEM_RE.finditer(body):
        try:
            meta = json.loads(match.group(1))
        except (TypeError, ValueError):
            continue
        if not isinstance(meta, dict) or not meta.get('id'):
            continue
        end = END_RE.search(body, match.end())
        block = body[match.end():end.start() if end else len(body)]
        sections = {}
        section_matches = list(SECTION_RE.finditer(block))
        if section_matches:
            compact = False
            for index, section in enumerate(section_matches):
                key = SECTION_KEYS.get(section.group(1))
                if not key:
                    continue
                start = section.end()
                stop = section_matches[index + 1].start() if index + 1 < len(section_matches) else len(block)
                sections[key] = block[start:stop].strip()
        else:
            compact = True
            sections = _parse_compact(block)
        item = dict(meta)
        title = item.get('title') or _title_before(body, match.start())
        prefix = re.match(r'^\s*' + re.escape(str(item.get('id', ''))) + r'\b[\s:：\-—]*', str(title))
        if prefix and prefix.end() < len(str(title)):
            title = str(title)[prefix.end():]
        item['title'] = str(title).strip()
        item['sections'] = sections
        item['compact'] = compact
        if not item.get('kind'):
            item['kind'] = REVERSE_KIND.get((sections.get('type_label') or '').strip())
        if not item.get('scopes') and sections.get('scope_label'):
            item['scopes'] = [part.strip() for part in re.split(r'[/、,，]', sections['scope_label']) if part.strip()]
        items.append(item)
    return items


def item_summaries(text):
    return [
        {
            'id': item.get('id'),
            'title': item.get('title') or item.get('id'),
            'status': item.get('status') or 'open',
            'priority': item.get('priority') or '',
            'owner': item.get('owner') or '',
        }
        for item in parse_items(text)
    ]


def definition_hash_text(text):
    digest = hashlib.sha256()
    items = parse_items(text)
    if not items:
        _, body = parse_frontmatter(text)
        digest.update(body.encode('utf-8'))
        return digest.hexdigest()
    for item in items:
        digest.update(str(item.get('id', '')).encode('utf-8'))
        digest.update(str(item.get('kind', '')).encode('utf-8'))
        digest.update(','.join(item.get('scopes') or []).encode('utf-8'))
        for key in DEFINITION_SECTIONS:
            digest.update(('\n' + key + '\n').encode('utf-8'))
            digest.update((item['sections'].get(key) or '').encode('utf-8'))
    return digest.hexdigest()


def definition_hash(path):
    return definition_hash_text(Path(path).read_text(encoding='utf-8', errors='replace'))


def _sanitize(fragment):
    soup = BeautifulSoup(fragment, 'html.parser')
    for tag in soup.find_all(['script', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'style', 'link', 'meta']):
        tag.decompose()
    for tag in soup.find_all(True):
        for attribute in list(tag.attrs):
            lowered = attribute.lower()
            if lowered.startswith('on'):
                del tag.attrs[attribute]
                continue
            if lowered in ('href', 'src'):
                value = str(tag.attrs[attribute]).strip().lower()
                if value.startswith('javascript:') or value.startswith('data:text/html'):
                    del tag.attrs[attribute]
    return str(soup)


def _markdown(text):
    if not text:
        return '<p class="issue-empty">未填写</p>'
    prepared = re.sub(r'^(\s*)[-*+]\s+\[ \]\s+', r'\1- ☐ ', text, flags=re.M)
    prepared = re.sub(r'^(\s*)[-*+]\s+\[[xX]\]\s+', r'\1- ☑ ', prepared, flags=re.M)
    rendered = markdown.markdown(prepared, extensions=['tables', 'fenced_code', 'sane_lists'])
    return _sanitize(rendered)


def _badge(label, value, kind):
    if not value:
        return ''
    safe = html.escape(str(value))
    css = STATUS_RE.sub('', str(value).lower()) or 'unknown'
    prefix = f'{html.escape(label)}: ' if label else ''
    return f'<span class="issue-badge {kind} {kind}-{css}">{prefix}{safe}</span>'


def _status_badge(value):
    raw = str(value or 'open').strip()
    label = STATUS_LABELS.get(raw, raw)
    css = STATUS_RE.sub('', raw.lower()) or 'unknown'
    return f'<span class="issue-badge status status-{css}">{html.escape(label)}</span>'


def render_issue(text):
    meta, _ = parse_frontmatter(text)
    items = parse_items(text)
    catalog = {row['id']: row for row in parse_catalog(text)}
    background = parse_background(text)
    title = meta.get('category') or meta.get('platform') or '需求文档'
    header_meta = [
        _badge('平台', meta.get('platform'), 'platform'),
        _badge('负责人', meta.get('owner'), 'owner'),
        _badge('更新', meta.get('updated_at'), 'updated'),
    ]
    summary = []
    for item in items:
        item_id = html.escape(str(item.get('id')))
        summary.append(
            '<a class="issue-summary-row" href="#{id}">'
            '<span class="issue-summary-id">{id}</span>'
            '<span class="issue-summary-title">{title}</span>'
            '{status}{priority}</a>'.format(
                id=item_id,
                title=html.escape(str(item.get('title') or '')),
                status=_status_badge(item.get('status')),
                priority=_badge('', item.get('priority'), 'priority'),
            )
        )
    parts = [
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '</head><body class="issue-page">',
        '<header class="issue-header">',
        '<div class="issue-kicker">Active Dev · Requirement</div>',
        f'<h1>{html.escape(str(title))}</h1>',
        '<div class="issue-meta">' + ''.join(header_meta) + '</div>',
        '</header>',
    ]
    if background:
        parts.append('<details class="issue-context"><summary>类别背景</summary>')
        parts.append(_markdown(background))
        parts.append('</details>')
    if summary:
        parts.append('<nav class="issue-summary" aria-label="需求条目">')
        parts.extend(summary)
        parts.append('</nav>')
    if not items:
        parts.append('<p class="issue-empty">暂无需求条目。</p>')
    for item in items:
        item_id = html.escape(str(item.get('id')))
        compact = bool(item.get('compact'))
        article_class = 'issue-item issue-quick' if compact else 'issue-item'
        parts.append(f'<article class="{article_class}" id="{item_id}">')
        parts.append('<header class="issue-item-head">')
        parts.append(f'<h2><span class="issue-item-id">{item_id}</span> {html.escape(str(item.get("title") or ""))}</h2>')
        parts.append('<div class="issue-badges">')
        parts.append(_status_badge(item.get('status')))
        parts.append(_badge('', item.get('priority'), 'priority'))
        parts.append(_badge('owner', item.get('owner'), 'owner'))
        kind = str(item.get('kind') or '').strip()
        kind_label = KIND_LABELS.get(kind, '') or (item['sections'].get('type_label') or '').strip()
        if kind_label:
            css_kind = STATUS_RE.sub('', kind.lower()) or 'other'
            parts.append(f'<span class="issue-badge kind kind-{css_kind}">{html.escape(kind_label)}</span>')
        scope_labels = []
        for scope_id in (item.get('scopes') or []):
            row = catalog.get(str(scope_id))
            scope_labels.append(row['label'] if row else str(scope_id))
        if not scope_labels:
            raw_scope = (item['sections'].get('scope_label') or '').strip()
            scope_labels = [part.strip() for part in re.split(r'[/、,，]', raw_scope) if part.strip()]
        for label in scope_labels:
            parts.append(f'<span class="issue-badge scope">{html.escape(label)}</span>')
        parts.append('</div></header>')
        if compact:
            parts.append('<dl class="issue-quick-fields">')
            for key, label in (('context', '背景'), ('goal', '目标'), ('requirements', '需求'),
                               ('scope', '开发内容'), ('acceptance', '验收'), ('caveats', '注意')):
                value = item['sections'].get(key)
                if key == 'scope' and (value or '').strip() in ('', '待补充。', '待 agent 补充。'):
                    continue
                if value:
                    parts.append(f'<dt>{label}</dt><dd>{_markdown(value)}</dd>')
            parts.append('</dl>')
            for key, label in (('activity', '开发记录'), ('test_results', '测试结果'), ('review', '审核')):
                value = item['sections'].get(key)
                body = _markdown(value) if value else '<p class="issue-empty">未填写</p>'
                open_attr = ' open' if key == 'review' and (item.get('status') in ('done', 'review', 'in_review', 'changes_requested') or '通过' in (value or '')) else ''
                parts.append(f'<details class="issue-quick-details"{open_attr}><summary>{label}</summary>{body}</details>')
        else:
            for key in ('goal', 'requirements', 'scope', 'caveats', 'acceptance', 'test_results', 'activity', 'review'):
                label = SECTION_LABELS[key]
                css = 'issue-review' if key == 'review' else 'issue-section'
                parts.append(f'<section class="{css}" data-section="{key}">')
                parts.append(f'<h3>{html.escape(label)}</h3>')
                parts.append(_markdown(item['sections'].get(key, '')))
                parts.append('</section>')
        parts.append('</article>')
    parts.append('</body></html>')
    return ''.join(parts)


def issue_json(document_id, text):
    meta, _ = parse_frontmatter(text)
    return {
        'document_id': document_id,
        'platform': meta.get('platform'),
        'owner': meta.get('owner'),
        'category': meta.get('category'),
        'updated_at': meta.get('updated_at'),
        'background': parse_background(text),
        'review_policy': meta.get('review_policy'),
        'catalog': parse_catalog(text),
        'requirements': [
            {
                'id': item.get('id'),
                'title': item.get('title'),
                'status': item.get('status'),
                'priority': item.get('priority'),
                'owner': item.get('owner'),
                'review_round': item.get('review_round'),
                'reviewer': item.get('reviewer'),
                'reviewed_at': item.get('reviewed_at'),
                'kind': item.get('kind'),
                'scopes': item.get('scopes') or [],
                'compact': item.get('compact'),
                'sections': item.get('sections', {}),
            }
            for item in parse_items(text)
        ],
    }


def _touch_frontmatter(text, now):
    if re.search(r'^updated_at:.*$', text, re.M):
        return re.sub(r'^updated_at:.*$', f'updated_at: {now}', text, count=1, flags=re.M)
    lines = text.splitlines()
    if lines and lines[0].strip() == '---':
        for index in range(1, len(lines)):
            if lines[index].strip() == '---':
                lines.insert(index, f'updated_at: {now}')
                return '\n'.join(lines) + ('\n' if text.endswith('\n') else '')
    return text


def _bullets(value, checkbox=False):
    lines = []
    for raw in (value or '').splitlines():
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r'^[-*+]\s+', '', line)
        if checkbox and not re.match(r'^\[[ xX]\]\s+', line):
            line = '[ ] ' + line
        lines.append('  - ' + line)
    return '\n'.join(lines)


def _build_quick_block(item_id, title, goal, requirements, acceptance, caveats, priority,
                       author, now, kind='fix', scopes=(), scope_labels=(), context=''):
    meta = json.dumps({
        'id': item_id,
        'status': 'open',
        'priority': priority,
        'owner': None,
        'kind': kind,
        'scopes': list(scopes),
        'created_at': now,
        'updated_at': now,
    }, ensure_ascii=False, separators=(',', ':'))
    requirements_text = _bullets(requirements) or '  - 待补充。'
    acceptance_text = _bullets(acceptance, checkbox=True) or '  - 待补充。'
    scope_text = ' / '.join(scope_labels) if scope_labels else '未指定'
    return f'''## {item_id} {title}
<!-- ad:item {meta} -->

- 类型：{KIND_LABELS.get(kind, kind)}
- 范围：{scope_text}
- 背景：{context or '待补充。'}
- 目标：{goal or '待补充。'}
- 需求：
{requirements_text}
- 开发内容：待 agent 补充。
- 验收：
{acceptance_text}
- 注意：{caveats or '无'}

**开发记录**
- {now} — {author or 'livefile'}：通过 livefile 新建需求。

**测试结果**
- 未运行。

**审核**
- 未审核。

<!-- /ad:item -->
'''


def append_quick_item(path, *, title, goal='', requirements='', acceptance='', caveats='',
                      priority='P2', author='livefile', lock_path=None,
                      kind='fix', scopes=(), scope_labels=(), context=''):
    """Append one compact item to the master file under an exclusive lock.

    Only appends a new item; existing items are never rewritten. The caller
    validates that the path is an issue document under .agents/requirements/.
    """
    path = Path(path)
    lock_path = Path(lock_path) if lock_path else path.with_suffix(path.suffix + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(lock_path, 'a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            text = path.read_text(encoding='utf-8')
            items = parse_items(text)
            prefix = 'REQ'
            highest = 0
            for item in items:
                match = re.fullmatch(r'([A-Za-z]+)[-_](\d+)', str(item.get('id', '')))
                if match:
                    prefix = match.group(1)
                    highest = max(highest, int(match.group(2)))
            item_id = f'{prefix}-{highest + 1:03d}'
            now = datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
            block = _build_quick_block(item_id, title, goal, requirements, acceptance,
                                       caveats, priority, author, now,
                                       kind=kind, scopes=scopes, scope_labels=scope_labels,
                                       context=context)
            text = _touch_frontmatter(text, now)
            if not text.endswith('\n'):
                text += '\n'
            text = text.rstrip() + '\n\n' + block
            fd, temp_path = tempfile.mkstemp(dir=str(path.parent), prefix='.req-', suffix='.tmp')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    handle.write(text)
                os.chmod(temp_path, path.stat().st_mode & 0o777)
                os.replace(temp_path, path)
            finally:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            return {'id': item_id, 'title': title, 'status': 'open', 'priority': priority}
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
