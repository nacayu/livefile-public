from pathlib import Path
import sqlite3

from test_delivery import app_for, publish
from server import register_alias, register_site
import pytest


def test_alias_catalog_and_comments_share_stable_id(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# Guide\n\nselection', encoding='utf-8')
    db = tmp_path / 'catalog.db'
    item = publish(db, source)
    register_alias(db, 'rvg/guide.html', item['id'], 'RVG guide', 'RVG', 'Design')
    client = app_for(db).test_client()
    alias = client.get('/view/rvg/guide.html')
    assert alias.status_code == 200
    assert ('data-document-id="' + item['id'] + '"').encode() in alias.data
    assert client.get('/design/rvg/guide.html').status_code == 200
    index = client.get('/')
    assert index.status_code == 200 and b'rvg/guide.html' in index.data
    api = '/api/comments/' + item['id']
    assert client.post(api, json={'author':'a','text':'shared'}, headers={'Origin':'http://localhost'}).status_code == 201
    assert client.get(api).json['comments'][0]['text'] == 'shared'
    assert client.get('/view/' + item['id'] + '/guide.md').status_code == 200


def test_static_site_mapping_confines_paths_and_blocks_nonpublic_data(tmp_path):
    root = tmp_path / 'site'; root.mkdir()
    (root / 'index.html').write_text('<h1>Site</h1><img src="assets/p.png">', encoding='utf-8')
    (root / 'assets').mkdir(); (root / 'assets' / 'p.png').write_bytes(b'png')
    (root / 'audit_state.sqlite3').write_bytes(b'secret')
    (root / 'evil.py').write_text('print(1)', encoding='utf-8')
    (root / 'hidden').mkdir(); (root / 'hidden' / '.secret.html').write_text('hidden')
    outside = tmp_path / 'outside.html'; outside.write_text('secret')
    (root / 'escape.html').symlink_to(outside)
    db = tmp_path / 'catalog.db'
    register_site(db, 'demo', root, 'Demo site')
    client = app_for(db).test_client()
    assert client.get('/sites/demo/index.html').status_code == 200
    assert client.get('/sites/demo/assets/p.png').data == b'png'
    for path in ('audit_state.sqlite3', 'evil.py', 'hidden/.secret.html', 'escape.html', '../outside.html'):
        assert client.get('/sites/demo/' + path).status_code == 404, path
    assert b'Demo site' in client.get('/').data


def test_dedicated_route_rejects_reserved_names_and_alias_collisions(tmp_path):
    root = tmp_path / 'site'; root.mkdir(); (root / 'index.html').write_text('demo')
    db = tmp_path / 'db.sqlite'
    with pytest.raises(ValueError):
        register_site(db, 'view', root, 'collision')
    register_site(db, 'demo', root, 'demo')
    client = app_for(db).test_client()
    assert client.get('/demo/', follow_redirects=True).status_code == 200
    assert client.get('/demo/index.html').data == b'demo'
    assert b'Content-Security-Policy' not in client.get('/demo/index.html').data
    with pytest.raises(ValueError):
        register_alias(db, 'x/y', 'missing', 'title', 'project', 'category')


def test_catalog_imports_have_no_raw_filesystem_discovery(tmp_path):
    root = tmp_path / 'site'; root.mkdir()
    (root / 'index.html').write_text('index')
    (root / 'a.html').write_text('public')
    db = tmp_path / 'db.sqlite'; register_site(db, 'demo', root, 'Demo')
    client = app_for(db).test_client()
    assert client.get('/demo/a.html').data == b'public'
    assert client.get('/demo/', follow_redirects=True).data == b'index'
    assert client.get('/demo/no-such-file.html').status_code == 404
    assert client.get('/demo/%2e%2e/a.html').status_code == 404
    csp = client.get('/demo/a.html').headers['Content-Security-Policy']
    assert "script-src 'none'" in csp and 'sandbox' in csp, \
        'a mapped site is a display surface and must never run scripts'


def test_publish_cli_accepts_alias_and_disallows_collision_without_orphans(tmp_path):
    import json, subprocess
    script = Path(__file__).resolve().parents[1] / 'server.py'
    db = tmp_path / 'cli.sqlite'
    first = tmp_path / 'first.md'; first.write_text('first')
    second = tmp_path / 'second.md'; second.write_text('second')
    def command(source):
        return subprocess.run(['python3.10', str(script), '--db', str(db), 'publish', str(source), '--host', '127.0.0.1', '--port', '5000', '--alias', 'rvg/design/first.html', '--title', 'First', '--project', 'RVG', '--category', 'Design'], capture_output=True, text=True)
    result = command(first)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['alias_url'].endswith('/view/rvg/design/first.html')
    assert command(second).returncode != 0
    with sqlite3.connect(db) as connection:
        assert connection.execute('select count(*) from documents').fetchone()[0] == 1


def test_commentable_static_site_page_is_reserved_and_uses_stable_id(tmp_path):
    site = tmp_path / 'site'; site.mkdir()
    doc = site / 'index.html'; doc.write_text('<h1>Title</h1>Selected')
    db = tmp_path / 'db.sqlite'
    item = publish(db, doc)
    register_site(db, 'demo', site, 'Demo')
    client = app_for(db).test_client()
    page = client.get('/site-view/demo/index.html')
    assert page.status_code == 200
    assert ('data-document-id="' + item['id'] + '"').encode() in page.data
    assert b'/sites/demo/index.html' in page.data
    assert client.get('/site-view/demo/unpublished.html').status_code == 404
    # Project sites belong to the document views only; a type-filtered page is
    # a strict list of that type and must not carry unrelated site cards.
    assert '完整项目站点'.encode() in client.get('/').data
    assert '完整项目站点'.encode() in client.get('/?type=document').data
    assert '完整项目站点'.encode() not in client.get('/?type=requirement').data
    assert '完整项目站点'.encode() not in client.get('/?type=file').data
    # The header stat follows the same rule as the section it counts.
    assert '<dt>站点</dt>'.encode() in client.get('/').data
    assert '<dt>站点</dt>'.encode() not in client.get('/?type=requirement').data
    assert '<dt>站点</dt>'.encode() not in client.get('/?type=file').data


def test_publish_rejects_store_and_keeps_source_path(tmp_path):
    import json, subprocess
    script = Path(__file__).resolve().parents[1] / 'server.py'
    db = tmp_path / 'cli.sqlite'
    original = tmp_path / 'guide.md'; original.write_text('# Guide')
    store = tmp_path / 'library'
    rejected = subprocess.run(['python3.10', str(script), '--db', str(db), 'publish', str(original), '--host', '127.0.0.1', '--port', '5000', '--store', str(store)], capture_output=True, text=True)
    assert rejected.returncode != 0
    assert 'never creates copies' in rejected.stderr
    assert not store.exists()
    accepted = subprocess.run(['python3.10', str(script), '--db', str(db), 'publish', str(original), '--host', '127.0.0.1', '--port', '5000', '--alias', 'demo/guide.html', '--title', 'Guide', '--project', 'Demo', '--category', 'Guide'], capture_output=True, text=True)
    assert accepted.returncode == 0, accepted.stderr
    item = json.loads(accepted.stdout)
    assert item['name'] == 'guide.md'
    client = app_for(db).test_client()
    assert client.get('/render/' + item['id'] + '/guide.md').status_code == 200


def test_live_document_cannot_collide_with_site_name(tmp_path):
    from server import register_site
    source = tmp_path / 'guide.md'; source.write_text('guide')
    db = tmp_path / 'db.sqlite'; item = publish(db, source)
    root = tmp_path / 'site'; root.mkdir()
    with pytest.raises(ValueError):
        register_site(db, item['id'], root, 'collision')


def test_site_manifest_publishes_only_referenced_files_and_supports_large_documents(tmp_path):
    from server import register_site, create_site_manifest
    root = tmp_path / 'site'; root.mkdir(); (root / 'assets').mkdir()
    (root / 'index.html').write_text('<h1>Guide</h1><img src="assets/a.png"><a href="assets/b.png">Image</a>')
    (root / 'assets' / 'a.png').write_bytes(b'a')
    (root / 'assets' / 'b.png').write_bytes(b'b')
    (root / 'assets' / 'private.png').write_bytes(b'private')
    manifest = tmp_path / 'manifest.sqlite'
    create_site_manifest(root, ['index.html'], manifest)
    db = tmp_path / 'db.sqlite'
    register_site(db, 'scoped', root, 'Scoped', manifest)
    client = app_for(db).test_client()
    assert client.get('/scoped/').status_code == 302
    assert client.get('/scoped/', follow_redirects=True).status_code == 200
    assert client.get('/scoped/index.html').status_code == 200
    assert client.get('/scoped/assets/a.png').data == b'a'
    assert client.get('/scoped/assets/b.png').data == b'b'
    assert client.get('/scoped/assets/private.png').status_code == 404


def test_review_mode_is_injected_without_a_derived_file(tmp_path):
    source = tmp_path / 'report.html'
    source.write_text('<html><body><section class="page">one</section><section class="page">two</section><script>bad()</script></body></html>', encoding='utf-8')
    db = tmp_path / 'catalog.db'
    item = publish(db, source)
    register_alias(db, 'review/report.html', item['id'], 'Report', 'Demo', 'Review')
    client = app_for(db).test_client()
    normal = client.get('/render/' + item['id'] + '/report.html')
    review = client.get('/render/' + item['id'] + '/report.html?mode=review')
    assert normal.status_code == 200 and b'data-livefile-review' not in normal.data
    assert b'data-livefile-review="1"' in review.data
    assert b'data-livefile-review-style="true"' in review.data
    assert b'<script' not in review.data
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE documents SET view_mode='review' WHERE id=?", (item['id'],))
        connection.commit()
    view = client.get('/view/review/report.html')
    assert view.status_code == 200
    assert b'mode=review' in view.data


def _publish(db, path, alias, title, project='Demo', category='Docs'):
    item = publish(db, path)
    register_alias(db, alias, item['id'], title, project, category)
    return item


def test_working_files_are_flagged_and_ranked_below_real_documents(tmp_path):
    db = tmp_path / 'catalog.db'
    good = tmp_path / 'report.md'
    good.write_text('# 报告\n\n这是一份完整的方案文档，包含背景、结论与验证。\n', encoding='utf-8')
    working = tmp_path / 'skills' / 'write-tests.md'
    working.parent.mkdir()
    working.write_text('# 写测试\n\n脚手架说明。\n', encoding='utf-8')
    readme = tmp_path / 'entry' / 'README.md'
    readme.parent.mkdir()
    readme.write_text('# 入口\n\n目录说明。\n', encoding='utf-8')
    _publish(db, good, 'demo/report.md', '方案报告')
    _publish(db, working, 'demo/skills/write-tests.md', '写测试脚手架')
    _publish(db, readme, 'demo/entry/README.md', '入口说明')

    client = app_for(db).test_client()
    page = client.get('/').data.decode('utf-8')
    assert '中间产物' not in page, 'card view keeps operations-only quality flags out'
    # With equal activity the flagged documents must not lead the topic.
    assert page.index('方案报告') < page.index('写测试脚手架')
    assert page.index('方案报告') < page.index('入口说明')
    listing = client.get('/?view=list').data.decode('utf-8')
    assert '中间产物' in listing, 'list view keeps the detailed quality flag'
    assert listing.index('方案报告') < listing.index('写测试脚手架')
    assert listing.index('方案报告') < listing.index('入口说明')


def test_topic_shows_ten_documents_and_expands_on_request(tmp_path):
    db = tmp_path / 'catalog.db'
    for index in range(12):
        source = tmp_path / 'doc-{}.md'.format(index)
        source.write_text('# 文档 {}\n\n正文内容。\n'.format(index), encoding='utf-8')
        _publish(db, source, 'bulk/doc-{}.md'.format(index), '批量文档 {}'.format(index),
                 project='Bulk', category='Limit')

    client = app_for(db).test_client()
    page = client.get('/').data.decode('utf-8')
    assert page.count('<a class="card') == 12
    assert page.count('is-capped') == 2
    assert '显示全部 12 篇（已折叠 2 篇）' in page

    everything = client.get('/?all=1').data.decode('utf-8')
    assert 'is-capped' not in everything


def test_list_view_exposes_scores_and_counters(tmp_path):
    db = tmp_path / 'catalog.db'
    source = tmp_path / 'report.md'
    source.write_text('# 报告\n\n正文。\n', encoding='utf-8')
    _publish(db, source, 'demo/report.md', '方案报告')
    working = tmp_path / 'skills' / 'write-tests.md'
    working.parent.mkdir()
    working.write_text('# 写测试\n\n脚手架说明。\n', encoding='utf-8')
    _publish(db, working, 'demo/skills/write-tests.md', '写测试脚手架')
    client = app_for(db).test_client()

    cards = client.get('/').data.decode('utf-8')
    assert 'view-card' in cards
    assert 'card-stats' not in cards, 'card view hides the operations statistics'
    assert '评分' not in cards and '中间产物' not in cards
    listing = client.get('/?view=list').data.decode('utf-8')
    assert 'view-list' in listing
    assert '评分' in listing and '打开' in listing and '中间产物' in listing


def test_management_dropdown_groups_the_five_operations(tmp_path):
    source = tmp_path / 'report.md'
    source.write_text('# 报告\n\n正文。\n', encoding='utf-8')
    db = tmp_path / 'catalog.db'
    _publish(db, source, 'demo/report.md', '方案报告')
    client = app_for(db).test_client()

    page = client.get('/').data.decode('utf-8')
    start = page.index('<details class="manage-menu"')
    dropdown = page[start:page.index('</details>', start)]
    assert 'aria-expanded="false"' in dropdown
    assert dropdown.count('<a class="masthead-link"') == 4  # public edition: no access-requests page
    for label, href in (
        ('排序 review', '/ranking'),
        ('暂存箱', '/staging'),
        ('丢失文件', '/lost'),
        ('访问统计', '/access-stats'),
    ):
        assert label in dropdown
        assert 'href="' + href + '"' in dropdown
    # The browser navigation keeps only browsing controls at the top level.
    assert 'class="type-tab" href="/staging"' not in page


def test_uncategorized_project_and_category_come_last(tmp_path):
    db = tmp_path / 'catalog.db'
    files = {}
    for name in ('real', 'uncat-project', 'real-uncat-category'):
        source = tmp_path / (name + '.md')
        source.write_text('# {}\n\n正文内容。\n'.format(name), encoding='utf-8')
        files[name] = source
    _publish(db, files['real'], 'demo/real.md', '正常文档', project='Real', category='Docs')
    _publish(db, files['real-uncat-category'], 'demo/real-uncat.md', '分类缺失',
             project='Real', category='未分类')
    _publish(db, files['uncat-project'], 'demo/uncat.md', '项目缺失',
             project='未分类', category='Docs')

    page = app_for(db).test_client().get('/').data.decode('utf-8')
    assert page.index('<h2 class="project-title">Real') < page.index('<h2 class="project-title">未分类')
    assert page.index('<h3 class="category-title">Docs') < page.index('<h3 class="category-title">未分类')
