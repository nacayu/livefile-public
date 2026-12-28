import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bs4 import BeautifulSoup

import mermaid_diagrams
import rich_markdown
import server

SHA = 'a' * 64
SHA_OTHER = 'b' * 64

MERMAID = '```mermaid\nflowchart LR\n  A["开始"] --> B["结束"]\n```\n'
SEQUENCE = '```mermaid\nsequenceDiagram\n  A->>B: hi\n```\n'

BASE_SVG = (
    '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">'
    '<defs><marker id="arrow"><path d="M0,0 L0,6 L9,3 z"/></marker></defs>'
    '<path d="M1 1 L2 2" marker-end="url(#arrow)"/>'
    '<text>Diagram text</text>'
    '</svg>'
)

ROUNDTRIP_SVG = (
    '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">'
    '<style>#my-svg{font-family:"Recursive";} #my-svg > g{fill:#0f0;}</style>'
    '<g id="my-svg-A"><foreignObject width="20" height="10">'
    '<div xmlns="http://www.w3.org/1999/xhtml"><span>可搜索 文字</span></div>'
    '</foreignObject></g><text>Diagram text</text></svg>'
)

MALICIOUS_SVG = (
    '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    '<style>#my-svg{content:"&lt;/style&gt;&lt;script&gt;alert(1)&lt;/script&gt;"}'
    '</style><text>safe</text></svg>'
)


def _write_cache(directory, sha, svg=BASE_SVG):
    (Path(directory) / (sha + '.svg')).write_text(svg, encoding='utf-8')


def _patch_render(monkeypatch, directory, render):
    monkeypatch.setattr(mermaid_diagrams, 'render', render)
    monkeypatch.setattr(mermaid_diagrams, '_cache_dir', lambda: Path(directory))


def _single_diagram(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA)
    return rich_markdown.render(MERMAID, render_diagrams=True)


def test_mermaid_fence_renders_inline_svg_with_hidden_source(monkeypatch, tmp_path):
    html = _single_diagram(monkeypatch, tmp_path)
    assert '<img' not in html
    assert '<svg' in html
    assert 'mermaid-diagram' in html
    assert 'data-mermaid-sha="{}"'.format(SHA) in html
    assert 'Diagram text' in html
    assert '<pre class="mermaid-source" hidden>' in html
    assert 'A[&quot;开始&quot;]' in html
    soup = BeautifulSoup(html, 'html.parser')
    assert soup.find('img', class_='mermaid-diagram') is None
    assert soup.find('svg', class_='mermaid-diagram') is not None
    assert soup.find('pre', class_='mermaid-source').has_attr('hidden')


def test_render_failure_falls_back_to_visible_source(monkeypatch):
    monkeypatch.setattr(mermaid_diagrams, 'render', lambda source: None)
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    assert 'mermaid-fallback' in html
    assert '<svg' not in html
    assert 'data-mermaid-sha' not in html
    assert '<pre class="mermaid-source"><code' in html
    assert 'flowchart LR' in html


def test_inline_failure_falls_back_without_breaking_the_page(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    # No cache file: inline_svg returns None, rendering must still succeed.
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    assert 'mermaid-fallback' in html
    assert '<svg' not in html
    assert 'flowchart LR' in html


def test_invalid_cached_svg_falls_back_to_source(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA, '<svg><g></svg>')
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    assert 'mermaid-fallback' in html
    assert '<svg' not in html
    assert 'flowchart LR' in html


def test_mermaid_is_code_only_when_diagram_rendering_is_disabled(monkeypatch):
    html = rich_markdown.render(MERMAID, render_diagrams=False)
    assert '<svg' not in html
    assert 'data-mermaid-sha' not in html
    assert 'mermaid-fallback' not in html
    assert 'flowchart LR' in html


def test_same_diagram_twice_gets_distinct_scopes(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA)
    html = rich_markdown.render(MERMAID + '\n' + MERMAID, render_diagrams=True)
    assert html.count('<svg') == 2
    ids = re.findall(r'<svg[^>]*\bid="([^"]+)"', html)
    assert len(ids) == 2 and len(set(ids)) == 2
    assert html.count('data-mermaid-sha="{}"'.format(SHA)) == 2
    assert 'url(#mmd-aaaaaaaaaaaaaaaa-1-arrow)' in html
    assert 'url(#mmd-aaaaaaaaaaaaaaaa-2-arrow)' in html


def test_two_different_diagrams_do_not_collide(monkeypatch, tmp_path):
    def fake_render(source):
        return SHA_OTHER if 'sequenceDiagram' in source else SHA

    _patch_render(monkeypatch, tmp_path, fake_render)
    _write_cache(tmp_path, SHA)
    _write_cache(tmp_path, SHA_OTHER)
    html = rich_markdown.render(MERMAID + '\n' + SEQUENCE, render_diagrams=True)
    assert html.count('<svg') == 2
    ids = re.findall(r'<svg[^>]*\bid="([^"]+)"', html)
    assert len(ids) == 2 and len(set(ids)) == 2
    assert any(identifier.startswith('mmd-aaaaaaaaaaaaaaaa-') for identifier in ids)
    assert any(identifier.startswith('mmd-bbbbbbbbbbbbbbbb-') for identifier in ids)


def test_inline_svg_rejects_bad_hashes_and_missing_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(mermaid_diagrams, '_cache_dir', lambda: Path(tmp_path))
    assert mermaid_diagrams.inline_svg('not-a-sha', 'scope') is None
    assert mermaid_diagrams.inline_svg('0' * 64, 'scope') is None


def test_html_for_outputs_inline_svg_not_img(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA)
    html = server.html_for(MERMAID.encode(), '.md', render_diagrams=True)
    assert '<svg' in html
    assert '<img' not in html


def test_malicious_style_cannot_escape_the_style_tag(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA, MALICIOUS_SVG)
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    assert 'mermaid-fallback' in html
    assert 'alert(1)' not in html
    soup = BeautifulSoup(html, 'html.parser')
    assert soup.find('script') is None


def test_beautifulsoup_roundtrip_keeps_svg_content_and_css(monkeypatch, tmp_path):
    _patch_render(monkeypatch, tmp_path, lambda source: SHA)
    _write_cache(tmp_path, SHA, ROUNDTRIP_SVG)
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    # The server's rewrite_html parses the page with BeautifulSoup('html.parser').
    soup = BeautifulSoup(html, 'html.parser')
    svg = soup.find('svg')
    assert svg is not None
    viewbox = svg.get('viewBox') or svg.get('viewbox')
    assert viewbox == '0 0 100 40'
    # html.parser lower-cases foreignObject; the HTML parser in the browser
    # restores the SVG spelling. The node and its text survive either way.
    foreign = soup.find('foreignobject') or soup.find('foreignObject')
    assert foreign is not None
    assert '可搜索 文字' in str(foreign)
    css = soup.find('style').get_text()
    assert 'font-family:"Recursive"' in css
    assert '> g' in css
    assert '&quot;' not in css
    serialized = str(soup)
    assert '<script' not in serialized
    assert 'onload' not in serialized
    assert 'javascript:' not in serialized


def test_ordinary_code_block_is_unchanged(monkeypatch):
    html = rich_markdown.render('```python\nprint(42)\n```\n', render_diagrams=True)
    assert '<svg' not in html
    assert 'mermaid-diagram' not in html
    assert 'class="nb">print' in html


def test_rendered_block_is_a_focusable_region(monkeypatch, tmp_path):
    html = _single_diagram(monkeypatch, tmp_path)
    soup = BeautifulSoup(html, 'html.parser')
    block = soup.find('div', class_='mermaid-block')
    assert block['tabindex'] == '0'
    assert block['role'] == 'region'
    assert block['aria-label'] == 'Mermaid 图表'


def test_source_fallback_is_not_a_focusable_region(monkeypatch):
    monkeypatch.setattr(mermaid_diagrams, 'render', lambda source: None)
    html = rich_markdown.render(MERMAID, render_diagrams=True)
    soup = BeautifulSoup(html, 'html.parser')
    block = soup.find('div', class_='mermaid-block')
    assert not block.has_attr('tabindex')
    assert not block.has_attr('role')
    assert not block.has_attr('aria-label')


def test_record_diagram_owners_merges_inline_svg_and_legacy_urls(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文\n', encoding='utf-8')
    db = tmp_path / 'db.sqlite3'
    item = server.register(db, source)
    inline = '<svg class="mermaid-diagram" data-mermaid-sha="{}"></svg>'.format(SHA)
    legacy = '<img src="/diagram/{}.svg" data-mermaid-sha="{}">'.format(SHA_OTHER, SHA)
    server.record_diagram_owners(db, item['id'], inline + legacy)
    with server.database(db) as connection:
        owners = [row['sha'] for row in connection.execute(
            'SELECT sha FROM diagram_owners WHERE document_id=? ORDER BY sha', (item['id'],))]
    # The inline attribute is enough without any /diagram URL, and a sha seen in
    # both forms is registered once.
    assert owners == [SHA, SHA_OTHER]


def test_diagram_requires_login_and_opens_for_any_account(tmp_path, monkeypatch):
    from test_delivery import app_for

    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文\n', encoding='utf-8')
    db = tmp_path / 'db.sqlite3'
    item = server.register(db, source)
    server.record_diagram_owners(
        db, item['id'], '<svg data-mermaid-sha="{}"></svg>'.format(SHA))
    cache = tmp_path / 'mermaid-cache'
    cache.mkdir()
    (cache / (SHA + '.svg')).write_text('<svg></svg>', encoding='utf-8')
    monkeypatch.setenv('LIVEFILE_MERMAID_CACHE', str(cache))
    client = app_for(db).test_client()
    # Signed in (the fixture logs in as admin): the cached diagram resolves.
    assert client.get('/diagram/{}.svg'.format(SHA)).status_code == 200
    # Anonymous: refused by the account gate before the route runs.
    client.post('/logout')
    assert client.get('/diagram/{}.svg'.format(SHA)).status_code == 401



def _comment_client(tmp_path):
    from test_delivery import app_for

    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文内容。\n', encoding='utf-8')
    db = tmp_path / 'db.sqlite3'
    item = server.register(db, source)
    return app_for(db).test_client(), item['id']


def _post_anchor(client, document_id, anchor):
    # No author field: the server stamps the signed-in account itself.
    return client.post(
        '/api/comments/{}'.format(document_id),
        json={'text': '评论', 'anchor': anchor},
        headers={'Origin': 'http://localhost', 'Host': 'localhost'},
    )


def _stored_anchor(client, document_id, comment_id):
    comments = client.get('/api/comments/{}'.format(document_id)).get_json()['comments']
    return next(comment['anchor'] for comment in comments if comment['id'] == comment_id)


def test_anchor_version_two_is_kept_and_version_one_is_the_legacy_default(tmp_path):
    client, document_id = _comment_client(tmp_path)
    created = _post_anchor(client, document_id, {
        'version': 2, 'exact': '正文', 'prefix': '', 'suffix': ''})
    assert created.status_code == 201
    assert _stored_anchor(client, document_id, created.get_json()['id'])['version'] == 2

    legacy = _post_anchor(client, document_id, {
        'exact': '正文', 'prefix': '', 'suffix': ''})
    assert legacy.status_code == 201
    # Absence means version 1 at read time, so it is not written back.
    assert 'version' not in _stored_anchor(client, document_id, legacy.get_json()['id'])


def test_anchor_version_rejects_unknown_values(tmp_path):
    client, document_id = _comment_client(tmp_path)
    for version in (0, 3, '2', True, None):
        response = _post_anchor(client, document_id, {
            'version': version, 'exact': '正文', 'prefix': '', 'suffix': ''})
        assert response.status_code == 400, version


def test_anchor_length_rules_are_unchanged(tmp_path):
    client, document_id = _comment_client(tmp_path)
    assert _post_anchor(client, document_id, {
        'version': 2, 'exact': '正文', 'prefix': 'p' * 128, 'suffix': 's' * 128}).status_code == 201
    assert _post_anchor(client, document_id, {
        'version': 2, 'exact': '正文', 'prefix': 'p' * 129, 'suffix': ''}).status_code == 400
