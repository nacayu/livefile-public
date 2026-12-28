"""Documents that ship their own theme, or live in a subdirectory, must still render.

Three defects found by auditing every published page in a browser:

  * a page with <html data-theme="dark"> kept pale text while reader.css painted
    the body white, so the text disappeared (contrast 1.1–1.6);
  * a page in a subdirectory linking "../assets/report.css" had that stylesheet
    rewritten to about:blank, because the asset scan stopped at the page's own
    directory, so the page rendered with no styling at all;
  * the portal listed the same file once per alias (five cards for one deck) and
    showed no summary, no date and no comment count.
"""
from bs4 import BeautifulSoup
import tinycss2
from urllib.parse import urlsplit

from server import register_alias, register_site
from test_delivery import app_for, publish


def render(tmp_path, html, name='guide.html'):
    source = tmp_path / name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(html, encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    response = client.get('/render/{}/{}'.format(item['id'], name))
    assert response.status_code == 200
    return response.data.decode('utf-8'), item


def test_document_theme_follows_reader_default_not_the_source_document(tmp_path):
    page, _ = render(tmp_path, '<!doctype html><html data-theme="dark"><body>'
                               '<body data-theme="dark"><p>x</p></body></html>')
    soup = BeautifulSoup(page, 'html.parser')
    assert soup.html['data-theme'] == 'auto', 'an unconfigured reader defaults to auto'
    assert soup.body['data-theme'] == 'auto'
    schemes = [m['content'] for m in soup.find_all('meta', attrs={'name': 'color-scheme'})]
    # Native controls must follow the reader's theme; a pinned "light only" meta
    # would block that. The data-theme attributes are the actual contract.
    assert 'light only' not in schemes


def test_reader_defaults_do_not_outrank_document_component_rules(tmp_path):
    """`a` and `code` are styled through :where(), so `.topbar a` still wins.

    Before this, reader.css coloured every link blue, including links inside a
    document's own dark toolbar, which made them unreadable.
    """
    client = app_for(tmp_path / 'db.sqlite').test_client()
    reader = client.get('/static/reader.css').data.decode('utf-8')
    for selector in (':where(a)', ':where(code)'):
        assert selector in reader, selector
    assert '\ncode {' not in reader and '\na {' not in reader, \
        'a bare element rule would outrank the document component selectors'


def test_asset_outside_the_page_directory_but_inside_the_site_is_published(tmp_path):
    site = tmp_path / 'site'
    (site / 'assets').mkdir(parents=True)
    (site / 'assets' / 'report.css').write_text('body { color: #333 }', encoding='utf-8')
    page = site / 'browser' / 'index.html'
    page.parent.mkdir()
    page.write_text('<link rel="stylesheet" href="../assets/report.css"><p>x</p>', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    register_site(db, 'demo', site, 'Demo site')
    item = publish(db, page)
    client = app_for(db).test_client()
    rendered = client.get('/render/{}/index.html'.format(item['id'])).data.decode('utf-8')
    assert 'about:blank' not in rendered, 'the stylesheet must be reachable'
    links = BeautifulSoup(rendered, 'html.parser').find_all('link', rel='stylesheet')
    document_links = [tag for tag in links
                      if not tag.get('data-reader-style') and not tag.get('data-theme-style')]
    assert len(document_links) == 1, 'the document stylesheet must be kept and reachable'
    assert client.get(document_links[0]['href']).data == b'body { color: #333 }'


def test_portal_lists_each_document_once_with_metadata(tmp_path):
    source = tmp_path / 'deck.html'
    source.write_text('<html><head><meta name="description" content="Deck summary">'
                      '<title>Deck</title></head><body><p>x</p></body></html>', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    for alias in ('deck', 'extllm/deck', 'extllm/review/deck.html'):
        register_alias(db, alias, item['id'], 'Deck', 'External', 'Summary')
    client = app_for(db).test_client()
    page = client.get('/').data.decode('utf-8')
    assert page.count('href="/view/deck"') == 1, 'one card per document, using the shortest alias'
    assert 'Deck summary' in page and 'MB' in page


def test_portal_summarises_markdown_by_its_first_paragraph(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# Title\n\n本文总结两份设计，**重点**是路线。\n继续一行。\n\n## Next\n', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    register_alias(db, 'rvg/guide.html', item['id'], 'Guide', 'RVG', 'Design')
    page = app_for(db).test_client().get('/').data.decode('utf-8')
    assert '本文总结两份设计，重点是路线。 继续一行。' in page
    assert '**' not in page and '# Title' not in page, 'markup must not leak into the card'


# ---------------------------------------------------------------------------
# Theme contract: eight choices, server-rendered initial theme, CSS palettes.
# ---------------------------------------------------------------------------

THEMES = ('auto', 'light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper')
EXPLICIT_THEMES = ('light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper')

REQUIRED_TOKENS = (
    '--lf-canvas', '--lf-surface', '--lf-surface-subtle', '--lf-surface-raised',
    '--lf-text', '--lf-text-muted', '--lf-border', '--lf-border-strong',
    '--lf-accent', '--lf-accent-strong', '--lf-accent-soft', '--lf-on-accent',
    '--lf-success', '--lf-success-soft', '--lf-warning', '--lf-warning-soft',
    '--lf-danger', '--lf-danger-soft', '--lf-info', '--lf-info-soft',
    '--lf-code-bg', '--lf-code-text', '--lf-selection-bg', '--lf-selection-text',
    '--lf-hero-start', '--lf-hero-end', '--lf-hero-text',
    '--lf-radius-sm', '--lf-radius-md', '--lf-radius-lg',
    '--lf-font-sans', '--lf-font-mono',
)
COMPAT_ALIASES = (
    '--paper', '--paper-2', '--ink', '--ink-2', '--muted', '--line',
    '--line-strong', '--accent', '--accent-2', '--red', '--blue',
)
# The six palette anchors fixed by the contract, using the final accessible
# values from static/theme.css (upstream colours that failed 4.5:1 were
# replaced by the nearest accessible shade of the same hue).
PALETTES = {
    'light': ('#e6e9ef', '#eff1f5', '#4c4f69', '#696b81', '#ccd0da', '#1d62ed'),
    'dark': ('#11111b', '#1e1e2e', '#cdd6f4', '#a6adc8', '#313244', '#89b4fa'),
    'vscode': ('#1e1e1e', '#252526', '#d4d4d4', '#9d9d9d', '#3c3c3c', '#3293dc'),
    'tokyo': ('#1f2335', '#24283b', '#c0caf5', '#a9b1d6', '#3b4261', '#7aa2f7'),
    'github': ('#0d1117', '#161b22', '#e6edf3', '#8b949e', '#30363d', '#2f81f7'),
    'green': ('#eef4ec', '#f8fbf5', '#24332a', '#5f6f62', '#ccd8c9', '#2f6b4f'),
    'paper': ('#eee8d5', '#fdf6e3', '#52676e', '#5f737b', '#ddd6c1', '#2074b0'),
}
PALETTE_TOKENS = ('--lf-canvas', '--lf-surface', '--lf-text', '--lf-text-muted',
                  '--lf-border', '--lf-accent')


def _theme_css(tmp_path):
    client = app_for(tmp_path / 'db.sqlite').test_client()
    response = client.get('/static/theme.css')
    assert response.status_code == 200
    return response.data.decode('utf-8')


def _rules(css):
    return [rule for rule in tinycss2.parse_stylesheet(css, skip_whitespace=True, skip_comments=True)
            if rule.type in ('qualified-rule', 'at-rule')]


def _selector(rule):
    return tinycss2.serialize(rule.prelude).strip()


def _declarations(rule):
    return {decl.name: tinycss2.serialize(decl.value).strip()
            for decl in tinycss2.parse_declaration_list(rule.content, skip_whitespace=True, skip_comments=True)
            if decl.type == 'declaration'}


def _theme_rule(rules, theme):
    return next(rule for rule in rules if rule.type == 'qualified-rule'
                and _selector(rule) == '[data-theme="{}"]'.format(theme))


def _auto_dark_declarations(rules):
    dark_media = next(rule for rule in rules if rule.type == 'at-rule'
                      and rule.at_keyword == 'media'
                      and 'prefers-color-scheme' in _selector(rule)
                      and 'dark' in _selector(rule))
    dark_rules = [rule for rule in tinycss2.parse_stylesheet(
        tinycss2.serialize(dark_media.content), skip_whitespace=True, skip_comments=True)
        if rule.type == 'qualified-rule']
    dark_auto = next(rule for rule in dark_rules if _selector(rule) == '[data-theme="auto"]')
    return _declarations(dark_auto)


def test_theme_css_declares_every_token_and_legacy_alias(tmp_path):
    css = _theme_css(tmp_path)
    root = next(rule for rule in _rules(css) if rule.type == 'qualified-rule'
                and _selector(rule) == ':root')
    declarations = _declarations(root)
    missing = [token for token in REQUIRED_TOKENS if token not in declarations]
    assert not missing, 'theme.css :root is missing tokens: {}'.format(missing)
    missing_alias = [token for token in COMPAT_ALIASES if token not in declarations]
    assert not missing_alias, 'theme.css is missing compatibility aliases: {}'.format(missing_alias)


def test_theme_css_assigns_the_eight_themes_and_auto_dark(tmp_path):
    css = _theme_css(tmp_path)
    rules = _rules(css)
    for theme in EXPLICIT_THEMES:
        declarations = _declarations(_theme_rule(rules, theme))
        for token, expected in zip(PALETTE_TOKENS, PALETTES[theme]):
            assert declarations[token] == expected, '{} {}'.format(theme, token)

    auto = _declarations(_theme_rule(rules, 'auto'))
    for token, expected in zip(PALETTE_TOKENS, PALETTES['light']):
        assert auto[token] == expected, 'auto defaults to light: {}'.format(token)

    dark_declarations = _auto_dark_declarations(rules)
    for token, expected in zip(PALETTE_TOKENS, PALETTES['dark']):
        assert dark_declarations[token] == expected, 'auto dark {}'.format(token)

    root = next(rule for rule in rules if rule.type == 'qualified-rule'
                and _selector(rule) == ':root')
    root_declarations = _declarations(root)
    for token, expected in zip(PALETTE_TOKENS, PALETTES['light']):
        assert root_declarations[token] == expected, ':root {}'.format(token)


def _render_with_theme(tmp_path, query=None, cookie=None, body='<p>x</p>'):
    source = tmp_path / 'guide.html'
    source.write_text('<!doctype html><html><body>' + body + '</body></html>', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    if cookie:
        client.set_cookie('livefile-theme', cookie)
    path = '/render/{}/guide.html'.format(item['id'])
    if query is not None:
        path += '?' + query
    response = client.get(path)
    assert response.status_code == 200
    return BeautifulSoup(response.data.decode('utf-8'), 'html.parser'), client


def test_render_defaults_to_auto(tmp_path):
    soup, _ = _render_with_theme(tmp_path)
    assert soup.html['data-theme'] == 'auto'
    assert soup.body['data-theme'] == 'auto'


def test_render_accepts_all_eight_themes(tmp_path):
    for theme in THEMES:
        soup, _ = _render_with_theme(tmp_path, query='theme=' + theme)
        assert soup.html['data-theme'] == theme
        assert soup.body['data-theme'] == theme


def test_render_url_theme_beats_cookie(tmp_path):
    soup, _ = _render_with_theme(tmp_path, query='theme=green', cookie='dark')
    assert soup.html['data-theme'] == 'green'


def test_render_uses_cookie_theme_before_auto(tmp_path):
    soup, _ = _render_with_theme(tmp_path, cookie='paper')
    assert soup.html['data-theme'] == 'paper'
    assert soup.body['data-theme'] == 'paper'


def test_render_invalid_theme_falls_back_to_cookie_then_auto(tmp_path):
    soup, _ = _render_with_theme(tmp_path, query='theme=sepia', cookie='dark')
    assert soup.html['data-theme'] == 'dark', 'an invalid URL value must fall through to the cookie'
    soup, _ = _render_with_theme(tmp_path, query='theme=sepia')
    assert soup.html['data-theme'] == 'auto', 'an invalid URL value without a cookie falls back to auto'


def test_render_loads_theme_tokens_for_the_iframe(tmp_path):
    soup, client = _render_with_theme(tmp_path)
    theme_link = soup.find('link', attrs={'data-theme-style': 'true'})
    assert theme_link and theme_link['href'] == '/static/theme.css'
    assert client.get(theme_link['href']).status_code == 200
    reader_link = soup.find('link', attrs={'data-reader-style': 'true'})
    assert reader_link and reader_link['href'] == '/static/reader.css'


def test_view_shell_loads_theme_css_first_and_theme_js_synchronously(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    view = BeautifulSoup(client.get(urlsplit(item['view_url']).path).data, 'html.parser')
    head_links = view.head.find_all('link', rel='stylesheet')
    assert head_links and head_links[0]['href'] == '/static/theme.css', \
        'theme.css must load before every other stylesheet'
    scripts = [script for script in view.head.find_all('script') if script.get('src')]
    theme_scripts = [script for script in scripts if script['src'].endswith('/static/theme.js')]
    assert theme_scripts, 'theme.js must be loaded from the head'
    assert not theme_scripts[0].has_attr('defer') and not theme_scripts[0].has_attr('async'), \
        'theme.js must run synchronously so the root theme is set before first paint'
    menu = view.select_one('[data-theme-menu]')
    assert menu is not None and menu.name == 'span'
    assert view.find(id='theme-toggle') is None, 'the old binary toggle button is gone'


def test_theme_on_accent_stays_readable_on_every_theme(tmp_path):
    rules = _rules(_theme_css(tmp_path))
    profiles = [(theme, _declarations(_theme_rule(rules, theme))) for theme in EXPLICIT_THEMES]
    profiles.append(('auto (light)', _declarations(_theme_rule(rules, 'auto'))))
    profiles.append(('auto (dark)', _auto_dark_declarations(rules)))
    for label, declarations in profiles:
        ratio = _contrast(declarations['--lf-on-accent'], declarations['--lf-accent'])
        assert ratio >= 4.5, '{} on-accent is {:.2f}:1'.format(label, ratio)


def test_view_forwards_a_temporary_url_theme_to_the_iframe_only(tmp_path):
    source = tmp_path / 'guide.md'
    source.write_text('# 标题\n\n正文', encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    path = urlsplit(item['view_url']).path

    themed = BeautifulSoup(client.get(path + '?theme=green').data, 'html.parser')
    assert 'theme=green' in themed.find(id='document-frame')['src']

    default = BeautifulSoup(client.get(path).data, 'html.parser')
    assert 'theme=' not in default.find(id='document-frame')['src'], \
        'no temporary override means the iframe resolves the cookie itself'

    invalid = BeautifulSoup(client.get(path + '?theme=sepia').data, 'html.parser')
    assert 'theme=' not in invalid.find(id='document-frame')['src'], \
        'an invalid URL theme must not be forwarded'


# ---------------------------------------------------------------------------
# Portal pages (catalog, staging, ranking) share the same theme shell.
# ---------------------------------------------------------------------------

def _portal_client(tmp_path):
    db = tmp_path / 'db.sqlite'
    source = tmp_path / 'guide.md'
    source.write_text('# Guide\n\n本文总结。', encoding='utf-8')
    item = publish(db, source)
    register_alias(db, 'rvg/guide.html', item['id'], 'Guide', 'RVG', 'Design')
    return app_for(db).test_client()


def _portal_paths(client):
    ranking = BeautifulSoup(client.get('/ranking').data, 'html.parser')
    tag_link = next(link['href'] for link in ranking.find_all('a', href=True)
                    if '/ranking/tag/' in link['href'])
    return '/', '/staging', '/ranking', tag_link


def test_portal_templates_share_the_theme_shell(tmp_path):
    client = _portal_client(tmp_path)
    for path in _portal_paths(client):
        response = client.get(path)
        assert response.status_code == 200, path
        soup = BeautifulSoup(response.data.decode('utf-8'), 'html.parser')
        assert soup.html.get('data-theme') == 'auto', path
        theme_meta = soup.find('meta', attrs={'name': 'livefile-theme'})
        assert theme_meta and theme_meta['content'] == 'auto', path
        assert soup.find('meta', attrs={'name': 'livefile-base'}) is not None, path

        links = soup.head.find_all('link', rel='stylesheet')
        assert links and urlsplit(links[0]['href']).path == '/static/theme.css', path
        scripts = soup.head.find_all('script', src=True)
        theme_js = [script for script in scripts
                    if urlsplit(script['src']).path == '/static/theme.js']
        assert theme_js, path
        assert not theme_js[0].has_attr('defer') and not theme_js[0].has_attr('async'), \
            '{} must set the root theme before first paint'.format(path)
        assert soup.select_one('[data-theme-menu]') is not None, path


def test_catalog_card_cta_drops_the_arrow(tmp_path):
    page = _portal_client(tmp_path).get('/').data.decode('utf-8')
    assert '阅读并讨论 →' not in page
    assert '阅读并讨论' in page


def _rgb(value):
    value = value.strip().lstrip('#')
    if len(value) == 3:
        value = ''.join(char * 2 for char in value)
    return tuple(int(value[index:index + 2], 16) / 255 for index in (0, 2, 4))


def _luminance(value):
    def channel(component):
        return component / 12.92 if component <= 0.04045 \
            else ((component + 0.055) / 1.055) ** 2.4
    red, green, blue = (channel(component) for component in _rgb(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(foreground, background):
    one, two = _luminance(foreground), _luminance(background)
    high, low = max(one, two), min(one, two)
    return (high + 0.05) / (low + 0.05)


HERO_TOKENS = ('--lf-hero-start', '--lf-hero-end', '--lf-hero-text')


def _assert_hero_contrast(declarations, label):
    missing = [token for token in HERO_TOKENS if token not in declarations]
    assert not missing, '{} is missing hero tokens: {}'.format(label, missing)
    for stop in ('--lf-hero-start', '--lf-hero-end'):
        ratio = _contrast(declarations['--lf-hero-text'], declarations[stop])
        assert ratio >= 4.5, '{} hero text on {} is {:.2f}:1'.format(label, stop, ratio)


def test_theme_css_hero_tokens_meet_contrast_in_every_theme(tmp_path):
    rules = _rules(_theme_css(tmp_path))
    for theme in EXPLICIT_THEMES:
        _assert_hero_contrast(_declarations(_theme_rule(rules, theme)), theme)
    _assert_hero_contrast(_declarations(_theme_rule(rules, 'auto')), 'auto (light)')
    _assert_hero_contrast(_auto_dark_declarations(rules), 'auto (dark)')


# Every foreground/background pair the palette must keep readable, including
# the auto light and auto dark profiles. The recorded minimum is 4.60:1
# (vscode success/success-soft); nothing here may drop below 4.5:1.
CONTRAST_PAIRS = (
    ('text', 'surface'),
    ('text-muted', 'surface'),
    ('accent', 'surface'),
    ('on-accent', 'accent'),
    ('success', 'success-soft'),
    ('warning', 'warning-soft'),
    ('danger', 'danger-soft'),
    ('info', 'info-soft'),
    ('code-text', 'code-bg'),
    ('text', 'canvas'),
    ('text', 'surface-subtle'),
)
MINIMUM_CONTRAST = 4.5
RECORDED_MINIMUM_CONTRAST = 4.60


def test_theme_css_palette_pairs_meet_wcag_aa(tmp_path):
    rules = _rules(_theme_css(tmp_path))
    profiles = [(theme, _declarations(_theme_rule(rules, theme))) for theme in EXPLICIT_THEMES]
    profiles.append(('auto (light)', _declarations(_theme_rule(rules, 'auto'))))
    profiles.append(('auto (dark)', _auto_dark_declarations(rules)))

    lowest = None
    for label, declarations in profiles:
        for foreground, background in CONTRAST_PAIRS:
            ratio = _contrast(declarations['--lf-' + foreground],
                              declarations['--lf-' + background])
            if lowest is None or ratio < lowest[0]:
                lowest = (ratio, label, foreground, background)
            assert ratio >= MINIMUM_CONTRAST, \
                '{} {}/{} is {:.2f}:1'.format(label, foreground, background, ratio)

    assert lowest is not None
    assert lowest[0] >= MINIMUM_CONTRAST, \
        'lowest contrast is {:.2f}:1 at {} {}/{}'.format(*lowest)
    # Record the measured minimum in the assertion so a later palette edit that
    # regresses it is caught even though it may still clear 4.5:1.
    assert round(lowest[0], 2) >= RECORDED_MINIMUM_CONTRAST, \
        'minimum contrast regressed: {:.2f}:1 at {} {}/{}'.format(*lowest)


def test_catalog_css_masthead_uses_theme_tokens(tmp_path):
    client = app_for(tmp_path / 'db.sqlite').test_client()
    css = client.get('/static/catalog.css').data.decode('utf-8')
    assert 'prefers-color-scheme' not in css, \
        'an explicit light theme must not be repainted by a system dark query'
    masthead = css[css.index('.masthead {'):css.index('.masthead::after')]
    for token in ('--lf-hero-start', '--lf-hero-end', '--lf-hero-text'):
        assert 'var({}'.format(token) in masthead, token
