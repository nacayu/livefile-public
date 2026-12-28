from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

from server import connect, register_alias
from test_delivery import app_for, publish
import ranking


def _doc(db, tmp_path, name, alias, project, category='Guide'):
    source = tmp_path / f'{name}.md'
    source.write_text(f'# {name}\n\nbody', encoding='utf-8')
    item = publish(db, source)
    register_alias(db, alias, item['id'], name, project, category)
    return item


def _comment(db, document_id, text='note'):
    with sqlite3.connect(db) as connection:
        connection.execute(
            'insert into comments(document_id,author,text,anchor,source_hash,created_at) '
            'values(?,?,?,?,?,?)',
            (document_id, 'a', text, None, 'h', datetime.now(timezone.utc).isoformat()),
        )


def _opens(db, document_id, count):
    with sqlite3.connect(db) as connection:
        connection.execute('update documents set open_count=? where id=?', (count, document_id))


def _age_all(db):
    base = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    with sqlite3.connect(db) as connection:
        connection.execute(
            'update documents set registered_at=?, last_opened_at=NULL', (base,)
        )


def test_document_score_rewards_comments_and_opens(tmp_path):
    db = tmp_path / 'db.sqlite'
    one = _doc(db, tmp_path, 'One', 'alpha/one.md', 'Alpha')
    two = _doc(db, tmp_path, 'Two', 'beta/two.md', 'Beta')
    _opens(db, one['id'], 3)
    _comment(db, one['id'])
    _comment(db, one['id'])
    with connect(db) as connection:
        stats = ranking.document_stats(connection)
    assert stats[one['id']]['score'] > stats[two['id']]['score']
    assert stats[one['id']]['comments'] == 2
    assert stats[one['id']]['opens'] == 3


def test_catalog_project_order_by_score_time_and_name(tmp_path):
    db = tmp_path / 'db.sqlite'
    alpha = _doc(db, tmp_path, 'Alpha', 'alpha/one.md', 'Alpha')
    beta = _doc(db, tmp_path, 'Beta', 'beta/two.md', 'Beta')
    gamma = _doc(db, tmp_path, 'Gamma', 'gamma/three.md', 'Gamma')
    _age_all(db)
    _opens(db, gamma['id'], 10)
    for _ in range(5):
        _comment(db, gamma['id'])
    with sqlite3.connect(db) as connection:
        connection.execute(
            'update documents set last_opened_at=? where id=?',
            (datetime.now(timezone.utc).isoformat(), beta['id']),
        )

    client = app_for(db).test_client()
    score_page = client.get('/').data.decode()
    assert score_page.index('data-project="Gamma"') < score_page.index('data-project="Beta"')

    name_page = client.get('/?sort=name').data.decode()
    assert name_page.index('data-project="Alpha"') < name_page.index('data-project="Beta"')

    time_page = client.get('/?sort=time').data.decode()
    assert time_page.index('data-project="Beta"') < time_page.index('data-project="Alpha"')


def test_manual_boost_and_pin_change_order(tmp_path):
    db = tmp_path / 'db.sqlite'
    alpha = _doc(db, tmp_path, 'Alpha', 'alpha/one.md', 'Alpha')
    _doc(db, tmp_path, 'Beta', 'beta/two.md', 'Beta')
    _doc(db, tmp_path, 'Gamma', 'gamma/three.md', 'Gamma')
    _age_all(db)
    _opens(db, alpha['id'], 2)

    with connect(db) as connection:
        ranking.set_boost(connection, ranking.project_key('Beta'), 100)
    page = app_for(db).test_client().get('/').data.decode()
    assert page.index('data-project="Beta"') < page.index('data-project="Gamma"')

    with connect(db) as connection:
        ranking.set_pin(connection, ranking.project_key('Alpha'), True)
    page = app_for(db).test_client().get('/').data.decode()
    assert page.index('data-project="Alpha"') < page.index('data-project="Beta"')

    with connect(db) as connection:
        ranking.reset_tag(connection, ranking.project_key('Alpha'))
        ranking.reset_tag(connection, ranking.project_key('Beta'))
    page = app_for(db).test_client().get('/').data.decode()
    assert page.index('data-project="Alpha"') < page.index('data-project="Beta"')


def test_category_boost_reorders_same_project(tmp_path):
    db = tmp_path / 'db.sqlite'
    _doc(db, tmp_path, 'ArDoc', 'demo/ar.md', 'Demo', 'AR')
    _doc(db, tmp_path, 'WeatherDoc', 'demo/weather.md', 'Demo', 'Weather')
    page = app_for(db).test_client().get('/').data.decode()
    assert page.index('category-title">AR') < page.index('category-title">Weather')

    with connect(db) as connection:
        ranking.set_boost(connection, 'weather', 100)
    page = app_for(db).test_client().get('/').data.decode()
    assert page.index('category-title">Weather') < page.index('category-title">AR')


def test_tag_detail_orders_documents_by_same_score(tmp_path):
    db = tmp_path / 'db.sqlite'
    _doc(db, tmp_path, 'Low', 'demo/low.md', 'Demo', 'AR')
    high = _doc(db, tmp_path, 'High', 'demo/high.md', 'Demo', 'AR')
    _opens(db, high['id'], 5)
    for _ in range(3):
        _comment(db, high['id'])

    client = app_for(db).test_client()
    page = client.get('/ranking/tag/demo').data.decode()
    assert client.get('/ranking/tag/demo').status_code == 200
    assert page.index('High') < page.index('Low')
    assert '/ranking/tag/demo' in client.get('/ranking').data.decode()


def test_staging_does_not_reorder_projects_or_categories(tmp_path):
    db = tmp_path / 'db.sqlite'
    high = _doc(db, tmp_path, 'High', 'alpha/ar-high.md', 'Alpha', 'AR')
    _doc(db, tmp_path, 'Low', 'alpha/ar-low.md', 'Alpha', 'AR')
    weather = _doc(db, tmp_path, 'Weather', 'alpha/weather.md', 'Alpha', 'Weather')
    beta = _doc(db, tmp_path, 'Beta', 'beta/guide.md', 'Beta', 'Guide')
    for _ in range(5):
        _comment(db, high['id'])
    for _ in range(2):
        _comment(db, weather['id'])
    for _ in range(3):
        _comment(db, beta['id'])

    client = app_for(db).test_client()
    before = client.get('/').data.decode()
    assert before.index('data-project="Alpha"') < before.index('data-project="Beta"')
    assert before.index('category-title">AR') < before.index('category-title">Weather')

    assert client.post(
        f'/api/cards/{high["id"]}/archive', json={},
        headers={'Origin': 'http://localhost'},
    ).status_code == 200
    after = client.get('/').data.decode()
    assert after.index('data-project="Alpha"') < after.index('data-project="Beta"')
    assert after.index('category-title">AR') < after.index('category-title">Weather')


def test_view_increments_open_count_once(tmp_path):
    db = tmp_path / 'db.sqlite'
    item = _doc(db, tmp_path, 'Doc', 'demo/doc.md', 'Demo')
    client = app_for(db).test_client()
    assert client.get('/view/demo/doc.md').status_code == 200
    with sqlite3.connect(db) as connection:
        assert connection.execute(
            'select open_count from documents where id=?', (item['id'],)
        ).fetchone()[0] == 1
    assert client.get('/render/' + item['id'] + '/' + item['name']).status_code == 200
    with sqlite3.connect(db) as connection:
        assert connection.execute(
            'select open_count from documents where id=?', (item['id'],)
        ).fetchone()[0] == 1


def test_ranking_review_page(tmp_path):
    db = tmp_path / 'db.sqlite'
    _doc(db, tmp_path, 'Alpha', 'alpha/one.md', 'Alpha')
    page = app_for(db).test_client().get('/ranking')
    assert page.status_code == 200
    assert '评分公式'.encode() in page.data
    assert b'Alpha' in page.data
    assert b'comments = 3.0' in page.data
    assert b'lf ranking boost' in page.data
