import base64
import json
import sqlite3
from pathlib import Path

from server import connect, register
from test_delivery import app_for

import lifecycle


def requirement_doc(path):
    path.write_text('''---
schema: active-dev/requirements/v1
platform: demo
owner: tester
category: demo
---

## REQ-001 示例需求
<!-- ad:item {"id":"REQ-001","status":"open","priority":"P2","owner":null} -->
- 目标：示例。
- 需求：
  - 示例。
<!-- /ad:item -->
''', encoding='utf-8')


def register_doc(db, path, type_key, alias, title, project='Demo', category='Docs'):
    return register(db, path, catalog_entry=(alias, title, project, category), type_key=type_key)


def test_type_filtered_catalog_and_staging(tmp_path):
    db = tmp_path / 'db.sqlite'
    req = tmp_path / 'req.md'
    requirement_doc(req)
    req_item = register_doc(db, req, 'requirement', 'demo/requirements/req.md', '示例需求',
                            project='Demo', category='需求')
    doc = tmp_path / 'report.md'
    doc.write_text('# Report\n', encoding='utf-8')
    doc_item = register_doc(db, doc, 'document', 'demo/docs/report.md', '示例文档')
    image = tmp_path / 'shot.png'
    image.write_bytes(b'\x89PNG\r\n\x1a\n')
    file_item = register_doc(db, image, 'file', 'demo/files/shot.png', '示例文件')

    client = app_for(db).test_client()
    requirement_page = client.get('/?type=requirement')
    assert requirement_page.status_code == 200
    assert b'REQ-001' not in requirement_page.data  # cards render titles, not item ids
    assert '示例需求'.encode() in requirement_page.data
    assert '示例文档'.encode() not in requirement_page.data
    assert '需求'.encode() in requirement_page.data and '文档'.encode() in requirement_page.data

    document_page = client.get('/?type=document')
    assert '示例文档'.encode() in document_page.data
    assert '示例需求'.encode() not in document_page.data

    file_page = client.get('/?type=file')
    assert '示例文件'.encode() in file_page.data
    assert client.get('/?type=requirement&sort=status').status_code == 200
    assert client.get('/?type=file&sort=size').status_code == 200

    with connect(db) as connection:
        assert lifecycle.archive(connection, req_item['id'], 'manual')
    staged = client.get('/staging?type=requirement')
    assert staged.status_code == 200
    assert '示例需求'.encode() in staged.data
    assert '示例文档'.encode() not in staged.data
    assert client.get('/staging?type=document').status_code == 200


def test_move_api_changes_type_tags_and_audit(tmp_path):
    db = tmp_path / 'db.sqlite'
    doc = tmp_path / 'report.md'
    doc.write_text('# Report\n', encoding='utf-8')
    item = register_doc(db, doc, 'document', 'demo/docs/report.md', '示例文档')
    client = app_for(db).test_client()
    # Moving is an administrator action, so the request carries the admin
    # credentials the test security file installs.
    admin = {'Origin': 'http://localhost',
             'Authorization': 'Basic ' + base64.b64encode(b'admin:secret').decode()}

    # A regular account is refused: switch this client from the fixture's
    # admin session to a registered reader first.
    import re as _re
    client.post('/logout')
    page = client.get('/register')
    csrf = _re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    assert client.post('/register', data={
        'user': 'reader1', 'password': 'reader-pass-123',
        'confirm': 'reader-pass-123', 'csrf': csrf}).status_code == 302
    page = client.get('/login')
    csrf = _re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    assert client.post('/login', data={
        'user': 'reader1', 'password': 'reader-pass-123', 'csrf': csrf}).status_code == 302
    refused = client.post(
        '/api/documents/%s/move' % item['id'], json={'type': 'file'},
        headers={'Origin': 'http://localhost'},
    )
    assert refused.status_code == 403, refused.data

    moved = client.post(
        '/api/documents/%s/move' % item['id'],
        json={'type': 'file', 'tags': ['RVG', 'experiment'], 'actor': 'tester', 'note': 'reclassify'},
        headers=admin,
    )
    assert moved.status_code == 200, moved.data
    payload = json.loads(moved.data)['document']
    assert payload['type'] == 'file'
    assert payload['doc_type'] == 'file'
    assert payload['expiry_days'] == 20

    with connect(db) as connection:
        tags = [row['name'] for row in connection.execute(
            'SELECT name FROM document_tags WHERE document_id=? ORDER BY name', (item['id'],)
        )]
        event = connection.execute('SELECT * FROM document_events WHERE document_id=?', (item['id'],)).fetchone()
    assert 'RVG' in tags and 'experiment' in tags
    assert event['from_type'] == 'document' and event['to_type'] == 'file'
    # The request body's actor is ignored; the server records its own identity.
    assert event['actor'] == 'admin'
    audit = connection.execute(
        'SELECT action, actor, target FROM audit_events ORDER BY id DESC LIMIT 1').fetchone()
    assert audit['action'] == 'document.move'
    assert audit['actor'] == 'admin'
    assert audit['target'] == str(item['id'])

    bad = client.post('/api/documents/%s/move' % item['id'], json={'type': 'nope'}, headers=admin)
    assert bad.status_code == 400
    assert client.post('/api/documents/%s/move' % item['id'], json={'type': 'file'}).status_code == 403


def test_type_tag_catalog_api(tmp_path):
    db = tmp_path / 'db.sqlite'
    doc = tmp_path / 'report.md'
    doc.write_text('# Report\n', encoding='utf-8')
    register_doc(db, doc, 'document', 'demo/docs/report.md', '示例文档', project='RVG', category='Docs')
    client = app_for(db).test_client()
    tags = json.loads(client.get('/api/types/document/tags').data)['tags']
    assert any(tag['label'] in ('RVG', 'Demo') for tag in tags)

    added = client.post(
        '/api/types/document/tags',
        json={'key': 'architecture', 'label': 'Architecture', 'description': '设计'},
        headers={'Origin': 'http://localhost'},
    )
    assert added.status_code == 201
    tags = json.loads(client.get('/api/types/document/tags').data)['tags']
    assert any(tag['tag_key'] == 'architecture' for tag in tags)


def test_directory_bundle_is_read_only_and_contained(tmp_path):
    root = tmp_path / 'bundle'
    root.mkdir()
    (root / 'a.txt').write_text('hello', encoding='utf-8')
    (root / 'b.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    outside = tmp_path / 'secret.txt'
    outside.write_text('secret', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = register_doc(db, root, 'file', 'demo/files/bundle', 'Bundle')
    assert item['view_mode'] == 'directory'
    client = app_for(db).test_client()

    view = client.get('/view/%s/%s' % (item['id'], item['name']))
    assert view.status_code == 200
    assert 'directory'.encode() in view.data
    assert b'allow-top-navigation-by-user-activation' in view.data
    listing = client.get('/directory/%s/%s' % (item['id'], item['name']))
    assert listing.status_code == 200
    assert b'a.txt' in listing.data and b'b.png' in listing.data
    assert b'href="/?type=file"' in listing.data
    assert b'target="_top"' in listing.data
    assert b'target="_blank"' in listing.data
    assert client.get('/directory-file/%s/a.txt' % item['id']).data == b'hello'
    assert client.get('/directory-file/%s/../secret.txt' % item['id']).status_code == 404
