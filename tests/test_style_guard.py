"""A document may style its own components, but never the reading layout.

These tests pin the root cause of the unreadable/oversized guides: a document's
own global rules used to beat reader.css because the document stylesheet came
first and its selectors had equal specificity. The server now rewrites global
selectors through :where() so reader.css always wins, while component classes
(".hero", ".part-title") keep working.
"""
from bs4 import BeautifulSoup
from urllib.parse import urlsplit

from test_delivery import app_for, publish


def render(tmp_path, html):
    source = tmp_path / 'guide.html'
    source.write_text(html, encoding='utf-8')
    item = publish(tmp_path / 'db.sqlite', source)
    client = app_for(tmp_path / 'db.sqlite').test_client()
    response = client.get('/render/{}/guide.html'.format(item['id']))
    assert response.status_code == 200
    return response.data.decode('utf-8')


def test_document_global_selectors_are_guarded(tmp_path):
    page = render(tmp_path, '<!doctype html><html><head><style>'
                           'body { margin: 0; font-size: 10pt }'
                           'h1, h2 { font-size: 90px }'
                           '.hero { color: red }'
                           '@media print { p { margin: 0 } }'
                           '</style></head><body><h1 class="hero">t</h1></body></html>')
    css = '\n'.join(style.get_text() for style in BeautifulSoup(page, 'html.parser').find_all('style'))
    assert ':where(body):not(' in css
    assert ':where(h1):not(' in css and ':where(h2):not(' in css
    assert ':where(p):not(' in css, 'rules inside @media must be guarded too'
    assert '.hero { color: red }' in css, 'component classes must stay untouched'


def test_reader_stylesheet_is_served_last(tmp_path):
    page = render(tmp_path, '<!doctype html><html><head><style>body{margin:0}</style></head>'
                            '<body><p>x</p></body></html>')
    soup = BeautifulSoup(page, 'html.parser')
    styles = soup.find_all(['style', 'link'])
    readers = [tag for tag in styles if tag.name == 'link' and tag.get('data-reader-style')]
    assert readers, 'reader.css link missing'
    assert styles[-1] is readers[0], 'reader.css must be the last stylesheet'


def test_page_banner_does_not_paint_section_headers(tmp_path):
    page = render(tmp_path, '<!doctype html><html><body>'
                            '<header><h1>title</h1></header>'
                            '<section><header class="part-header"><h2>x</h2></header></section>'
                            '</body></html>')
    css = urlsplit('/static/reader.css').path
    client = app_for(tmp_path / 'db.sqlite').test_client()
    reader = client.get(css).data.decode('utf-8')
    assert 'body > header' in reader
    assert 'section > header' in reader and 'main > header' in reader, \
        'a <header> nested in a section must not inherit the page-banner background'


def test_non_image_data_uri_is_dropped_instead_of_left_broken(tmp_path):
    page = render(tmp_path, '<!doctype html><html><head><style>'
                            '@font-face{font-family:X;src:url(data:font/woff2;base64,AAAA)}'
                            '</style></head><body><p>x</p></body></html>')
    css = '\n'.join(style.get_text() for style in BeautifulSoup(page, 'html.parser').find_all('style'))
    assert 'about:blank' not in css, 'a data: font must not silently become about:blank'
