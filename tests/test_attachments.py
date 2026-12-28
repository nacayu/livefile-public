import base64
import io

from test_delivery import app_for, publish

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAusB9Wl2nXQAAAAASUVORK5CYII="
)


def test_comment_image_attachment_roundtrip(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc\n\nbody', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    client = app_for(db).test_client()
    origin = {'Origin': 'http://localhost'}

    uploaded = client.post(
        f'/api/comments/{item["id"]}/attachments',
        data={'file': (io.BytesIO(PNG), 'pixel.png')},
        content_type='multipart/form-data',
        headers=origin,
    )
    assert uploaded.status_code == 201, uploaded.data
    attachment = uploaded.json
    assert attachment['mime'] == 'image/png'
    assert attachment['size'] == len(PNG)

    created = client.post(
        f'/api/comments/{item["id"]}',
        json={'author': 'a', 'text': '', 'attachment_ids': [attachment['id']]},
        headers=origin,
    )
    assert created.status_code == 201, created.data

    comments = client.get(f'/api/comments/{item["id"]}').json['comments']
    assert len(comments) == 1
    assert comments[0]['text'] == ''
    assert comments[0]['attachments'][0]['id'] == attachment['id']

    image = client.get(attachment['url'])
    assert image.status_code == 200
    assert image.data == PNG
    assert image.mimetype == 'image/png'

    deleted = client.delete(
        f'/api/comments/{item["id"]}/{created.json["id"]}',
        headers=origin,
    )
    assert deleted.status_code == 200
    assert client.get(attachment['url']).status_code == 404


def test_attachment_rejects_non_image(tmp_path):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    client = app_for(db).test_client()
    response = client.post(
        f'/api/comments/{item["id"]}/attachments',
        data={'file': (io.BytesIO(b'not an image'), 'note.txt')},
        content_type='multipart/form-data',
        headers={'Origin': 'http://localhost'},
    )
    assert response.status_code == 415


def test_attachment_total_quota_is_enforced(tmp_path, monkeypatch):
    source = tmp_path / 'doc.md'
    source.write_text('# Doc', encoding='utf-8')
    db = tmp_path / 'db.sqlite'
    item = publish(db, source)
    client = app_for(db).test_client()
    origin = {'Origin': 'http://localhost'}
    monkeypatch.setenv('LIVEFILE_ATTACHMENT_TOTAL_LIMIT', str(len(PNG)))

    first = client.post(
        f'/api/comments/{item["id"]}/attachments',
        data={'file': (io.BytesIO(PNG), 'one.png')},
        content_type='multipart/form-data',
        headers=origin,
    )
    assert first.status_code == 201, first.data

    second = client.post(
        f'/api/comments/{item["id"]}/attachments',
        data={'file': (io.BytesIO(PNG), 'two.png')},
        content_type='multipart/form-data',
        headers=origin,
    )
    assert second.status_code == 413, second.data
