import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from server import connect, register
from test_delivery import app_for, SERVICE

import document_types
import lifecycle


def write_requirement(path, status='open'):
    path.write_text(f'''---
schema: active-dev/requirements/v1
platform: demo
owner: tester
category: demo
---

## REQ-001 示例
<!-- ad:item {{"id":"REQ-001","status":"{status}","priority":"P2","owner":null}} -->
- 目标：示例。
- 需求：
  - 示例。
<!-- /ad:item -->
''', encoding='utf-8')


def test_infer_type():
    assert document_types.infer_type('a.md') == 'document'
    assert document_types.infer_type('a.html') == 'document'
    assert document_types.infer_type('a.pdf') == 'document'
    assert document_types.infer_type('a.pptx') == 'document'
    assert document_types.infer_type('a.png') == 'file'
    assert document_types.infer_type('a.mp4') == 'file'
    assert document_types.infer_type('a.tar') == 'file'


def test_requirement_status_aggregation(tmp_path):
    doc = tmp_path / 'req.md'
    write_requirement(doc, 'open')
    model = document_types.RequirementStatus()
    assert model.read({'path': str(doc)}) == 'open'
    write_requirement(doc, 'blocked')
    assert model.read({'path': str(doc)}) == 'blocked'
    write_requirement(doc, 'in_progress')
    assert model.read({'path': str(doc)}) == 'in_progress'
    write_requirement(doc, 'in_review')
    assert model.read({'path': str(doc)}) == 'in_review'
    write_requirement(doc, 'changes_requested')
    assert model.read({'path': str(doc)}) == 'changes_requested'
    write_requirement(doc, 'done')
    assert model.read({'path': str(doc)}) == 'done'


def test_document_status_frontmatter(tmp_path):
    doc = tmp_path / 'doc.md'
    doc.write_text('---\nstatus: draft\n---\n\n# Doc\n', encoding='utf-8')
    model = document_types.DocumentStatus()
    assert model.read({'path': str(doc)}) == 'draft'
    doc.write_text('# Doc\n', encoding='utf-8')
    assert model.read({'path': str(doc)}) is None


def test_file_status_staged():
    model = document_types.FileStatus()
    assert model.read({'lifecycle_state': 'active'}) == 'available'
    assert model.read({'lifecycle_state': 'staged'}) == 'staged'


def test_migration_adds_type_and_lifecycle_state(tmp_path):
    db = tmp_path / 'old.sqlite'
    with sqlite3.connect(db) as connection:
        connection.execute(
            'CREATE TABLE documents (id TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL, '
            'name TEXT NOT NULL, view_mode TEXT NOT NULL DEFAULT "native", '
            'doc_type TEXT NOT NULL DEFAULT "file", archived_at TEXT)'
        )
        connection.execute(
            'INSERT INTO documents(id,path,name,doc_type,archived_at) '
            "VALUES('a','/x/issue.md','issue.md','issue',NULL)"
        )
        connection.execute(
            'INSERT INTO documents(id,path,name,doc_type,archived_at) '
            "VALUES('b','/x/report.md','report.md','file',NULL)"
        )
        connection.execute(
            'INSERT INTO documents(id,path,name,doc_type,archived_at) '
            "VALUES('c','/x/shot.png','shot.png','file','2026-11-09T00:00:00Z')"
        )
    with connect(db) as connection:
        rows = {row['id']: row for row in connection.execute('SELECT * FROM documents')}
    assert rows['a']['type'] == 'requirement'
    assert rows['a']['lifecycle_state'] == 'active'
    assert rows['b']['type'] == 'document'
    assert rows['c']['type'] == 'file'
    assert rows['c']['lifecycle_state'] == 'staged'


def test_register_sets_type_expiry_and_lifecycle(tmp_path):
    db = tmp_path / 'db.sqlite'
    md = tmp_path / 'report.md'
    md.write_text('# Report\n', encoding='utf-8')
    document = register(db, md, type_key='document')
    assert document['type'] == 'document'
    assert document['doc_type'] == 'file'
    assert document['expiry_days'] == 20
    assert document['lifecycle_state'] == 'active'

    png = tmp_path / 'shot.png'
    png.write_bytes(b'\x89PNG\r\n\x1a\n')
    image = register(db, png, type_key='file')
    assert image['type'] == 'file'
    assert image['expiry_days'] == 20

    req = tmp_path / 'req.md'
    write_requirement(req)
    requirement = register(db, req, doc_type='issue')
    assert requirement['type'] == 'requirement'
    assert requirement['doc_type'] == 'issue'
    assert requirement['expiry_days'] == 0


def test_publish_cli_type_and_status_api(tmp_path):
    db = tmp_path / 'db.sqlite'
    req = tmp_path / 'req.md'
    write_requirement(req, 'done')
    cmd = [sys.executable, str(SERVICE), '--db', str(db), 'publish', str(req),
           '--host', '127.0.0.1', '--port', '5114', '--type', 'requirement']
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload['type'] == 'requirement'
    assert payload['doc_type'] == 'issue'

    client = app_for(db).test_client()
    types = json.loads(client.get('/api/types').data)['types']
    assert {row['key'] for row in types} == {'requirement', 'document', 'file'}
    status = json.loads(client.get('/api/documents/%s/status' % payload['id']).data)
    assert status['type'] == 'requirement'
    assert status['status'] == 'done'
    assert status['lifecycle_state'] == 'active'

    with connect(db) as connection:
        assert lifecycle.archive(connection, payload['id'], 'manual')
        row = connection.execute('SELECT lifecycle_state FROM documents WHERE id=?', (payload['id'],)).fetchone()
        assert row['lifecycle_state'] == 'staged'
        assert lifecycle.restore(connection, payload['id'])
        row = connection.execute('SELECT lifecycle_state FROM documents WHERE id=?', (payload['id'],)).fetchone()
        assert row['lifecycle_state'] == 'active'
