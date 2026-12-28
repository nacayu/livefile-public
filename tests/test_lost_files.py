"""Lost-file inventory: original path/name discovery and restore flow."""

from __future__ import annotations

import sqlite3

from test_delivery import app_for, publish
from test_sweep_missing import _alias, _backdate_marker

import lifecycle
from server import connect


def _lost(db):
    with connect(db) as connection:
        return lifecycle.lost_documents(connection)


def test_lost_inventory_keeps_original_path_and_name(tmp_path):
    source = tmp_path / 'ar-demo.md'
    source.write_text('# AR Demo\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'cosmos3/ar/ar-demo.md', item, 'AR Demo', 'Cosmos3', 'Design')
    source.unlink()

    with connect(db) as connection:
        lifecycle.sweep_missing(connection)
    items = _lost(db)
    assert len(items) == 1
    lost = items[0]
    assert lost['document_id'] == item['id']
    assert lost['name'] == 'ar-demo.md'
    assert lost['path'] == str(source)
    assert lost['search_root'] == str(tmp_path)
    assert lost['search_name'] == 'ar-demo.md'
    assert lost['state'] == 'missing'
    assert lost['source_status'] == 'missing'
    assert lost['alias'] == 'cosmos3/ar/ar-demo.md'


def test_lost_page_and_api_expose_agent_fields(tmp_path):
    source = tmp_path / 'gone.md'
    source.write_text('# Gone\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/gone.md', item, 'Gone doc', 'Demo', 'Guide')
    source.unlink()

    client = app_for(db).test_client()
    catalog = client.get('/')
    assert catalog.status_code == 200
    assert b'/lost' in catalog.data
    page = client.get('/lost')
    assert page.status_code == 200
    assert b'demo/gone.md' in page.data
    assert str(source).encode() in page.data
    assert b'gone.md' in page.data

    api = client.get('/api/lost')
    assert api.status_code == 200
    payload = api.get_json()
    assert payload['count'] == 1
    assert payload['documents'][0]['path'] == str(source)
    assert payload['documents'][0]['search_name'] == 'gone.md'


def test_staged_lost_file_restores_after_source_returns(tmp_path):
    source = tmp_path / 'returned.md'
    source.write_text('# Returned\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/returned.md', item, 'Returned doc', 'Demo', 'Guide')
    source.unlink()
    _backdate_marker(db, item['id'], hours=25)
    with connect(db) as connection:
        lifecycle.sweep_missing(connection)

    source.write_text('# Returned\n\nbody restored', encoding='utf-8')
    client = app_for(db).test_client()
    catalog = client.get('/')
    assert catalog.status_code == 200
    assert b'/lost' in catalog.data
    page = client.get('/lost')
    assert page.status_code == 200
    assert b'returned.md' in page.data
    assert '恢复'.encode() in page.data

    restored = client.post(
        '/staging/' + item['id'] + '/restore',
        headers={'Origin': 'http://localhost'},
    )
    assert restored.status_code == 302
    with sqlite3.connect(db) as connection:
        archived, reason = connection.execute(
            'select archived_at, archive_reason from documents where id=?',
            (item['id'],),
        ).fetchone()
    assert archived is None and reason is None
    assert _lost(db) == []
