import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from server import connect, register
from test_delivery import app_for, SERVICE


def make_issue(tmp_path, *, include_goal=True):
    root = tmp_path / '.agents'
    requirements = root / 'requirements'
    evidence = root / 'evidence' / 'queue'
    requirements.mkdir(parents=True)
    evidence.mkdir(parents=True)
    (evidence / 'shot.png').write_bytes(b'\x89PNG\r\n\x1a\n' + b'0' * 32)
    goal = '- 问题：队列顺序错误\n- 期望结果：最新优先' if include_goal else '- 问题：'
    text = f'''---
schema: active-dev/requirements/v1
platform: demo
owner: example-user
category: 队列
updated_at: 2026-11-09T22:00:00+08:00
---

## 背景

测试类别背景：审核和 Diff 小修。

## 范围目录

<!-- ad:catalog:start -->
| ID | 范围 | 说明 | 代码位置 |
|---|---|---|---|
| review | 审核界面 | 审核意见和队列 | `review.vue` |
| diff | Diff 功能 | 对比和采用 | `diff.vue` |
| other | 其他 | 自由填写 | — |
<!-- ad:catalog:end -->

## REQ-001 修复队列排序
<!-- ad:item {{"id":"REQ-001","status":"open","priority":"P1","owner":null}} -->
### 1. 目标
{goal}

### 2. 需求
- R1: 按 id DESC 返回.

### 3. 开发内容
- 涉及 `tasks.py`.

### 4. 注意事项
- 兼容旧数据.

### 5. 验收标准
- [ ] AC1: 返回最新 id（验证：`curl ...`，预期：最新）
- [x] AC2: 旧数据不变

### 6. 测试结果
- 命令：`make test`；Exit code：0；结果：PASS

### 7. 开发记录
#### 2026-11-09 22:10 — agent-a
- 开发方案：改 ORDER BY.

### 8. 审核
- 审核人：reviewer
- 验收结果：AC1 ✅
- 截图：![截图](../evidence/queue/shot.png)
- 结论：通过
<!-- /ad:item -->
'''
    source = requirements / 'queue.md'
    source.write_text(text, encoding='utf-8')
    return source, evidence


def register_issue(db, source, evidence):
    return register(
        db, source,
        catalog_entry=('demo/queue.md', 'Demo Queue', 'Active Dev', 'demo'),
        doc_type='issue', extra_roots=[str(evidence)],
    )


def test_issue_view_render_and_api(tmp_path):
    source, evidence = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = register_issue(db, source, evidence)
    client = app_for(db).test_client()

    view = client.get('/view/%s/%s' % (item['id'], item['name']))
    assert view.status_code == 200
    assert b'issue' in view.data
    assert b'requirement-dialog' in view.data
    assert b'requirement-open' in view.data
    assert '审核界面'.encode() in view.data
    assert '类别背景'.encode() in view.data
    assert '表单不支持直接上传或粘贴'.encode() in view.data
    assert b'issue-refresh' in view.data

    rendered = client.get('/render/%s/%s' % (item['id'], item['name']))
    assert rendered.status_code == 200
    page = rendered.data.decode()
    assert 'issue-page' in page
    assert 'issue-review' in page
    assert 'REQ-001' in page
    assert '/asset/' in page and 'shot.png' in page
    assert 'schema: active-dev' not in page

    api = client.get('/api/issues/%s' % item['id'])
    assert api.status_code == 200
    payload = json.loads(api.data)
    assert payload['platform'] == 'demo'
    assert payload['requirements'][0]['id'] == 'REQ-001'
    assert payload['requirements'][0]['sections']['review']

    version = client.get('/api/issues/%s/version' % item['id'])
    assert version.status_code == 200
    assert len(json.loads(version.data)['source_hash']) == 64

    other = tmp_path / 'plain.md'
    other.write_text('# plain', encoding='utf-8')
    plain = register(db, other)
    assert client.get('/api/issues/%s' % plain['id']).status_code == 404


def test_issue_shows_active_dev_review_statuses(tmp_path):
    source, evidence = make_issue(tmp_path)
    text = source.read_text(encoding='utf-8').replace('"status":"open"', '"status":"in_review"')
    source.write_text(text, encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = register_issue(db, source, evidence)
    client = app_for(db).test_client()
    page = client.get('/render/%s/%s' % (item['id'], item['name'])).data.decode()
    assert '待审核' in page
    assert 'status-in_review' in page

    source.write_text(
        source.read_text(encoding='utf-8').replace('"status":"in_review"', '"status":"changes_requested"'),
        encoding='utf-8',
    )
    page = client.get('/render/%s/%s' % (item['id'], item['name'])).data.decode()
    assert '已退回修改' in page
    assert 'status-changes_requested' in page


def test_submission_roundtrip_and_comment_isolation(tmp_path):
    source, evidence = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = register_issue(db, source, evidence)
    client = app_for(db).test_client()
    origin = {'Origin': 'http://localhost'}

    created = client.post(
        '/api/requirements/%s/submissions' % item['id'],
        json={'item_id': 'REQ-001', 'section': 'test_results', 'text': '补充测试', 'author': 'human'},
        headers=origin,
    )
    assert created.status_code == 201
    submission_id = json.loads(created.data)['id']

    pending = client.get('/api/requirements/%s/submissions?status=pending' % item['id'])
    assert len(json.loads(pending.data)['submissions']) == 1

    applied = client.post(
        '/api/requirements/%s/submissions/%s/status' % (item['id'], submission_id),
        json={'status': 'applied', 'note': 'ok'}, headers=origin,
    )
    assert applied.status_code == 200
    assert client.get('/api/requirements/%s/submissions?status=pending' % item['id']).data == b'{"submissions":[]}\n'

    comment = client.post('/api/comments/%s' % item['id'], json={'author': 'human', 'text': 'normal'}, headers=origin)
    assert comment.status_code == 201
    comments = json.loads(client.get('/api/comments/%s' % item['id']).data)['comments']
    assert [row['text'] for row in comments] == ['normal']

    # Appending a test record or a development log must not stale a comment.
    text = source.read_text(encoding='utf-8')
    source.write_text(text.replace('结果：PASS', '结果：PASS\n- 追加：又跑了一遍'), encoding='utf-8')
    assert json.loads(client.get('/api/comments/%s' % item['id']).data)['comments'][0]['stale'] is False

    # Changing the requirement definition must stale it.
    source.write_text(text.replace('- 问题：队列顺序错误', '- 问题：队列顺序错误（改）'), encoding='utf-8')
    assert json.loads(client.get('/api/comments/%s' % item['id']).data)['comments'][0]['stale'] is True


def test_issue_publish_cli_sets_type(tmp_path):
    source, _ = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    cmd = [sys.executable, str(SERVICE), '--db', str(db), 'publish', str(source),
           '--host', '127.0.0.1', '--port', '5114', '--type', 'issue']
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload['doc_type'] == 'issue'
    with connect(db) as connection:
        assert connection.execute('SELECT doc_type FROM documents').fetchone()['doc_type'] == 'issue'


def test_republish_without_type_keeps_issue(tmp_path):
    source, evidence = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    register_issue(db, source, evidence)
    register(db, source)
    with connect(db) as connection:
        assert connection.execute('SELECT doc_type FROM documents').fetchone()['doc_type'] == 'issue'


def test_create_requirement_item_appends_compact_item(tmp_path):
    source, evidence = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = register_issue(db, source, evidence)
    client = app_for(db).test_client()
    origin = {'Origin': 'http://localhost'}

    created = client.post(
        '/api/requirements/%s/items' % item['id'],
        json={
            'title': '测试新需求',
            'goal': '减少重复点击。',
            'requirements': '提交成功后进入下一例\n失败时保留输入',
            'acceptance': '成功进入下一例\n失败不跳转',
            'caveats': '不改提交语义',
            'context': '审核页 /review，提交后停留。',
            'kind': 'fix',
            'scopes': ['review'],
            'priority': 'P1',
        },
        headers=origin,
    )
    assert created.status_code == 201, created.data
    payload = json.loads(created.data)
    assert payload['item']['id'] == 'REQ-002'
    assert payload['url'].endswith('#REQ-002')

    text = source.read_text(encoding='utf-8')
    assert '## REQ-002 测试新需求' in text
    assert '- 类型：修复' in text
    assert '- 范围：审核界面' in text
    assert '- 背景：审核页 /review，提交后停留。' in text
    assert '- 目标：减少重复点击。' in text
    assert '- 需求：' in text
    assert '**开发记录**' in text
    assert '通过 livefile 新建需求' in text

    api = json.loads(client.get('/api/issues/%s' % item['id']).data)
    assert [row['id'] for row in api['requirements']] == ['REQ-001', 'REQ-002']

    rendered = client.get('/render/%s/%s' % (item['id'], item['name']))
    assert rendered.status_code == 200
    assert b'REQ-002' in rendered.data
    assert b'issue-quick' in rendered.data


def test_create_requirement_validates_input(tmp_path):
    source, evidence = make_issue(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = register_issue(db, source, evidence)
    client = app_for(db).test_client()
    origin = {'Origin': 'http://localhost'}

    assert client.post('/api/requirements/%s/items' % item['id'],
                       json={'title': 'only title'}, headers=origin).status_code == 400
    assert client.post('/api/requirements/%s/items' % item['id'],
                       json={'title': ''}, headers=origin).status_code == 400
    assert client.post('/api/requirements/%s/items' % item['id'],
                       json={'title': 'x', 'goal': 'y'}, headers={'Origin': 'http://evil.test'}).status_code == 403
    assert client.post('/api/requirements/%s/items' % item['id'],
                       json={'title': 'x', 'goal': '<!-- /ad:item -->'}, headers=origin).status_code == 400
    assert client.post('/api/requirements/%s/items' % item['id'],
                       json={'title': 'x', 'goal': 'y', 'kind': 'fix', 'scopes': ['nope']},
                       headers=origin).status_code == 400

    other = tmp_path / 'plain.md'
    other.write_text('# plain', encoding='utf-8')
    plain = register(db, other)
    assert client.post('/api/requirements/%s/items' % plain['id'],
                       json={'title': 'x', 'goal': 'y'}, headers=origin).status_code == 404


def test_compact_item_renders_without_repeated_sections(tmp_path):
    source = tmp_path / 'quick.md'
    source.write_text('''---
schema: active-dev/requirements/v1
platform: demo
owner: example-user
category: quick
updated_at: 2026-11-10T00:00:00+08:00
---

## QAFIX-001 快速修复
<!-- ad:item {"id":"QAFIX-001","status":"open","priority":"P2","owner":null} -->
- 目标：减少重复点击。
- 需求：
  - 提交后进入下一例。
- 验收：
  - [ ] 成功进入下一例。
- 注意：无。

**开发记录**
- 2026-11-10 — Copilot：登记。

**测试结果**
- 未运行。

**审核**
- 未审核。
<!-- /ad:item -->
''', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = register(db, source, doc_type='issue')
    rendered = app_for(db).test_client().get('/render/%s/%s' % (item['id'], item['name']))
    assert rendered.status_code == 200
    page = rendered.data
    assert b'issue-quick-fields' in page
    assert b'issue-quick-details' in page
    assert '减少重复点击'.encode() in page
    assert b'issue-section' not in page


def test_issue_without_items_is_readable(tmp_path):
    source = tmp_path / 'empty.md'
    source.write_text('---\nplatform: demo\nowner: example-user\ncategory: empty\n---\n\n暂无。\n', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = register(db, source, doc_type='issue')
    client = app_for(db).test_client()
    rendered = client.get('/render/%s/%s' % (item['id'], item['name']))
    assert rendered.status_code == 200
    assert b'issue-empty' in rendered.data
    assert json.loads(client.get('/api/issues/%s' % item['id']).data)['requirements'] == []
