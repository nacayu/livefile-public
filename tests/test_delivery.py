import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

SERVICE = Path(__file__).resolve().parents[1] / 'server.py'


def publish(db, file):
    cmd = [sys.executable, str(SERVICE), '--db', str(db), 'publish', str(file), '--host', '127.0.0.1', '--port', '5114']
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_registration_is_stable_and_same_filename_is_disambiguated(tmp_path):
    one = tmp_path / 'one' / '中文 #?%.bin'
    two = tmp_path / 'two' / one.name
    one.parent.mkdir()
    two.parent.mkdir()
    one.write_bytes(b'one\x00')
    two.write_bytes(b'two\xff')
    alias = tmp_path / 'alias.bin'
    alias.symlink_to(one)
    db = tmp_path / 'state' / 'registry.sqlite3'
    first = publish(db, one)
    again = publish(db, alias)
    second = publish(db, two)
    assert first['id'] == again['id']
    assert first['raw_url'] == again['raw_url']
    assert first['id'] != second['id']
    assert urlsplit(first['raw_url']).path.endswith('/%E4%B8%AD%E6%96%87%20%23%3F%25.bin')
    client = app_for(db).test_client()
    assert client.get(urlsplit(first['raw_url']).path).data == b'one\x00'
    assert client.get(urlsplit(second['raw_url']).path).data == b'two\xff'


def app_for(db):
    sys.path.insert(0, str(SERVICE.parent))
    import server
    assert hasattr(server, 'create_app'), 'HTTP delivery is not implemented'
    return server.create_app(db, {'localhost'})


def test_only_registered_binary_is_served_with_unchanged_bytes(tmp_path):
    data = tmp_path / 'path' / 'data.bin'
    data.parent.mkdir()
    data.write_bytes(b'\x00binary\xff')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, data)
    client = app_for(db).test_client()
    response = client.get(urlsplit(item['raw_url']).path)
    assert response.status_code == 200
    assert response.data == b'\x00binary\xff'
    assert client.get('/not-registered/data.bin').status_code == 404
    assert client.get('/').status_code == 200
    assert client.get(urlsplit(item['raw_url']).path, headers={'Host': 'evil.test'}).status_code == 400
    data.unlink()
    other = tmp_path / 'private.bin'
    other.write_bytes(b'SECRET')
    data.symlink_to(other)
    response = client.get(urlsplit(item['raw_url']).path)
    assert response.status_code == 404
    assert b'SECRET' not in response.data


def test_html_sandbox_and_resource_allowlist(tmp_path):
    folder = tmp_path / 'docs'
    folder.mkdir()
    (folder / 'pic.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
    (folder / 'private.txt').write_text('SECRET')
    (folder / 'nested.css').write_text('body { background-image: url(pic.svg) }')
    doc = folder / 'doc.html'
    doc.write_text('<html><head><link rel="stylesheet" href="nested.css"></head><body><h1>Hello</h1><img src="pic.svg"><script>alert(1)</script></body></html>')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    raw = client.get(urlsplit(item['raw_url']).path)
    assert 'attachment' in raw.headers['Content-Disposition']
    render = client.get('/render/{}/doc.html'.format(item['id']))
    assert render.status_code == 200
    assert 'sandbox' in render.headers['Content-Security-Policy']
    assert 'allow-scripts' not in render.headers['Content-Security-Policy']
    assert render.headers['Referrer-Policy'] == 'no-referrer'
    assert b'Hello' in render.data
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(render.data, 'html.parser')
    image_url = soup.find('img')['src']
    image = client.get(image_url)
    assert image.status_code == 200
    assert 'sandbox' in image.headers['Content-Security-Policy']
    assert client.get('/asset/{}/private.txt'.format(item['id'])).status_code == 404
    assert client.get('/asset/{}/../private.txt'.format(item['id'])).status_code == 404
    style = client.get(soup.find('link')['href'])
    assert style.status_code == 200
    assert image_url.encode() in style.data
    (folder / 'pic.svg').unlink()
    (folder / 'pic.svg').symlink_to(folder / 'private.txt')
    assert client.get(image_url).status_code == 404


def test_markdown_renders_tables_code_and_registered_local_images(tmp_path):
    from bs4 import BeautifulSoup
    doc = tmp_path / 'readme.md'
    (tmp_path / 'photo.png').write_bytes(b'PNGDATA')
    doc.write_text('# Heading\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n```python\nprint(42)\n```\n\n![alt](photo.png)')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    render = client.get('/render/{}/readme.md'.format(item['id']))
    assert render.status_code == 200
    assert b'<h1>Heading</h1>' in render.data
    assert b'<table>' in render.data
    code = BeautifulSoup(render.data, 'html.parser').find('code')
    assert code and 'print(42)' in code.get_text()
    image_url = BeautifulSoup(render.data, 'html.parser').find('img')['src']
    assert client.get(image_url).data == b'PNGDATA'


def test_comments_and_replies_are_persistent_scoped_and_detect_changes(tmp_path):
    doc = tmp_path / 'doc.md'
    doc.write_text('# Heading\nParagraph to annotate.')
    other = tmp_path / 'other.md'
    other.write_text('Another document')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    item2 = publish(db, other)
    app = app_for(db)
    client = app.test_client()
    api = '/api/comments/{}'.format(item['id'])
    origin = {'Origin': 'http://localhost'}
    assert client.post(api, json={'author': 'a', 'text': 'body'}).status_code == 403
    assert client.post(api, json={'author': 'a', 'text': 'body'}, headers={'Origin': 'http://evil.test'}).status_code == 403
    whole = client.post(api, json={'author': '甲', 'text': '全文评论'}, headers=origin)
    assert whole.status_code == 201
    selected = client.post(api, json={'author': '乙', 'text': '<script>hi</script>', 'anchor': {'exact': 'Paragraph', 'prefix': 'Heading', 'suffix': ' to'}}, headers=origin)
    assert selected.status_code == 201
    comment_id = selected.get_json()['id']
    reply = client.post(api, json={'author': '丙', 'text': '回复', 'parent_id': comment_id}, headers=origin)
    assert reply.status_code == 201
    assert client.post('/api/comments/{}'.format(item2['id']), json={'author':'x','text':'x','parent_id':comment_id}, headers=origin).status_code == 400
    assert client.post(api, json={'author':'x','text':'  '}, headers=origin).status_code == 400
    assert client.post(api, json={'author':'x','text':'x','anchor':{'exact':''}}, headers=origin).status_code == 400
    restarted = app_for(db).test_client()
    comments = restarted.get(api).get_json()['comments']
    assert len(comments) == 3
    assert comments[1]['anchor']['exact'] == 'Paragraph'
    assert comments[2]['parent_id'] == comment_id
    assert not comments[1]['stale']
    doc.write_text('# Heading\nText changed.')
    comments_after = restarted.get(api).get_json()['comments']
    assert comments_after[1]['stale']
    assert restarted.get(api, headers={'Host':'evil.test'}).status_code == 400


def test_reader_page_exists_for_markdown_and_other_types(tmp_path):
    doc = tmp_path / '中文 #?.md'
    doc.write_text('# Hello')
    binary = tmp_path / 'binary.dat'
    binary.write_bytes(b'\x00\x01')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    other = publish(db, binary)
    client = app_for(db).test_client()
    view = client.get(urlsplit(item['view_url']).path)
    assert view.status_code == 200
    assert b'<iframe' in view.data
    assert b'allow-scripts' not in view.data
    assert item['id'].encode() in view.data
    assert "default-src 'none'" in view.headers['Content-Security-Policy']
    assert client.get(urlsplit(other['view_url']).path).status_code == 200


def test_outside_assets_require_explicit_local_authorization(tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    image = tmp_path / 'outer.png'
    image.write_bytes(b'IMAGE')
    doc = docs / 'document.md'
    doc.write_text('![image](../outer.png)')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    from bs4 import BeautifulSoup
    render_url = '/render/{}/document.md'.format(item['id'])
    initial = BeautifulSoup(client.get(render_url).data, 'html.parser')
    assert initial.find('img')['src'] == 'about:blank'
    cmd = [sys.executable, str(SERVICE), '--db', str(db), 'publish', str(doc), '--host', '127.0.0.1', '--port', '5114', '--asset', str(image)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['id'] == item['id']
    updated = BeautifulSoup(client.get(render_url).data, 'html.parser')
    assert client.get(updated.find('img')['src']).data == b'IMAGE'
    assert publish(db, doc)['id'] == item['id']
    republished = BeautifulSoup(client.get(render_url).data, 'html.parser')
    assert client.get(republished.find('img')['src']).data == b'IMAGE'


def test_large_html_still_has_a_raw_download(tmp_path):
    doc = tmp_path / 'large.html'
    data = b'A' * (10 * 1024 * 1024 + 1)
    doc.write_bytes(data)
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    assert client.get(urlsplit(item['raw_url']).path).data == data
    assert client.get('/render/{}/large.html'.format(item['id'])).status_code == 413


def test_post_rejects_outdated_render_hash(tmp_path):
    doc = tmp_path / 'changed.md'
    doc.write_text('Before')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    api = '/api/comments/{}'.format(item['id'])
    digest = client.get(api).get_json()['source_hash']
    doc.write_text('After')
    response = client.post(api, json={'author':'a', 'text':'x', 'source_hash':digest}, headers={'Origin':'http://localhost'})
    assert response.status_code == 409
    assert client.get(api).get_json()['comments'] == []


def test_http_server_keeps_comments_after_process_restart(tmp_path):
    import socket
    import time
    from urllib.request import Request, urlopen
    doc = tmp_path / 'served.md'
    doc.write_text('# Served\n\nSelected text')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = 'http://127.0.0.1:{}'.format(port)
    raw = base + urlsplit(item['raw_url']).path
    api = base + '/api/comments/' + item['id']
    # Public edition: the subprocess must use the throwaway security file
    # (admin/secret from conftest) and every request carries Basic auth.
    import base64 as _b64
    import os as _os
    import server as _server
    _auth = {'Authorization': 'Basic ' + _b64.b64encode(b'admin:secret').decode()}
    _env = dict(_os.environ, LIVEFILE_SECURITY_FILE=str(_server.SECURITY_FILE))
    args = ['python3.10', str(SERVICE), '--db', str(db), 'serve', '--host', '127.0.0.1', '--port', str(port), '--threads', '1']

    def start():
        process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env)
        for _ in range(50):
            if process.poll() is not None:
                raise AssertionError('HTTP server exited early')
            try:
                with urlopen(Request(raw, headers=_auth), timeout=1) as response:
                    if response.status == 200:
                        return process
            except OSError:
                time.sleep(.1)
        process.terminate()
        process.wait(timeout=3)
        raise AssertionError('HTTP server did not start')

    def stop(process):
        process.terminate()
        process.wait(timeout=5)

    server = start()
    try:
        with urlopen(Request(raw, headers=_auth), timeout=3) as response:
            assert response.read() == b'# Served\n\nSelected text'
        body = json.dumps({'author':'A', 'text':'Selected comment', 'anchor':{'exact':'Selected text','prefix':'', 'suffix':''}}).encode()
        req = Request(api, data=body, headers={'Content-Type':'application/json', 'Origin':base, **_auth}, method='POST')
        with urlopen(req, timeout=3) as response:
            assert response.status == 201
    finally:
        stop(server)
    server = start()
    try:
        with urlopen(Request(api, headers=_auth), timeout=3) as response:
            comments = json.loads(response.read())['comments']
        assert len(comments) == 1
        assert comments[0]['anchor']['exact'] == 'Selected text'
    finally:
        stop(server)


def test_many_requests_do_not_leave_sqlite_handles_open(tmp_path):
    import os
    doc = tmp_path / 'doc.md'
    doc.write_text('# text')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    count_before = len(os.listdir('/proc/self/fd'))
    for _ in range(120):
        assert client.get('/api/comments/' + item['id']).status_code == 200
    count_after = len(os.listdir('/proc/self/fd'))
    assert count_after <= count_before + 5


def test_filename_with_newline_is_served_without_invalid_headers(tmp_path):
    path = tmp_path / 'line\nbreak.txt'
    path.write_text('contents')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, path)
    client = app_for(db).test_client()
    response = client.get(urlsplit(item['raw_url']).path)
    assert response.status_code == 200
    assert response.data == b'contents'


def test_html_without_head_preserves_doctype_and_has_metadata_in_head(tmp_path):
    from bs4 import BeautifulSoup
    for name, contents in [('page.html', '<!doctype html><html><body><h1>页面</h1></body></html>'),
                           ('fragment.html', '<!doctype html><h1>页面</h1>')]:
        doc = tmp_path / name
        doc.write_text(contents)
        db = tmp_path / 'state' / 'db.sqlite'
        item = publish(db, doc)
        rendered = app_for(db).test_client().get('/render/{}/{}'.format(item['id'], name))
        assert rendered.status_code == 200
        text = rendered.data.decode()
        assert text.lstrip().lower().startswith('<!doctype html>')
        soup = BeautifulSoup(text, 'html.parser')
        assert soup.html.head.find('meta', attrs={'name': 'document-source-sha256'})
        assert soup.html.body.find('h1').get_text() == '页面'


def test_inline_raster_images_are_preserved_but_svg_data_is_blocked(tmp_path):
    from bs4 import BeautifulSoup
    png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aVjQAAAAASUVORK5CYII='
    svg = 'data:image/svg+xml;base64,PHN2Zz48c2NyaXB0PmFsZXJ0KDEpPC9zY3JpcHQ+PC9zdmc+'
    invalid = 'data:image/png;base64,PHN2Zz4='
    (tmp_path / 'theme.css').write_text('body { background-image: url("' + png + '") }')
    doc = tmp_path / 'inline.html'
    doc.write_text('<html><head><link rel="stylesheet" href="theme.css"></head><body><img src="' + png + '"><img src="' + svg + '"><img src="' + invalid + '"><div style="background-image: url(&quot;' + png + '&quot;)">x</div></body></html>')
    db = tmp_path / 'state' / 'db.sqlite'
    item = publish(db, doc)
    client = app_for(db).test_client()
    soup = BeautifulSoup(client.get('/render/{}/inline.html'.format(item['id'])).data, 'html.parser')
    imgs = soup.find_all('img')
    assert imgs[0]['src'] == png
    assert imgs[1]['src'] == 'about:blank'
    assert imgs[2]['src'] == 'about:blank'
    assert png in soup.find('div')['style']
    css = client.get(soup.find('link')['href']).data.decode()
    assert png in css


def test_security_headers_are_set_on_html_and_render(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    client = app_for(db).test_client()
    page = client.get('/')
    assert page.headers['X-Content-Type-Options'] == 'nosniff'
    assert page.headers['Referrer-Policy'] == 'no-referrer'
    assert page.headers['X-Frame-Options'] == 'SAMEORIGIN'
    assert 'camera=()' in page.headers['Permissions-Policy']
    assert page.headers['Cross-Origin-Opener-Policy'] == 'same-origin'
    assert page.headers['Cross-Origin-Resource-Policy'] == 'same-origin'
    rendered = client.get(urlsplit(item['view_url']).path.replace('/view/', '/render/', 1))
    assert rendered.status_code == 200
    assert 'sandbox' in rendered.headers['Content-Security-Policy']
