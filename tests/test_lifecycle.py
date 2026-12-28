from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from server import connect, register_alias
from test_delivery import app_for, publish
from lifecycle import (
    MAX_DAYS, archive, counts, parse_ts, remaining_days, renew, restore, set_days,
)


def _set_old(db, document_id, days=30, expiry=20):
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec='seconds')
    with sqlite3.connect(db) as connection:
        connection.execute(
            'update documents set registered_at=?, last_opened_at=NULL, expiry_days=? where id=?',
            (old, expiry, document_id),
        )


def _alias(db, alias, item, title='Doc', project='Demo', category='Guide'):
    register_alias(db, alias, item['id'], title, project, category)


def test_expired_document_moves_to_staging_and_restores(tmp_path):
    source = tmp_path / 'ar-demo.md'
    source.write_text('# RVG AR Demo\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'cosmos3/ar/ar-demo.md', item, 'RVG AR Demo', 'Cosmos3', 'Design')
    _set_old(db, item['id'], days=30, expiry=20)

    client = app_for(db).test_client()
    catalog = client.get('/')
    assert catalog.status_code == 200
    assert b'cosmos3/ar/ar-demo.md' not in catalog.data

    staging = client.get('/staging')
    assert staging.status_code == 200
    assert b'cosmos3/ar/ar-demo.md' in staging.data
    assert b'RVG AR Demo' in staging.data
    assert b'class="tag"' in staging.data
    assert '架构与设计'.encode() in staging.data

    with sqlite3.connect(db) as connection:
        assert connection.execute(
            'select archived_at, archive_reason from documents where id=?', (item['id'],)
        ).fetchone()[0] is not None

    restored = client.post(
        '/staging/' + item['id'] + '/restore',
        headers={'Origin': 'http://localhost'},
    )
    assert restored.status_code == 302
    assert b'cosmos3/ar/ar-demo.md' in client.get('/').data
    with sqlite3.connect(db) as connection:
        archived, reason, opened = connection.execute(
            'select archived_at, archive_reason, last_opened_at from documents where id=?',
            (item['id'],),
        ).fetchone()
    assert archived is None and reason is None and opened is not None


def test_view_touches_last_opened_but_render_does_not(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item, 'Doc', 'Demo', 'Guide')
    _set_old(db, item['id'], days=10, expiry=20)

    client = app_for(db).test_client()
    assert client.get('/render/' + item['id'] + '/doc.md').status_code == 200
    with sqlite3.connect(db) as connection:
        assert connection.execute(
            'select last_opened_at from documents where id=?', (item['id'],)
        ).fetchone()[0] is None

    assert client.get('/view/demo/doc.md').status_code == 200
    with sqlite3.connect(db) as connection:
        opened = connection.execute(
            'select last_opened_at from documents where id=?', (item['id'],)
        ).fetchone()[0]
    assert opened is not None


def test_per_document_countdown_and_manual_archive(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item, 'Doc', 'Demo', 'Guide')

    with connect(db) as connection:
        assert set_days(connection, item['id'], 5) is True
        row = connection.execute(
            'select registered_at, last_opened_at, expiry_days, archived_at from documents where id=?',
            (item['id'],),
        ).fetchone()
        assert remaining_days(row) == 5
        with pytest.raises(ValueError):
            set_days(connection, item['id'], 0)
        assert archive(connection, item['id'], 'manual') is True
        assert connection.execute(
            'select archived_at from documents where id=?', (item['id'],)
        ).fetchone()[0] is not None
        assert counts(connection)['staged'] == 1
        assert restore(connection, item['id']) is True
        assert counts(connection)['active'] == 1


OLD_OPENED = '2020-01-01T00:00:00+00:00'


def _set_renew_state(db, document_id, expiry=33, open_count=7):
    with sqlite3.connect(db) as connection:
        connection.execute(
            'update documents set last_opened_at=?, expiry_days=?, open_count=? where id=?',
            (OLD_OPENED, expiry, open_count, document_id),
        )


def _seed_document_references(db, document_id):
    with sqlite3.connect(db) as connection:
        connection.execute(
            'insert into comments(document_id, author, text, source_hash, created_at) '
            'values(?,?,?,?,?)',
            (document_id, 'reviewer', 'keep me', 'hash', OLD_OPENED),
        )


def test_renew_active_document_refreshes_last_opened_only(tmp_path):
    source = tmp_path / 'renew.md'
    source.write_text('# Renew\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/renew.md', item, 'Renew', 'Demo', 'Guide')
    _seed_document_references(db, item['id'])
    _set_renew_state(db, item['id'])

    with connect(db) as connection:
        before = connection.execute(
            'select id, name, path, last_opened_at, expiry_days, open_count, archived_at '
            'from documents where id=?',
            (item['id'],),
        ).fetchone()
        assert renew(connection, item['id']) is True
        after = connection.execute(
            'select id, name, path, last_opened_at, expiry_days, open_count, archived_at '
            'from documents where id=?',
            (item['id'],),
        ).fetchone()

    assert after['last_opened_at'] != OLD_OPENED
    renewed = parse_ts(after['last_opened_at'])
    assert renewed is not None
    assert abs((datetime.now(timezone.utc) - renewed).total_seconds()) < 120
    for column in ('id', 'name', 'path', 'expiry_days', 'open_count', 'archived_at'):
        assert after[column] == before[column]
    assert after['expiry_days'] == 33
    assert after['open_count'] == 7

    with sqlite3.connect(db) as connection:
        connection.row_factory = sqlite3.Row
        alias = connection.execute(
            'select document_id, title from aliases where alias=?', ('demo/renew.md',)
        ).fetchone()
        assert alias['document_id'] == item['id']
        assert alias['title'] == 'Renew'
        assert connection.execute(
            'select count(*) from comments where document_id=?', (item['id'],)
        ).fetchone()[0] == 1


def test_renew_with_days_updates_expiry_days(tmp_path):
    source = tmp_path / 'renew-days.md'
    source.write_text('# Renew Days', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _set_renew_state(db, item['id'], expiry=33)

    with connect(db) as connection:
        assert renew(connection, item['id'], 5) is True
        row = connection.execute(
            'select last_opened_at, expiry_days from documents where id=?', (item['id'],)
        ).fetchone()
    assert row['expiry_days'] == 5
    assert row['last_opened_at'] != OLD_OPENED


def test_renew_rejects_invalid_days(tmp_path):
    source = tmp_path / 'renew-bad.md'
    source.write_text('# Renew Bad', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _set_renew_state(db, item['id'], expiry=33)

    with connect(db) as connection:
        for bad in (0, -1, MAX_DAYS + 1):
            with pytest.raises(ValueError):
                renew(connection, item['id'], bad)
        row = connection.execute(
            'select last_opened_at, expiry_days from documents where id=?', (item['id'],)
        ).fetchone()
    assert row['last_opened_at'] == OLD_OPENED
    assert row['expiry_days'] == 33


def test_renew_staged_and_missing_return_false_without_changes(tmp_path):
    source = tmp_path / 'renew-staged.md'
    source.write_text('# Renew Staged', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _set_renew_state(db, item['id'], expiry=33)

    with connect(db) as connection:
        assert archive(connection, item['id']) is True
        assert renew(connection, item['id']) is False
        assert renew(connection, item['id'], 5) is False
        staged = connection.execute(
            'select archived_at, last_opened_at, expiry_days from documents where id=?',
            (item['id'],),
        ).fetchone()
        assert staged['archived_at'] is not None
        assert staged['last_opened_at'] == OLD_OPENED
        assert staged['expiry_days'] == 33
        assert renew(connection, 'missing-id') is False
        assert renew(connection, 'missing-id', 5) is False
        assert connection.execute('select count(*) from documents').fetchone()[0] == 1


def test_bulk_restore_from_staging(tmp_path):
    db = tmp_path / 'db.sqlite'
    one = tmp_path / 'one.md'; one.write_text('# One', encoding='utf-8')
    two = tmp_path / 'two.md'; two.write_text('# Two', encoding='utf-8')
    first = publish(db, one)
    second = publish(db, two)
    _alias(db, 'demo/one.md', first, 'One', 'Demo', 'AR')
    _alias(db, 'demo/two.md', second, 'Two', 'Demo', 'AR')
    with connect(db) as connection:
        archive(connection, first['id'])
        archive(connection, second['id'])
    client = app_for(db).test_client()
    assert client.get('/').data.count(b'demo/one.md') == 0
    assert client.get('/staging').status_code == 200
    response = client.post('/staging/restore-all', headers={'Origin': 'http://localhost'})
    assert response.status_code == 302
    page = client.get('/').data
    assert b'demo/one.md' in page and b'demo/two.md' in page
    assert b'class="masthead-link" href="/staging"' in page


def test_catalog_shows_countdown_badge(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item, 'Doc', 'Demo', 'Guide')
    catalog = app_for(db).test_client().get('/')
    assert catalog.status_code == 200
    assert b'class="countdown"' in catalog.data
    assert '剩余'.encode() in catalog.data


def test_staging_restore_requires_same_origin(tmp_path):
    db = tmp_path / 'db.sqlite'
    client = app_for(db).test_client()

    assert client.post('/staging/restore-all').status_code == 403
    assert client.post('/staging/restore-all',
                       headers={'Origin': 'http://evil.test'}).status_code == 403
    assert client.post('/staging/restore-all',
                       headers={'Origin': 'http://localhost'}).status_code == 302
