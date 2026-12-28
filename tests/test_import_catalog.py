import sqlite3
import pytest
from server import database, register, import_database


def test_import_preserves_document_ids_assets_and_thread_relationships(tmp_path):
    source = tmp_path / 'guide.md'; source.write_text('# Guide\n\nA comment.')
    old = tmp_path / 'old.db'; new = tmp_path / 'new.db'
    item = register(old, str(source))
    with database(old) as db:
        cursor = db.execute('insert into comments(document_id,parent_id,author,text,anchor,source_hash,created_at) values(?,?,?,?,?,?,?)',
                            (item['id'], None, 'Alice', 'root', None, 'hash', 'now'))
        db.execute('insert into comments(document_id,parent_id,author,text,anchor,source_hash,created_at) values(?,?,?,?,?,?,?)',
                   (item['id'], cursor.lastrowid, 'Bob', 'reply', None, 'hash', 'now'))
    report = import_database(new, old)
    assert report['documents_added'] == 1 and report['comments_added'] == 2
    with database(new) as db:
        assert db.execute('select id from documents').fetchone()['id'] == item['id']
        rows = db.execute('select * from comments order by id').fetchall()
        assert rows[1]['parent_id'] == rows[0]['id']
    assert import_database(new, old)['comments_added'] == 0


def test_import_refuses_conflicting_document_identity(tmp_path):
    source = tmp_path / 'guide.md'; source.write_text('Guide')
    old = tmp_path / 'old.db'; new = tmp_path / 'new.db'
    register(old, str(source)); register(new, str(source))
    with pytest.raises(ValueError, match='identity'):
        import_database(new, old)
