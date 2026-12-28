from pathlib import Path
import sqlite3

from server import connect, register_alias
from test_delivery import publish
from tags import PROJECT, TOPIC, infer_tags, reindex, tag_key


def test_tag_key_collapses_case_and_separators():
    assert tag_key('Cosmos3') == tag_key('cosmos3') == 'cosmos3'
    assert tag_key('LSM') == tag_key('lsm') == 'lsm'
    assert tag_key('VLM SFT') == tag_key('VLM-SFT') == tag_key('vlm_sft') == 'vlm-sft'
    assert tag_key('Harness / LSM') == 'harness-lsm'
    assert tag_key('DA/NDA QA-Tree RL') == 'da-nda-qa-tree-rl'


def test_harness_lsm_expands_to_project_and_topic():
    result = infer_tags(None, '/tmp/harness/review/x.html', title='Harness review',
                        project='Harness / LSM', category='设计评审', head='', learn=False)
    assert result['project']['name'] == 'LSM'
    assert result['category']['name'] == 'Harness'
    keys = {(item['kind'], item['key']) for item in result['tags']}
    assert (PROJECT, 'lsm') in keys
    assert (TOPIC, 'harness') in keys
    assert ('type', 'review') in keys


def test_infer_from_path_and_title():
    result = infer_tags(
        None,
        '/tmp/vlm_sft/rl/rl-practice-guide.html',
        title='把 RL 用到你的业务里',
        project='VLM SFT',
        category='',
        head='',
        learn=False,
    )
    assert result['project']['name'] == 'VLM-SFT'
    assert result['category']['name'] == 'RL 实践'
    assert result['title'] == '把 RL 用到你的业务里'


def test_alias_registration_canonicalises_variants(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# Guide\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    register_alias(db, 'cosmos3/guide.md', item['id'], 'Guide', 'cosmos3', 'Design')
    with sqlite3.connect(db) as connection:
        project, category = connection.execute(
            'select project, category from aliases where alias=?', ('cosmos3/guide.md',)
        ).fetchone()
        tags = connection.execute(
            'select tag_key, name, kind from document_tags where document_id=? order by kind',
            (item['id'],),
        ).fetchall()
    assert (project, category) == ('Cosmos3', '架构与设计')
    assert ('cosmos3', 'Cosmos3', PROJECT) in tags


def test_reindex_rewrites_legacy_variants(tmp_path):
    db = tmp_path / 'db.sqlite'
    first = tmp_path / 'audit.md'; first.write_text('# Audit\n\nbody', encoding='utf-8')
    second = tmp_path / 'guide.md'; second.write_text('# Guide\n\nbody', encoding='utf-8')
    one = publish(db, first)
    two = publish(db, second)
    register_alias(db, 'lsm/audit/full.md', one['id'], 'Audit', 'lsm', 'audit')
    register_alias(db, 'cosmos3/guide.md', two['id'], 'Guide', 'cosmos3', 'Design')
    # Simulate legacy rows written before canonicalisation existed.
    with sqlite3.connect(db) as connection:
        connection.execute("update aliases set project='lsm', category='audit' where alias='lsm/audit/full.md'")
        connection.execute("update aliases set project='cosmos3', category='Design' where alias='cosmos3/guide.md'")
    with connect(db) as connection:
        report = reindex(connection, apply=True)
        rows = dict(connection.execute('select alias, project || "|" || category from aliases'))
    assert rows['lsm/audit/full.md'] == 'LSM|审计'
    assert rows['cosmos3/guide.md'] == 'Cosmos3|架构与设计'
    assert any('lsm/audit/full.md' in line for line in report)


def test_unknown_hints_are_created_and_reused(tmp_path):
    db = tmp_path / 'db.sqlite'
    one = tmp_path / 'one.md'; one.write_text('# One', encoding='utf-8')
    two = tmp_path / 'two.md'; two.write_text('# Two', encoding='utf-8')
    first = publish(db, one)
    second = publish(db, two)
    register_alias(db, 'newproj/one.md', first['id'], 'One', 'NewProj', 'Benchmark')
    register_alias(db, 'newproj/two.md', second['id'], 'Two', 'newproj', 'benchmark')
    with sqlite3.connect(db) as connection:
        rows = dict(connection.execute(
            'select alias, project || "|" || category from aliases'
        ))
        tags = connection.execute(
            'select name, kind from document_tags where document_id=? order by kind',
            (second['id'],),
        ).fetchall()
    assert rows['newproj/one.md'] == 'NewProj|Benchmark'
    assert rows['newproj/two.md'] == 'NewProj|Benchmark'
    assert ('NewProj', PROJECT) in tags
    assert ('Benchmark', 'type') in tags


def test_publish_infers_missing_title_project_and_category(tmp_path):
    import json
    import subprocess
    import sys
    server = Path(__file__).resolve().parents[1] / 'server.py'
    db = tmp_path / 'db.sqlite'
    source = tmp_path / 'rl-guide.md'
    source.write_text('# RL 实践新手指南\n\nbody', encoding='utf-8')
    published = subprocess.run(
        [sys.executable, str(server), '--db', str(db), 'publish', str(source),
         '--host', '127.0.0.1', '--port', '5000', '--alias', 'vlm_sft/rl/new-guide.md'],
        capture_output=True, text=True,
    )
    assert published.returncode == 0, published.stderr
    with sqlite3.connect(db) as connection:
        project, category, title = connection.execute(
            'select project, category, title from aliases where alias=?',
            ('vlm_sft/rl/new-guide.md',),
        ).fetchone()
    assert (project, category, title) == ('VLM-SFT', 'RL 实践', 'RL 实践新手指南')
    assert json.loads(published.stdout)['alias_url'].endswith('/view/vlm_sft/rl/new-guide.md')


def test_tags_cli_lists_canonical_tags(tmp_path):
    import json
    import subprocess
    import sys
    server = Path(__file__).resolve().parents[1] / 'server.py'
    db = tmp_path / 'db.sqlite'
    source = tmp_path / 'guide.md'; source.write_text('# Guide', encoding='utf-8')
    published = subprocess.run(
        [sys.executable, str(server), '--db', str(db), 'publish', str(source),
         '--host', '127.0.0.1', '--port', '5000', '--alias', 'cosmos3/guide.md',
         '--title', 'Guide', '--project', 'cosmos3', '--category', 'Design'],
        capture_output=True, text=True,
    )
    assert published.returncode == 0, published.stderr
    listed = subprocess.run(
        [sys.executable, str(server), '--db', str(db), 'tags', 'list'],
        capture_output=True, text=True,
    )
    assert listed.returncode == 0, listed.stderr
    assert 'project\t' in listed.stdout
    assert 'Cosmos3' in listed.stdout
    assert json.loads(published.stdout)['alias_url'].endswith('/view/cosmos3/guide.md')
