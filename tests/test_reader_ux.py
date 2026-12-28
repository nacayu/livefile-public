from bs4 import BeautifulSoup
import html
import json
import shutil
import subprocess
import tempfile
import tinycss2
from urllib.parse import urlsplit

import pytest

from test_delivery import app_for, publish


def test_reader_provides_collapsible_comments_and_selection_action(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n选中文字后批注。', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    view = BeautifulSoup(client.get(urlsplit(item['view_url']).path).data, 'html.parser')
    toggle = view.find(id='comments-toggle')
    panel = view.find(id='comments-panel')
    action = view.find(id='selection-popover')
    assert toggle and toggle.get('aria-expanded') == 'false'
    assert panel and panel.has_attr('hidden')
    assert action and action.has_attr('hidden')
    assert view.find(id='comments-close')


def test_selection_actions_are_a_fixed_two_button_menu(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    css = client.get('/static/view.css').data.decode('utf-8')
    rules = _css_rules(css)
    actions = _declarations(_qualified_rule(rules, '.selection-actions'))
    assert actions.get('position') == 'fixed', 'the selection menu floats without shifting the document'
    assert actions.get('display') == 'flex'
    assert _declarations(_qualified_rule(rules, '.selection-actions[hidden]')).get('display') == 'none'
    buttons = _declarations(_qualified_rule(rules, '.selection-popover, .selection-mark'))
    assert buttons.get('position', 'static') == 'static', 'the buttons sit inside the fixed wrapper'
    html = client.get(urlsplit(item['view_url']).path).data.decode('utf-8')
    assert 'id="selection-actions"' in html and 'id="selection-mark"' in html
    assert 'id="selection-popover"' in html


def test_rendered_markdown_loads_responsive_reader_styles(tmp_path):
    source = tmp_path / 'guide.md'
    (tmp_path / 'wide.png').write_bytes(b'wide image')
    source.write_text('# 标题\n\n![图](wide.png)', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    page = BeautifulSoup(client.get('/render/{}/guide.md'.format(item['id'])).data, 'html.parser')
    styles = page.find('link', attrs={'data-reader-style': 'true'})
    assert styles and styles['href'] == '/static/reader.css'
    assert client.get(styles['href']).status_code == 200
    assert client.get(page.find('img')['src']).status_code == 200


def _css_rules(css):
    return [rule for rule in tinycss2.parse_stylesheet(css, skip_whitespace=True, skip_comments=True)
            if rule.type in ('qualified-rule', 'at-rule')]


def _qualified_rule(rules, selector):
    return next(rule for rule in rules if rule.type == 'qualified-rule'
                and tinycss2.serialize(rule.prelude).strip() == selector)


def _declarations(rule):
    return {decl.name: tinycss2.serialize(decl.value).strip()
            for decl in tinycss2.parse_declaration_list(rule.content, skip_whitespace=True, skip_comments=True)
            if decl.type == 'declaration'}


def _flatten_rules(rules):
    for rule in rules:
        if rule.type == 'qualified-rule':
            yield rule
        elif rule.type == 'at-rule' and rule.content is not None:
            yield from _flatten_rules(_css_rules(tinycss2.serialize(rule.content)))


def _selector(rule):
    return tinycss2.serialize(rule.prelude).strip()


def test_markdown_fold_controls_are_touch_sized_and_never_display_hidden_sections(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    css = client.get('/static/reader.css').data.decode('utf-8')
    rules = list(_flatten_rules(_css_rules(css)))

    fold_rules = [rule for rule in rules if '.reader-fold-toggle' in _selector(rule)]
    assert fold_rules, 'reader.css defines heading fold controls'
    sized = False
    for rule in fold_rules:
        declarations = _declarations(rule)
        width = declarations.get('min-width', '')
        height = declarations.get('min-height', '')
        if width.endswith('px') and height.endswith('px') and float(width[:-2]) >= 40 and float(height[:-2]) >= 40:
            sized = True
    assert sized, 'a fold control rule sets a minimum 40x40px touch target'

    for rule in rules:
        selector = _selector(rule)
        if '.reader-fold-body' not in selector and 'until-found' not in selector:
            continue
        assert _declarations(rule).get('display') != 'none', \
            'collapsed fold sections must keep hidden="until-found" behaviour: ' + selector


def test_outline_and_comments_keep_desktop_columns_and_use_narrow_overlay_drawers(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    css = client.get('/static/view.css').data.decode('utf-8')
    rules = _css_rules(css)

    desktop_columns = _declarations(_qualified_rule(rules, 'main.outline-open.comments-open'))
    assert desktop_columns['grid-template-columns'] == 'var(--outline-width, 240px) minmax(0, 1fr) 340px'
    assert _declarations(_qualified_rule(rules, 'main.outline-open'))['grid-template-columns'] == 'var(--outline-width, 240px) minmax(0, 1fr)'
    assert _declarations(_qualified_rule(rules, 'main.comments-open'))['grid-template-columns'] == 'minmax(0, 1fr) 340px'
    assert _declarations(_qualified_rule(rules, 'aside')).get('position', 'static') == 'static'
    assert _declarations(_qualified_rule(rules, '.outline')).get('position') == 'relative'
    resizer = _declarations(_qualified_rule(rules, 'main.outline-open > .outline-resizer'))
    assert resizer.get('cursor') == 'col-resize', 'the outline resizer advertises horizontal dragging'
    assert resizer.get('width') == '8px'
    assert _declarations(_qualified_rule(rules, 'main:not(.outline-open) > .outline-resizer')).get('display') == 'none', \
        'the handle disappears with the outline'
    for level, padding in ((2, '18px'), (3, '28px'), (4, '38px'), (5, '48px'), (6, '58px')):
        selector = '.outline-list .lvl-{} > a'.format(level)
        assert _declarations(_qualified_rule(rules, selector))['padding-left'] == padding

    tablet = next(rule for rule in rules if rule.type == 'at-rule'
                  and rule.at_keyword == 'media' and '1100px' in tinycss2.serialize(rule.prelude))
    tablet_rules = _css_rules(tinycss2.serialize(tablet.content))
    narrow_main = _declarations(_qualified_rule(
        tablet_rules, 'main, main.outline-open, main.comments-open, main.outline-open.comments-open'))
    assert narrow_main['display'] == 'flex'
    assert narrow_main['flex-direction'] == 'column'
    assert narrow_main['height'] == 'calc(100dvh - 56px)'
    assert _declarations(_qualified_rule(tablet_rules, '#outline-resizer')).get('display') == 'none', \
        'narrow drawers keep their fixed overlay width'
    reader = _declarations(_qualified_rule(tablet_rules, '.reading'))
    assert reader.get('height') == 'auto'
    assert reader.get('flex') == '1 1 auto'
    assert reader.get('min-height') == '0'
    assert _declarations(_qualified_rule(tablet_rules, '.reading iframe')).get('flex') == '1 1 auto'
    drawer = _declarations(_qualified_rule(tablet_rules, '#outline, #comments-panel'))
    assert drawer['position'] == 'fixed'
    assert drawer['top'] == '56px'
    assert drawer['bottom'] == '0'
    assert drawer['width'] == 'min(360px, 88vw)'
    assert drawer['z-index'] == '5'
    backdrop = _declarations(_qualified_rule(tablet_rules, '.reader-drawer-backdrop'))
    assert backdrop['position'] == 'fixed'
    assert backdrop['z-index'] == '4'

    mobile = next(rule for rule in rules if rule.type == 'at-rule'
                  and rule.at_keyword == 'media' and '760px' in tinycss2.serialize(rule.prelude))
    mobile_rules = _css_rules(tinycss2.serialize(mobile.content))
    mobile_main = _declarations(_qualified_rule(
        mobile_rules, 'main, main.outline-open, main.comments-open, main.outline-open.comments-open'))
    assert mobile_main['height'] == 'calc(100dvh - var(--topbar-h, 56px))'
    assert _declarations(_qualified_rule(mobile_rules, '.top-actions #outline-show'))['order'] == '-2'
    assert _declarations(_qualified_rule(mobile_rules, '.top-actions #comments-toggle'))['order'] == '-1'
    assert _declarations(_qualified_rule(mobile_rules, '#outline, #comments-panel'))['top'] == 'var(--topbar-h, 56px)'
    assert _declarations(_qualified_rule(mobile_rules, '.reader-drawer-backdrop'))['inset'] == 'var(--topbar-h, 56px) 0 0'

    assert client.get('/render/{}/guide.md'.format(item['id'])).status_code == 200


def test_rendered_mermaid_block_has_zoom_and_keyboard_focus_affordances(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    css = client.get('/static/reader.css').data.decode('utf-8')
    rules = list(_flatten_rules(_css_rules(css)))

    diagram = next(rule for rule in rules
                   if rule.type == 'qualified-rule' and _selector(rule) == '.mermaid-diagram')
    assert _declarations(diagram).get('cursor') == 'zoom-in'

    focus = [rule for rule in rules
             if rule.type == 'qualified-rule' and _selector(rule) == '.mermaid-block:focus-visible']
    assert focus, 'reader.css defines a keyboard focus ring for a rendered diagram block'
    focus_declarations = _declarations(focus[0])
    assert focus_declarations.get('outline', '').startswith('2px solid')
    assert focus_declarations.get('outline-offset') == '3px'


def test_reader_can_post_a_comment_but_delete_stays_forbidden(tmp_path, monkeypatch):
    import re as _re
    import server

    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    db = tmp_path / 'db.sqlite3'
    item = server.register(db, source)
    client = app_for(db).test_client()
    # The shared fixture signs every client in as admin; switch this one to a
    # freshly registered regular account through the real forms.
    client.post('/logout')
    page = client.get('/register')
    csrf = _re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    assert client.post('/register', data={
        'user': 'reader1', 'password': 'reader-pass-123',
        'confirm': 'reader-pass-123', 'csrf': csrf}).status_code == 302
    page = client.get('/login')
    csrf = _re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    assert client.post('/login', data={
        'user': 'reader1', 'password': 'reader-pass-123', 'csrf': csrf}).status_code == 302
    headers = {'Origin': 'http://localhost', 'Host': 'localhost'}
    created = client.post('/api/comments/{}'.format(item['id']),
                          json={'text': '读者评论'}, headers=headers)
    assert created.status_code == 201
    comment_id = created.get_json()['id']
    # The UI hides the button, but the server still rejects DELETE for a reader.
    deleted = client.delete('/api/comments/{}/{}'.format(item['id'], comment_id), headers=headers)
    assert deleted.status_code == 403



def _reader_css(tmp_path):
    client = app_for(tmp_path / 'db.sqlite').test_client()
    return client.get('/static/reader.css').data.decode('utf-8')


def test_default_text_width_is_full_and_ch_limits_are_opt_in(tmp_path):
    rules = list(_flatten_rules(_css_rules(_reader_css(tmp_path))))
    text_blocks = ':where(p, ul, ol, dl, blockquote, h1, h2, h3, h4, h5, h6)'
    default = _qualified_rule(rules, text_blocks)
    assert _declarations(default)['max-width'] == 'none', \
        'prose must use the whole reading column by default'
    for value, measure in (('narrow', '64ch'), ('standard', '72ch'), ('wide', '88ch')):
        rule = _qualified_rule(
            rules, 'html[data-text-width="{}"] {}'.format(value, text_blocks))
        assert _declarations(rule)['max-width'] == measure


def test_page_width_and_content_zoom_use_data_attributes(tmp_path):
    rules = list(_flatten_rules(_css_rules(_reader_css(tmp_path))))
    body = _declarations(_qualified_rule(rules, 'body'))
    assert '1120px' in body['max-width']
    assert 'var(--lf-content-zoom' in body['max-width']
    assert 'var(--lf-content-zoom' in body['zoom']
    assert 'var(--lf-content-zoom' in body['width']

    wide = next(rule for rule in rules if rule.type == 'qualified-rule'
                and 'html[data-page-width="wide"] body' in _selector(rule))
    assert '1440px' in _declarations(wide)['max-width']
    full = next(rule for rule in rules if rule.type == 'qualified-rule'
                and 'html[data-page-width="full"] body' in _selector(rule))
    assert _declarations(full)['max-width'] == 'none'

    for zoom in range(80, 161, 10):
        rule = next(rule for rule in rules if rule.type == 'qualified-rule'
                    and 'html[data-content-zoom="{}"]'.format(zoom) in _selector(rule))
        assert abs(float(_declarations(rule)['--lf-content-zoom']) - zoom / 100) < 1e-9


def test_tables_keep_local_horizontal_scroll_and_break_long_cells(tmp_path):
    rules = list(_flatten_rules(_css_rules(_reader_css(tmp_path))))
    table = _declarations(_qualified_rule(rules, 'table'))
    assert table['width'] == 'max-content'
    assert table['max-width'] == '100%'
    assert table['overflow-x'] == 'auto'
    cells = _declarations(_qualified_rule(rules, 'th, td'))
    assert cells['overflow-wrap'] == 'anywhere', \
        'long identifiers must wrap inside a cell instead of widening the first column'
    header = _declarations(_qualified_rule(rules, 'th'))
    assert header['font-weight'] == '600'
    assert header['background'] != 'transparent'


def _chrome_binary():
    for name in ('google-chrome', 'chromium', 'chromium-browser'):
        path = shutil.which(name)
        if path:
            return path
    return None


def _measure_layout(chrome, page, width, height):
    # A private profile and a private /dev/shm keep this measurement stable when
    # other tests start their own Chrome in the same run.
    profile = tempfile.mkdtemp(prefix='lf-layout-chrome-')
    try:
        result = subprocess.run(
            [chrome, '--headless=new', '--no-sandbox', '--disable-gpu',
             '--disable-dev-shm-usage', '--no-first-run',
             '--user-data-dir={}'.format(profile),
             '--allow-file-access-from-files',
             '--window-size={},{}'.format(width, height), '--virtual-time-budget=3000',
             '--dump-dom', page.as_uri()],
            capture_output=True, text=True, timeout=90,
        )
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    assert result.returncode == 0, result.stderr[-1000:]
    marker = 'data-result="'
    start = result.stdout.find(marker)
    assert start >= 0, 'the measurement script did not run'
    start += len(marker)
    end = result.stdout.find('"', start)
    return json.loads(html.unescape(result.stdout[start:end]))


def test_computed_layout_keeps_full_prose_as_wide_as_tables_in_a_real_browser(tmp_path):
    """A real layout engine proves the full column, the zoom bounds and reflow.

    jsdom has no box model, so this is the browser-backed acceptance check:
    with the default/full text width a paragraph and a table are the same width,
    only an explicit narrow choice shrinks prose, 160% zoom never creates
    page-level horizontal scroll, and a 390px iframe keeps a long identifier
    inside its cell instead of pushing other columns off-screen.
    """
    chrome = _chrome_binary()
    if not chrome:
        pytest.skip('no Chromium binary for the computed-style check')
    repo = __import__('pathlib').Path(__file__).resolve().parents[1]
    long_cell = 'A' * 400
    page = tmp_path / 'measure.html'
    page.write_text(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<link rel="stylesheet" href="{theme}">'
        '<link rel="stylesheet" href="{reader}"></head><body>'
        '<p id="p">正文文字正文文字正文文字正文文字正文文字正文文字正文文字正文文字。</p>'
        '<table id="t"><thead><tr><th>列一</th><th>列二</th></tr></thead>'
        '<tbody><tr><td>单元格</td><td>单元格</td></tr></tbody></table>'
        '<table id="wide"><tbody><tr><td id="first">{long_cell}</td><td>尾列</td></tr></tbody></table>'
        '<div class="mermaid-block" id="mb"><svg class="mermaid-diagram" '
        'viewBox="0 0 900 80" style="width:900px;height:80px"></svg></div>'
        '<script>'
        'function snap(){{var p=document.getElementById("p"),t=document.getElementById("t"),'
        'w=document.getElementById("wide");'
        'return {{pw:p.getBoundingClientRect().width,tw:t.getBoundingClientRect().width,'
        'pmax:getComputedStyle(p).maxWidth,'
        'scrollW:document.documentElement.scrollWidth,'
        'clientW:document.documentElement.clientWidth,'
        'tableScrollW:w.scrollWidth,tableClientW:w.clientWidth,'
        'firstW:document.getElementById("first").getBoundingClientRect().width,'
        'mermaidOverflow:getComputedStyle(document.getElementById("mb")).overflowX}};}}'
        'var out={{}};'
        'document.documentElement.setAttribute("data-text-width","full");out.full=snap();'
        'document.documentElement.setAttribute("data-text-width","narrow");out.narrow=snap();'
        'document.documentElement.setAttribute("data-text-width","standard");out.standard=snap();'
        'document.documentElement.setAttribute("data-text-width","full");'
        'document.documentElement.setAttribute("data-content-zoom","160");out.zoom160=snap();'
        'document.documentElement.setAttribute("data-page-width","full");out.fullZoom160=snap();'
        'document.body.setAttribute("data-result",JSON.stringify(out));'
        '</script></body></html>'.format(
            theme=(repo / 'static' / 'theme.css').as_uri(),
            reader=(repo / 'static' / 'reader.css').as_uri(),
            long_cell=long_cell,
        )
    )

    wide = _measure_layout(chrome, page, 1400, 900)
    full = wide['full']
    assert full['pmax'] == 'none'
    assert abs(full['pw'] - full['tw']) <= 2, \
        'default prose must be as wide as the table, not about half: {}'.format(full)
    assert wide['narrow']['pw'] < wide['narrow']['tw'] * 0.75, \
        'an explicit narrow choice is the only thing that limits prose'
    assert wide['standard']['pw'] < wide['standard']['tw']
    for key in ('zoom160', 'fullZoom160'):
        assert wide[key]['scrollW'] <= wide[key]['clientW'] + 1, \
            'content zoom must not create page-level horizontal scroll: {}'.format(wide[key])
    assert wide['full']['tableScrollW'] <= wide['full']['tableClientW'] + 1
    assert wide['full']['mermaidOverflow'] == 'auto'

    # Headless Chrome clamps its window to 500px, so a 390px iframe gives the
    # real narrow viewport the shell would get on a phone.
    narrow_page = tmp_path / 'narrow.html'
    narrow_page.write_text(
        '<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0">'
        '<iframe id="f" src="{}" style="width:390px;height:800px;border:0"></iframe>'
        '<script>'
        'document.getElementById("f").addEventListener("load",function(event){{'
        'var doc=event.target.contentDocument;'
        'function snap(){{var p=doc.getElementById("p"),t=doc.getElementById("t"),'
        'w=doc.getElementById("wide");'
        'return {{pw:p.getBoundingClientRect().width,tw:t.getBoundingClientRect().width,'
        'scrollW:doc.documentElement.scrollWidth,'
        'clientW:doc.documentElement.clientWidth,'
        'tableScrollW:w.scrollWidth,tableClientW:w.clientWidth,'
        'firstW:doc.getElementById("first").getBoundingClientRect().width,'
        'mermaidOverflow:doc.defaultView.getComputedStyle(doc.getElementById("mb")).overflowX}};}}'
        'function set(name,value){{doc.documentElement.setAttribute(name,value);}}'
        'var out={{}};'
        'set("data-text-width","full");out.full=snap();'
        'set("data-content-zoom","160");out.zoom160=snap();'
        'document.body.setAttribute("data-result",JSON.stringify(out));'
        '}});'
        '</script></body></html>'.format(page.name)
    )
    narrow = _measure_layout(chrome, narrow_page, 1400, 900)
    assert narrow['full']['clientW'] <= 390, 'the iframe provides the narrow viewport'
    assert narrow['full']['scrollW'] <= narrow['full']['clientW'] + 1, \
        'a 390px viewport must not get page-level horizontal scroll: {}'.format(narrow['full'])
    assert narrow['zoom160']['scrollW'] <= narrow['zoom160']['clientW'] + 1
    assert narrow['full']['tableScrollW'] <= narrow['full']['tableClientW'] + 1, \
        'long cells wrap instead of pushing columns off-screen at 390px'
    assert narrow['full']['firstW'] < narrow['full']['clientW'] * 0.6, \
        'the first column stays clearly narrower than the 390px container: {}'.format(narrow['full'])
    assert narrow['full']['mermaidOverflow'] == 'auto'
