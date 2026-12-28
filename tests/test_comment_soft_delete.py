"""Soft delete for comments: same-origin DELETE, cascade to replies, hidden from GET,
no replies to deleted parents. Uses a throwaway database and document."""
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

ORIGIN = 'http://localhost'


def make_doc(tmp_path):
    doc = tmp_path / 'doc' / 'guide.html'
    doc.parent.mkdir()
    doc.write_text('<html><body><p>hello</p></body></html>', encoding='utf-8')
    db = tmp_path / 'state' / 'db.sqlite3'
    item = server.register(db, doc)
    client = server.create_app(db, {'localhost'}).test_client()
    return client, item['id']


def post(client, doc_id, body):
    return client.post(f'/api/comments/{doc_id}', json=body, headers={'Origin': ORIGIN, 'Host': 'localhost'})


def delete(client, doc_id, cid, origin=ORIGIN):
    return client.delete(f'/api/comments/{doc_id}/{cid}', headers={'Origin': origin, 'Host': 'localhost'})


def listed(client, doc_id):
    return client.get(f'/api/comments/{doc_id}').get_json()


def test_soft_delete_hides_comment_and_keeps_row(tmp_path):
    client, doc = make_doc(tmp_path)
    cid = post(client, doc, {'author': 'a', 'text': 'x'}).get_json()['id']
    assert delete(client, doc, cid).status_code == 200
    data = listed(client, doc)
    assert cid not in [c['id'] for c in data['comments']]
    assert data['deleted_count'] == 1


def test_cross_origin_delete_rejected(tmp_path):
    client, doc = make_doc(tmp_path)
    cid = post(client, doc, {'author': 'a', 'text': 'x'}).get_json()['id']
    assert delete(client, doc, cid, origin='http://evil.example').status_code == 403
    assert cid in [c['id'] for c in listed(client, doc)['comments']]


def test_delete_cascades_to_replies(tmp_path):
    client, doc = make_doc(tmp_path)
    parent = post(client, doc, {'author': 'a', 'text': 'p'}).get_json()['id']
    reply = post(client, doc, {'author': 'b', 'text': 'r', 'parent_id': parent}).get_json()['id']
    assert delete(client, doc, parent).get_json() == {'deleted': 2}
    ids = [c['id'] for c in listed(client, doc)['comments']]
    assert parent not in ids and reply not in ids


def test_no_reply_to_deleted_parent(tmp_path):
    client, doc = make_doc(tmp_path)
    parent = post(client, doc, {'author': 'a', 'text': 'p'}).get_json()['id']
    delete(client, doc, parent)
    assert post(client, doc, {'author': 'b', 'text': 'r', 'parent_id': parent}).status_code == 400


def test_second_delete_is_404(tmp_path):
    client, doc = make_doc(tmp_path)
    cid = post(client, doc, {'author': 'a', 'text': 'x'}).get_json()['id']
    assert delete(client, doc, cid).status_code == 200
    assert delete(client, doc, cid).status_code == 404
