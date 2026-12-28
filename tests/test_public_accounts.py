"""Public-edition account gate: the only way in is a local account.

Covers the flows the public README promises:
- anonymous visitors see nothing (pages redirect to login, APIs 401);
- an administrator is created with the CLI-side helpers (same code path as
  `livefile init` / `livefile user add`);
- self-registration creates a regular account;
- a signed-in user can read a published document and comment with an
  anchored selection; a regular account cannot open admin surfaces.
"""
import re

import pytest

import server


@pytest.fixture()
def app_ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'SECURITY_FILE', tmp_path / 'security.json')
    data = server.load_security()
    server.set_admin_password(data, 'admin', 'admin-pass-123')
    data['session_secret'] = 'test-secret'
    server.save_security(data)
    db = tmp_path / 'hub.sqlite3'
    app = server.create_app(str(db), ['localhost', '127.0.0.1'])
    app.config.update(TESTING=True)
    return app, db


def login(client, user, password):
    page = client.get('/login')
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    return client.post('/login', data={'user': user, 'password': password, 'csrf': csrf})


def register(client, user, password):
    page = client.get('/register')
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    return client.post('/register', data={
        'user': user, 'password': password, 'confirm': password, 'csrf': csrf})


def test_anonymous_sees_nothing(app_ctx):
    app, _db = app_ctx
    client = app.test_client()
    home = client.get('/', headers={'Accept': 'text/html'})
    assert home.status_code == 302 and '/login' in home.headers['Location']
    api = client.get('/api/comments/whatever', headers={'Accept': 'application/json'})
    assert api.status_code == 401
    assert client.get('/register').status_code == 200


def test_register_login_read_and_comment(app_ctx, tmp_path):
    app, db = app_ctx
    doc = tmp_path / 'demo.md'
    doc.write_text('# 演示文档\n\n这是一段可以批注的文字。\n', encoding='utf-8')
    server.register(str(db), str(doc),
                    catalog_entry=('demo.md', '演示文档', '演示', '示例'))

    client = app.test_client()
    assert register(client, 'reader1', 'reader-pass-123').status_code == 302
    assert login(client, 'reader1', 'reader-pass-123').status_code == 302
    assert client.get('/').status_code == 200

    with server.database(str(db)) as conn:
        doc_id = conn.execute('SELECT id FROM documents').fetchone()['id']
    view = client.get('/view/demo.md')
    assert view.status_code == 200

    import json as _json
    with server.database(str(db)) as conn:
        row = conn.execute('SELECT * FROM documents WHERE id=?', (doc_id,)).fetchone()
    source_hash = server.document_hash(dict(row))
    posted = client.post('/api/comments/%s' % doc_id,
                         data=_json.dumps({
                             'text': '这句写得清楚',
                             'source_hash': source_hash,
                             'anchor': {'exact': '这是一段可以批注的文字', 'prefix': '', 'suffix': ''},
                         }),
                         content_type='application/json',
                         headers={'Origin': 'http://localhost'})
    assert posted.status_code in (200, 201), posted.get_data(as_text=True)
    listed = client.get('/api/comments/%s' % doc_id)
    comments = listed.get_json()['comments']
    assert any(c['text'] == '这句写得清楚' and c['author'] == 'reader1' for c in comments)
    anchored = [c for c in comments if c.get('anchor')]
    assert anchored and anchored[0]['anchor']['exact'] == '这是一段可以批注的文字'


def test_regular_user_is_not_admin(app_ctx):
    app, _db = app_ctx
    client = app.test_client()
    assert register(client, 'reader2', 'reader-pass-123').status_code == 302
    assert login(client, 'reader2', 'reader-pass-123').status_code == 302
    assert client.get('/staging').status_code == 403
    assert client.get('/access-stats').status_code == 403

    admin_client = app.test_client()
    assert login(admin_client, 'admin', 'admin-pass-123').status_code == 302
    assert admin_client.get('/staging').status_code == 200
    assert admin_client.get('/access-stats').status_code == 200


def test_wrong_password_rejected(app_ctx):
    app, _db = app_ctx
    client = app.test_client()
    assert login(client, 'admin', 'nope-nope').status_code == 401
    assert client.get('/', headers={'Accept': 'text/html'}).status_code == 302
    assert client.get('/api/comments/x').status_code == 401
