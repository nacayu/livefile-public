import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from test_delivery import SERVICE, app_for, publish

import lifecycle
import server
from lifecycle import (
    drop_dead_previews,
    mark_missing_sites,
    source_status,
    sweep_missing,
)
from server import connect, load_public_aliases, prune_public_aliases, register_alias, save_public_aliases


def _alias(db, alias, item, title='Doc', project='Demo', category='Guide'):
    register_alias(db, alias, item['id'], title, project, category)


def _backdate_marker(db, document_id, hours):
    stamp = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec='seconds')
    with sqlite3.connect(db) as connection:
        connection.execute(
            'update documents set source_missing_since=? where id=?', (stamp, document_id)
        )


def _row(db, document_id):
    with sqlite3.connect(db) as connection:
        return connection.execute(
            'select archived_at, archive_reason, lifecycle_state, source_missing_since '
            'from documents where id=?', (document_id,)
        ).fetchone()


def test_source_status_matches_reader_expectations(tmp_path):
    plain = tmp_path / 'doc.md'
    plain.write_text('# Doc', encoding='utf-8')
    assert source_status(str(plain)) == 'ok'
    assert source_status(str(tmp_path)) == 'ok'
    assert source_status(str(tmp_path / 'gone.md')) == 'missing'

    link = tmp_path / 'link.md'
    link.symlink_to(plain)
    assert source_status(str(link)) == 'changed'

    fifo = tmp_path / 'pipe'
    os.mkfifo(fifo)
    assert source_status(str(fifo)) == 'not-regular'


def test_missing_source_is_marked_then_staged_after_grace(tmp_path):
    source = tmp_path / 'ar-demo.md'
    source.write_text('# RVG AR Demo\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'cosmos3/ar/ar-demo.md', item, 'RVG AR Demo', 'Cosmos3', 'Design')
    source.unlink()

    with connect(db) as connection:
        first = sweep_missing(connection)
    assert [entry['id'] for entry in first['newly_missing']] == [item['id']]
    assert first['staged'] == [] and first['within_grace'] == []
    archived, reason, state, marker = _row(db, item['id'])
    assert archived is None and state == 'active' and marker is not None
    assert b'cosmos3/ar/ar-demo.md' in app_for(db).test_client().get('/').data

    _backdate_marker(db, item['id'], hours=25)
    with connect(db) as connection:
        second = sweep_missing(connection)
    assert [entry['id'] for entry in second['staged']] == [item['id']]
    assert second['newly_missing'] == []
    archived, reason, state, marker = _row(db, item['id'])
    assert archived is not None and reason == 'source-missing' and state == 'staged'

    client = app_for(db).test_client()
    assert b'cosmos3/ar/ar-demo.md' not in client.get('/').data
    assert b'cosmos3/ar/ar-demo.md' in client.get('/staging').data
    with sqlite3.connect(db) as connection:
        assert connection.execute('select count(*) from aliases').fetchone()[0] == 1


def test_source_returning_within_grace_clears_marker(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item)
    source.unlink()

    with connect(db) as connection:
        sweep_missing(connection)
    assert _row(db, item['id'])[3] is not None

    source.write_text('# Doc again', encoding='utf-8')
    with connect(db) as connection:
        report = sweep_missing(connection)
    assert [entry['id'] for entry in report['recovered']] == [item['id']]
    archived, _, state, marker = _row(db, item['id'])
    assert archived is None and state == 'active' and marker is None
    assert b'demo/doc.md' in app_for(db).test_client().get('/').data


def test_staged_document_is_not_restored_when_source_returns(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item)
    source.unlink()
    _backdate_marker(db, item['id'], hours=25)
    with connect(db) as connection:
        sweep_missing(connection)

    source.write_text('# Doc again', encoding='utf-8')
    with connect(db) as connection:
        report = sweep_missing(connection)
    assert report['staged'] == [] and report['recovered'] == []
    assert _row(db, item['id'])[2] == 'staged'


def test_dry_run_writes_nothing(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item)
    source.unlink()
    _backdate_marker(db, item['id'], hours=25)

    with connect(db) as connection:
        report = sweep_missing(connection, dry_run=True)
    assert [entry['id'] for entry in report['staged']] == [item['id']]
    archived, reason, state, marker = _row(db, item['id'])
    assert archived is None and reason is None and state == 'active'


def test_grace_hours_is_configurable(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    source.unlink()
    with connect(db) as connection:
        sweep_missing(connection)
    _backdate_marker(db, item['id'], hours=2)
    with connect(db) as connection:
        assert sweep_missing(connection)['within_grace']
        assert sweep_missing(connection, grace_hours=1)['staged']


def test_public_aliases_of_dead_staged_documents_are_pruned(tmp_path):
    dead_source = tmp_path / 'dead.md'
    dead_source.write_text('# Dead', encoding='utf-8')
    live_source = tmp_path / 'live.md'
    live_source.write_text('# Live', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    dead = publish(db, dead_source)
    live = publish(db, live_source)
    _alias(db, 'demo/dead.md', dead)
    _alias(db, 'demo/live.md', live)
    dead_source.unlink()
    with connect(db) as connection:
        lifecycle.archive(connection, dead['id'], 'source-missing')
        lifecycle.archive(connection, live['id'], 'manual')
    save_public_aliases({'demo/dead.md', 'demo/live.md', 'demo/'})

    with connect(db) as connection:
        report = prune_public_aliases(connection)
    assert report['removed'] == ['demo/dead.md']
    assert report['login_only'] == ['demo/live.md']
    assert report['unresolved'] == ['demo/']
    assert load_public_aliases() == {'demo/live.md', 'demo/'}


def test_active_document_within_grace_keeps_its_public_alias(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item)
    source.unlink()
    save_public_aliases({'demo/doc.md'})

    with connect(db) as connection:
        report = prune_public_aliases(connection)
    assert report['removed'] == [] and report['awaiting_grace'] == ['demo/doc.md']
    assert load_public_aliases() == {'demo/doc.md'}


def test_previews_of_missing_sources_are_dropped(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    image = tmp_path / 'thumb.png'
    image.write_bytes(b'png')
    with sqlite3.connect(db) as connection:
        connection.execute(
            'insert into previews(document_id, source_mtime_ns, source_size, image_path, status, error, updated_at)'
            ' values (?,?,?,?,?,?,?)',
            (item['id'], 1, 1, str(image), 'ready', None, lifecycle.now_iso()),
        )
    source.unlink()

    with connect(db) as connection:
        report = drop_dead_previews(connection)
    assert [entry['document_id'] for entry in report['removed']] == [item['id']]
    assert not image.exists()
    with sqlite3.connect(db) as connection:
        assert connection.execute('select count(*) from previews').fetchone()[0] == 0


def test_missing_site_root_is_hidden_until_it_returns(tmp_path):
    root = tmp_path / 'site'
    root.mkdir()
    (root / 'index.html').write_text('<h1>site</h1>', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    with connect(db) as connection:
        connection.execute(
            'insert into sites(name, root, title, entry) values (?,?,?,?)',
            ('demo-site', str(root), 'Demo Site', 'index.html'),
        )
    client = app_for(db).test_client()
    assert b'Demo Site' in client.get('/').data

    shutil.rmtree(root)
    with connect(db) as connection:
        report = mark_missing_sites(connection)
    assert report['marked'] == ['demo-site']
    assert b'Demo Site' not in app_for(db).test_client().get('/').data

    root.mkdir()
    (root / 'index.html').write_text('<h1>site</h1>', encoding='utf-8')
    with connect(db) as connection:
        report = mark_missing_sites(connection)
    assert report['cleared'] == ['demo-site']
    assert b'Demo Site' in app_for(db).test_client().get('/').data


def test_cli_sweep_missing_reports_and_prunes(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    _alias(db, 'demo/doc.md', item)
    source.unlink()
    _backdate_marker(db, item['id'], hours=25)
    security = tmp_path / 'security.json'
    security.write_text(json.dumps({'public_aliases': ['demo/doc.md']}), encoding='utf-8')
    env = {**os.environ, 'LIVEFILE_SECURITY_FILE': str(security)}

    def run(*extra):
        proc = subprocess.run(
            [sys.executable, str(SERVICE), '--db', str(db), 'lifecycle', 'sweep-missing', *extra],
            capture_output=True, text=True, env=env,
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout)

    dry = run('--dry-run')
    assert [entry['id'] for entry in dry['staged']] == [item['id']]
    assert _row(db, item['id'])[0] is None
    assert json.loads(security.read_text(encoding='utf-8'))['public_aliases'] == ['demo/doc.md']

    applied = run()
    assert [entry['id'] for entry in applied['staged']] == [item['id']]
    assert applied['public_aliases']['removed'] == ['demo/doc.md']
    assert _row(db, item['id'])[1] == 'source-missing'
    assert json.loads(security.read_text(encoding='utf-8'))['public_aliases'] == []
