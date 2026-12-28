from pathlib import Path
import sqlite3

from server import register_alias
from test_delivery import app_for, publish


def _doc(db, tmp_path, name, alias='demo/one.md', project='Demo', category='AR'):
    source = tmp_path / f'{name}.md'
    source.write_text(f'# {name}\n\nbody', encoding='utf-8')
    item = publish(db, source)
    register_alias(db, alias, item['id'], name, project, category)
    return item


def _post(client, path, body=None):
    return client.post(path, json=body or {}, headers={'Origin': 'http://localhost'})


def test_pin_moves_card_first_and_shows_icon(tmp_path):
    db = tmp_path / 'db.sqlite'
    one = _doc(db, tmp_path, 'One', 'demo/one.md')
    two = _doc(db, tmp_path, 'Two', 'demo/two.md')
    client = app_for(db).test_client()

    response = _post(client, f'/api/cards/{two["id"]}/pin',
                     {'project': 'Demo', 'category': 'AR', 'pinned': True})
    assert response.status_code == 200 and response.json['pinned'] is True

    page = client.get('/').data.decode()
    assert page.index(f'data-document-id="{two["id"]}"') < page.index(f'data-document-id="{one["id"]}"')
    assert f'data-document-id="{two["id"]}" data-project="Demo"' in page
    assert 'class="pin"' in page
    assert page.count('data-pinned="1"') == 1

    response = _post(client, f'/api/cards/{two["id"]}/pin',
                     {'project': 'Demo', 'category': 'AR', 'pinned': False})
    assert response.status_code == 200
    page = client.get('/').data.decode()
    assert page.index(f'data-document-id="{one["id"]}"') < page.index(f'data-document-id="{two["id"]}"')
    assert 'data-pinned="1"' not in page


def test_pin_replaces_the_previous_pin_in_same_scope(tmp_path):
    db = tmp_path / 'db.sqlite'
    one = _doc(db, tmp_path, 'One', 'demo/one.md')
    two = _doc(db, tmp_path, 'Two', 'demo/two.md')
    client = app_for(db).test_client()
    assert _post(client, f'/api/cards/{one["id"]}/pin',
                 {'project': 'Demo', 'category': 'AR'}).status_code == 200
    assert _post(client, f'/api/cards/{two["id"]}/pin',
                 {'project': 'Demo', 'category': 'AR'}).status_code == 200
    page = client.get('/').data.decode()
    assert page.count('data-pinned="1"') == 1
    assert page.index(f'data-document-id="{two["id"]}"') < page.index(f'data-document-id="{one["id"]}"')


def test_archive_and_restore_from_card_api(tmp_path):
    db = tmp_path / 'db.sqlite'
    item = _doc(db, tmp_path, 'Doc', 'demo/doc.md')
    client = app_for(db).test_client()
    assert _post(client, f'/api/cards/{item["id"]}/archive').status_code == 200
    assert b'demo/doc.md' not in client.get('/').data
    assert b'demo/doc.md' in client.get('/staging').data

    assert _post(client, f'/api/cards/{item["id"]}/restore').status_code == 200
    assert b'demo/doc.md' in client.get('/').data
    assert b'demo/doc.md' not in client.get('/staging').data


def test_days_api_and_scope_validation(tmp_path):
    db = tmp_path / 'db.sqlite'
    item = _doc(db, tmp_path, 'Doc', 'demo/doc.md', 'Demo', 'AR')
    client = app_for(db).test_client()
    assert _post(client, f'/api/cards/{item["id"]}/days', {'days': 5}).status_code == 200
    with sqlite3.connect(db) as connection:
        assert connection.execute(
            'select expiry_days from documents where id=?', (item['id'],)
        ).fetchone()[0] == 5

    assert _post(client, f'/api/cards/{item["id"]}/days', {'days': 0}).status_code == 400
    assert _post(client, f'/api/cards/{item["id"]}/pin',
                 {'project': 'Other', 'category': 'AR'}).status_code == 400
    assert _post(client, '/api/cards/not-a-document/archive').status_code == 404


def test_card_actions_reject_missing_or_foreign_origin(tmp_path):
    db = tmp_path / 'db.sqlite'
    item = _doc(db, tmp_path, 'Origin', 'demo/origin.md')
    client = app_for(db).test_client()
    path = f'/api/cards/{item["id"]}/archive'

    assert client.post(path, json={}).status_code == 403
    assert client.post(path, json={}, headers={'Origin': 'http://evil.test'}).status_code == 403
    assert client.post(path, json={}, headers={'Origin': 'http://localhost'}).status_code == 200
