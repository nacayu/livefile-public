"""Nested sub-documents: relative links open online without entering the catalog.

A published main document may point at sibling/spec trees via relative links.
Those children are rendered on demand under the parent document's permissions
and never become rows in ``documents`` or ``aliases``, so the catalog, staging
list, search and type counts only contain explicitly published documents.
"""

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

import server
from server import register
from test_delivery import app_for

SERVICE = Path(__file__).resolve().parents[1] / 'server.py'


def publish(db, file, *extra):
    cmd = [sys.executable, str(SERVICE), '--db', str(db), 'publish', str(file),
           '--host', '127.0.0.1', '--port', '5114', *extra]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _tree(tmp_path):
    root = tmp_path / 'work'
    (root / 'docs').mkdir(parents=True)
    (root / 'sop').mkdir()
    (root / 'knowledge').mkdir()
    (root / 'skills').mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret.md').write_text('# Secret\n\nnever render this\n', encoding='utf-8')
    (root / 'docs' / 'main.md').write_text(
        '# Main\n\n'
        '- [task](../sop/overall.md#overall)\n'
        '- [knowledge](../knowledge/k1.md)\n'
        '- [readme](../knowledge/)\n'
        '- [child](child.md)\n'
        '- [self](main.md#top)\n'
        '- [escape](../../outside/secret.md)\n'
        '- [leak](leak.md)\n',
        encoding='utf-8',
    )
    (root / 'docs' / 'child.md').write_text('# Child\n\n## Child section\n\nsame directory\n', encoding='utf-8')
    (root / 'sop' / 'overall.md').write_text(
        '# Overall\n\n## Overall section\n\nSee [knowledge](../knowledge/k1.md#detail).\n',
        encoding='utf-8',
    )
    (root / 'knowledge' / 'k1.md').write_text(
        '# Knowledge One\n\n## Detail\n\nDeep content.\n\n![pic](pic.png)\n\n[skill](../skills/skill.md#skill).\n',
        encoding='utf-8',
    )
    (root / 'knowledge' / 'pic.png').write_bytes(b'\x89PNG\r\n\x1a\nnested image')
    (root / 'knowledge' / 'README.md').write_text('# Knowledge index\n\nreadme body\n', encoding='utf-8')
    (root / 'skills' / 'skill.md').write_text('# Skill\n\n## Skill section\n\nskill body\n', encoding='utf-8')
    (root / 'docs' / 'leak.md').symlink_to(outside / 'secret.md')
    return root, outside / 'secret.md'


def _render(client, item):
    response = client.get('/render/{}/main.md'.format(item['id']))
    assert response.status_code == 200
    return BeautifulSoup(response.data, 'html.parser')


def _link(page, text):
    for anchor in page.find_all('a', href=True):
        if anchor.get_text(strip=True) == text:
            return anchor
    raise AssertionError('link %r is missing' % text)


def _path(href):
    return urlsplit(href).path


def test_publish_with_nested_root_rewrites_relative_document_links(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    page = _render(client, item)

    task = _link(page, 'task')
    assert task['href'].startswith('/subview/{}/'.format(item['id']))
    assert task['href'].endswith('#overall')
    assert task.get('data-nested-doc') == '1'

    knowledge = _link(page, 'knowledge')
    assert knowledge['href'].startswith('/subview/{}/'.format(item['id']))
    assert knowledge['href'].endswith('/k1.md')

    readme = _link(page, 'readme')
    assert readme['href'].startswith('/subview/{}/'.format(item['id']))
    assert readme['href'].endswith('/README.md')

    assert _link(page, 'child')['href'].startswith('/subview/{}/'.format(item['id']))
    assert _link(page, 'self')['href'] == 'main.md#top'
    assert not _link(page, 'escape')['href'].startswith('/subview/')
    assert not _link(page, 'leak')['href'].startswith('/subview/')


def test_single_file_does_not_expose_its_directory(tmp_path):
    """A published file shares its own path only: a relative link must not open
    a sibling unless the author passed --nested-root."""
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md',
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    page = _render(client, item)

    assert not _link(page, 'child')['href'].startswith('/subview/')
    assert not _link(page, 'task')['href'].startswith('/subview/')


def test_subview_shell_and_subrender_markdown(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    task = _link(_render(client, item), 'task')

    shell = client.get(_path(task['href']))
    assert shell.status_code == 200
    html = shell.data.decode()
    assert '← 返回主文档（main.md）' in html
    assert 'data-subdoc="1"' in html

    body = BeautifulSoup(html, 'html.parser')
    assert body.find(id='comments-toggle').has_attr('hidden')
    assert body.find(id='move-open').has_attr('hidden')
    assert body.find(id='comments-panel').has_attr('hidden')
    frame_src = body.find(id='document-frame')['src']
    assert frame_src.startswith('/subrender/{}/'.format(item['id']))

    render = client.get(frame_src)
    assert render.status_code == 200
    rendered = render.data.decode()
    assert '<h1' in rendered and 'Overall section' in rendered


def test_multi_hop_links_render_recursively(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()

    overall_href = _link(_render(client, item), 'task')['href']
    overall_shell = BeautifulSoup(client.get(_path(overall_href)).data, 'html.parser')
    overall_render_url = overall_shell.find(id='document-frame')['src']
    overall_page = BeautifulSoup(client.get(overall_render_url).data, 'html.parser')

    knowledge = _link(overall_page, 'knowledge')
    assert knowledge['href'].startswith('/subview/{}/'.format(item['id']))
    assert knowledge['href'].endswith('#detail')
    knowledge_render_url = BeautifulSoup(client.get(_path(knowledge['href'])).data, 'html.parser').find(id='document-frame')['src']
    knowledge_page = BeautifulSoup(client.get(knowledge_render_url).data, 'html.parser')
    assert 'Deep content.' in knowledge_page.get_text()
    image = knowledge_page.find('img')
    assert image['src'].startswith('/subasset/{}/'.format(item['id']))
    assert client.get(_path(image['src'])).data.startswith(b'\x89PNG')

    skill = _link(knowledge_page, 'skill')
    assert skill['href'].startswith('/subview/{}/'.format(item['id']))
    assert skill['href'].endswith('#skill')
    skill_render_url = BeautifulSoup(client.get(_path(skill['href'])).data, 'html.parser').find(id='document-frame')['src']
    skill_page = BeautifulSoup(client.get(skill_render_url).data, 'html.parser')
    assert 'skill body' in skill_page.get_text()


def test_nested_children_never_pollute_catalog_or_counts(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    task = _link(_render(client, item), 'task')
    assert client.get(_path(task['href'])).status_code == 200
    shell = BeautifulSoup(client.get(_path(task['href'])).data, 'html.parser')
    assert client.get(shell.find(id='document-frame')['src']).status_code == 200

    def counts():
        with sqlite3.connect(db) as con:
            return (
                con.execute('SELECT COUNT(*) FROM documents').fetchone()[0],
                con.execute('SELECT COUNT(*) FROM aliases').fetchone()[0],
                dict(con.execute('SELECT type, COUNT(*) FROM documents GROUP BY type').fetchall()),
                con.execute('SELECT COUNT(*) FROM nested_links').fetchone()[0],
            )

    documents, aliases, types, nested = counts()
    assert documents == 1
    assert aliases == 1
    assert types.get('document') == 1
    assert nested >= 1

    catalog = client.get('/').data.decode()
    staging = client.get('/staging').data.decode()
    for name in ('overall.md', 'k1.md', 'skill.md', 'README.md', 'child.md'):
        assert name not in catalog
        assert name not in staging


def test_nested_links_cannot_escape_registered_roots(tmp_path):
    root, secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    page = _render(client, item)
    assert not _link(page, 'escape')['href'].startswith('/subview/')
    assert not _link(page, 'leak')['href'].startswith('/subview/')

    token = hashlib.sha256(str(secret.resolve()).encode('utf-8')).hexdigest()[:32]
    assert client.get('/subview/{}/{}/secret.md'.format(item['id'], token)).status_code == 404

    # A valid token cannot be replayed for a different filename.
    task = _link(page, 'task')
    forged = _path(task['href']).rsplit('/', 1)[0] + '/secret.md'
    assert client.get(forged).status_code == 404


def test_republish_keeps_previously_registered_nested_roots(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    entry = ('demo/docs/main.md', 'Main', 'Demo', 'Docs')
    register(db, root / 'docs' / 'main.md', catalog_entry=entry, type_key='document',
             nested_roots=(str(root),))
    item = register(db, root / 'docs' / 'main.md', catalog_entry=entry, type_key='document')
    client = app_for(db).test_client()

    assert _link(_render(client, item), 'task')['href'].startswith('/subview/')


def test_moved_nested_target_fails_closed(tmp_path):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    item = publish(
        db, root / 'docs' / 'main.md', '--nested-root', str(root),
        '--alias', 'demo/docs/main.md', '--title', 'Main', '--project', 'Demo', '--category', 'Docs',
    )
    client = app_for(db).test_client()
    task = _link(_render(client, item), 'task')
    subview_path = _path(task['href'])
    assert client.get(subview_path).status_code == 200

    (root / 'sop' / 'overall.md').rename(root / 'sop' / 'overall-moved.md')
    assert client.get(subview_path).status_code == 404


def test_nested_subdocuments_follow_the_account_gate(tmp_path, monkeypatch):
    root, _secret = _tree(tmp_path)
    db = tmp_path / 'db.sqlite'
    alias = 'demo/docs/main.md'
    item = register(
        db, root / 'docs' / 'main.md',
        catalog_entry=(alias, 'Main', 'Demo', 'Docs'),
        type_key='document', nested_roots=(str(root),),
    )
    security_file = tmp_path / 'security.json'
    monkeypatch.setattr(server, 'SECURITY_FILE', security_file)
    data = server.load_security()
    server.set_admin_password(data, 'admin', 'secret')
    data['session_secret'] = 'test-secret'
    server.save_security(data)

    client = app_for(db).test_client()
    task = _link(_render(client, item), 'task')
    subview_path = _path(task['href'])
    shell = BeautifulSoup(client.get(subview_path).data, 'html.parser')
    subrender_path = shell.find(id='document-frame')['src']

    # Signed in: parent and nested subdocument both open.
    assert client.get(subview_path).status_code == 200
    assert client.get(subrender_path).status_code == 200

    # Signed out: both are refused by the same account gate.
    client.post('/logout')
    assert client.get(subview_path).status_code == 401
    assert client.get(subrender_path).status_code == 401
    redirect = client.get(subview_path, headers={'Accept': 'text/html'})
    assert redirect.status_code == 302
    assert '/login' in redirect.headers['Location']
