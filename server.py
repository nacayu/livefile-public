#!/usr/bin/env python3
"""Explicit local registration and a restricted LAN document reader."""
import argparse
import base64
import binascii
import codecs
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import mimetypes
import os
import posixpath
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import wraps
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup, Doctype
from flask import (Flask, abort, current_app, g, has_request_context, jsonify, make_response, redirect,
                   render_template, request, send_file, session, url_for)
from flask.sessions import SecureCookieSessionInterface
import markdown

try:
    import rich_markdown
except ImportError:  # pragma: no cover - legacy installs keep the old renderer
    rich_markdown = None

try:
    import mermaid_diagrams
except ImportError:  # pragma: no cover - diagrams fall back to source
    mermaid_diagrams = None

import mermaid_check
import lifecycle
import issue
import document_types
import extensions
import previews
import ranking
import tags as tagging
try:
    import tinycss2
except ImportError:  # pragma: no cover - production installs requirements.txt
    tinycss2 = None

DEFAULT_DB = Path.home() / '.local' / 'state' / 'lan-document-delivery' / 'state.sqlite3'

# --- mount prefix --------------------------------------------------------
# The app may be served under a path prefix (`http://host/livefile/`).  The
# reverse proxy strips the prefix before forwarding and sends
# `X-Forwarded-Prefix`; `LIVEFILE_BASE_PATH` is the configured default.
# `LIVEFILE_BASE_PATH` unset or empty means "no prefix", i.e. today's behaviour.
def normalize_base_path(value):
    """Normalise a prefix to '' (no prefix) or '/segment[/segment...]'."""
    text = str(value or '').strip()
    if ',' in text:  # a proxy chain may append several values
        text = text.split(',')[0].strip()
    if not text or text == '/':
        return ''
    if not text.startswith('/'):
        text = '/' + text
    return text.rstrip('/')


def configured_base_path():
    """The single source of truth for the prefix: the LIVEFILE_BASE_PATH env var."""
    return normalize_base_path(os.environ.get('LIVEFILE_BASE_PATH', ''))


def base_path():
    """Prefix of the current request (SCRIPT_NAME, set by the middleware).

    Falls back to the configured value outside a request, so module-level
    helpers and the CLI stay consistent.
    """
    if has_request_context():
        return request.script_root or ''
    return configured_base_path()


def prefixed(path):
    """Prefix a root-absolute path; anything else is returned unchanged."""
    if not path.startswith('/'):
        return path
    return base_path() + path


class PrefixMiddleware:
    """Move the mount prefix into SCRIPT_NAME so `url_for` and routing agree."""

    def __init__(self, app, base_path=None):
        self.app = app
        self.base_path = configured_base_path() if base_path is None else normalize_base_path(base_path)

    def __call__(self, environ, start_response):
        # The configured prefix is the only source of truth. A client-supplied
        # X-Forwarded-Prefix is ignored: the app is reachable on loopback, and a
        # forged header would rewrite every generated link.
        prefix = self.base_path
        if prefix:
            environ['SCRIPT_NAME'] = (environ.get('SCRIPT_NAME') or '') + prefix
            path = environ.get('PATH_INFO') or ''
            if path == prefix:
                environ['PATH_INFO'] = '/'
            elif path.startswith(prefix + '/'):
                environ['PATH_INFO'] = path[len(prefix):]
        return self.app(environ, start_response)


class PrefixSessionInterface(SecureCookieSessionInterface):
    """Flask does not follow SCRIPT_NAME for the cookie path; pin it to the prefix."""

    def get_cookie_path(self, app):
        if has_request_context():
            return request.script_root or '/'
        return super().get_cookie_path(app)


# --- access control -------------------------------------------------------
# Everything lives in one file created by `lf init`:
#   admin digest, trusted networks, session lifetime, proxy handling and the
#   list of aliases that are readable without logging in.
# The code has no built-in IP allowlist and no default account; a missing file
# means "nothing trusted, no admin", i.e. fail closed.
SECURITY_FILE = Path(
    os.environ.get('LIVEFILE_SECURITY_FILE', str(Path.home() / '.config' / 'livefile' / 'security.json'))
).expanduser()
ADMIN_PBKDF2_ROUNDS = 200_000
LOGIN_MAX_FAILURES = int(os.environ.get('LIVEFILE_LOGIN_MAX_FAILURES', '5'))
LOGIN_WINDOW_SECONDS = int(os.environ.get('LIVEFILE_LOGIN_WINDOW_SECONDS', '600'))

DEFAULT_SECURITY = {
    'admin': None,
    'trusted_networks': [],
    'trust_proxy': False,
    'session_days': 30,
    'session_secret': '',
    'public_aliases': [],
    'users': {},
}


def load_security():
    data = dict(DEFAULT_SECURITY)
    try:
        raw = json.loads(SECURITY_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raw = {}
    if isinstance(raw, dict):
        data.update({key: raw[key] for key in DEFAULT_SECURITY if key in raw})
    if not data.get('session_secret'):
        data['session_secret'] = secrets.token_hex(32)
    return data


def save_security(data):
    SECURITY_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = SECURITY_FILE.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    try:
        temp.chmod(0o600)
    except OSError:
        pass
    temp.replace(SECURITY_FILE)


def _hash_password(password, salt=None, rounds=ADMIN_PBKDF2_ROUNDS):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, rounds)
    return salt, digest, rounds


def verify_admin(data, username, password):
    admin = (data or {}).get('admin') or {}
    try:
        user = str(admin['user'])
        salt = base64.b64decode(admin['salt'])
        digest = base64.b64decode(admin['digest'])
        rounds = int(admin.get('rounds') or ADMIN_PBKDF2_ROUNDS)
    except (KeyError, ValueError):
        return False
    if not secrets.compare_digest(username, user):
        return False
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, rounds)
    return secrets.compare_digest(candidate, digest)


def set_admin_password(data, user, password):
    salt, digest, rounds = _hash_password(password)
    data['admin'] = {
        'user': user,
        'salt': base64.b64encode(salt).decode('ascii'),
        'digest': base64.b64encode(digest).decode('ascii'),
        'rounds': rounds,
    }
    return data



def _password_record(password):
    salt, digest, rounds = _hash_password(password)
    return {
        'salt': base64.b64encode(salt).decode('ascii'),
        'digest': base64.b64encode(digest).decode('ascii'),
        'rounds': rounds,
    }


def _verify_record(record, password):
    try:
        salt = base64.b64decode(record['salt'])
        digest = base64.b64decode(record['digest'])
        rounds = int(record.get('rounds') or ADMIN_PBKDF2_ROUNDS)
    except (KeyError, ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, rounds)
    return secrets.compare_digest(candidate, digest)


def verify_account(data, username, password):
    """Return the account role ('admin'/'user') or None.

    Two stores share one file: the single administrator created by
    `livefile init` / `livefile admin set-password`, and the `users` map
    created by self-registration or `livefile user add`.
    """
    if not username or not password:
        return None
    data = data or {}
    admin = data.get('admin') or {}
    if username == admin.get('user') and _verify_record(admin, password):
        return 'admin'
    record = (data.get('users') or {}).get(username)
    if record and _verify_record(record, password):
        return record.get('role') or 'user'
    return None


def set_user_password(data, username, password, role='user'):
    record = _password_record(password)
    record['role'] = 'admin' if role == 'admin' else 'user'
    record['created_at'] = lifecycle.now_iso()
    data.setdefault('users', {})[username] = record
    return data


def registration_enabled():
    """Self-registration is on unless LIVEFILE_ALLOW_REGISTRATION=off, in
    which case an administrator creates accounts with `livefile user add`."""
    return (os.environ.get('LIVEFILE_ALLOW_REGISTRATION') or 'on').strip().lower() not in (
        'off', '0', 'false', 'no')


def ip_is_trusted(ip, networks):
    """`networks` is a user-configured list of IPs or CIDRs."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entry in networks or []:
        try:
            if address in ipaddress.ip_network(str(entry), strict=False):
                return True
        except ValueError:
            continue
    return False


def request_ip(request, trust_proxy):
    if trust_proxy:
        forwarded = request.headers.get('X-Real-IP') or ''
        if not forwarded:
            chain = request.headers.get('X-Forwarded-For') or ''
            forwarded = chain.split(',')[0].strip()
        if forwarded:
            return forwarded
    return request.remote_addr or ''


def load_public_aliases():
    return set(load_security().get('public_aliases') or [])


def save_public_aliases(aliases):
    data = load_security()
    data['public_aliases'] = sorted({str(item).strip() for item in aliases if str(item).strip()})
    save_security(data)


def prune_public_aliases(db, dry_run=False):
    """Stop sharing aliases whose document is staged and whose source is gone.

    Entries that no longer resolve to an alias row are left alone: they may be
    deliberate subtree prefixes.  Entries for staged documents whose source is
    still readable stay shared even though anonymous readers get a login
    prompt; removing them would silently change a sharing decision.
    """
    current = load_public_aliases()
    rows = {
        row['alias']: row
        for row in db.execute(
            'SELECT a.alias, d.path, d.lifecycle_state FROM aliases a '
            'JOIN documents d ON d.id = a.document_id'
        )
    }
    removed, awaiting_grace, login_only, unresolved = [], [], [], []
    for alias in sorted(current):
        row = rows.get(alias)
        if row is None:
            unresolved.append(alias)
            continue
        staged = (row['lifecycle_state'] or 'active') != 'active'
        if lifecycle.source_status(row['path']) != 'ok':
            (removed if staged else awaiting_grace).append(alias)
        elif staged:
            login_only.append(alias)
    if removed and not dry_run:
        save_public_aliases(current - set(removed))
    return {
        'removed': removed, 'awaiting_grace': awaiting_grace,
        'login_only': login_only, 'unresolved': unresolved,
    }


RESOURCE_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.avif', '.ico', '.css', '.woff', '.woff2', '.ttf', '.otf', '.md'}
CSS_RE = re.compile(r'''url\(\s*["']?([^"')]+)["']?\s*\)|@import\s+["']([^"']+)["']''', re.I)
TEXT_LIMIT = 10 * 1024 * 1024
TEXT_EXTS = {'.txt', '.log', '.json', '.jsonl', '.csv', '.tsv', '.py', '.yaml', '.yml', '.toml', '.ini', '.xml', '.sh'}
HTML_EXTS = {'.html', '.htm', '.md', '.markdown'}
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.avif', '.ico'}
# Relative links a published document may open online as unlisted nested
# sub-documents. The linked files never enter `documents`, so the catalog,
# search and type counts stay untouched.
NESTED_DOC_EXTS = HTML_EXTS | TEXT_EXTS | IMAGE_EXTS | {'.pdf'}
VIDEO_EXTS = {'.mp4', '.webm'}
VIDEO_MIME = {'.mp4': 'video/mp4', '.webm': 'video/webm'}
ARCHIVE_EXTS = {'.zip'}
PPT_EXTS = {'.pptx', '.ppt'}
ISSUE_SECTIONS = {'goal', 'requirements', 'scope', 'caveats', 'acceptance', 'test_results', 'activity', 'review'}
# Text-like sources above this size are offered as a download instead of being
# expanded into one DOM node per line (which can freeze the reader).
CODE_PREVIEW_LIMIT = 2 * 1024 * 1024
ARCHIVE_MAX_ENTRIES = 500
ARCHIVE_TOTAL_LIMIT = 4 * 1024 ** 3
ARCHIVE_SOURCE_LIMIT = 512 * 1024 ** 2
# Global element selectors a document may only style through :where(), so that
# reader.css keeps owning the reading layout. Component classes are untouched.
GUARDED_SELECTORS = {'html', 'body', 'main', 'header', 'footer', 'nav', 'section', 'article',
                     'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'ul', 'ol', 'li', 'pre', 'table'}
# Never matches an element, so ":not(<sentinel>)" keeps the document's own styles.
GUARD_SENTINEL = '(:where(#document-body:not(#document-body)))'


ATTACHMENT_LIMIT = 10 * 1024 * 1024

# Directory uploads (web UI). Per-file and per-request cap; override with
# LIVEFILE_UPLOAD_LIMIT when a bundle legitimately contains larger files.
try:
    DIRECTORY_UPLOAD_LIMIT = int(os.environ.get('LIVEFILE_UPLOAD_LIMIT', str(256 * 1024 * 1024)))
except ValueError:
    DIRECTORY_UPLOAD_LIMIT = 256 * 1024 * 1024
DIRECTORY_UPLOAD_CHUNK = 1024 * 1024

ATTACHMENT_MAX_PER_COMMENT = 5
ATTACHMENT_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
# Uploads are the easiest way to fill the state disk from the network. Keep a
# hard budget for live attachments and leave headroom for SQLite/previews.
ATTACHMENT_TOTAL_LIMIT = 2 * 1024 ** 3
ATTACHMENT_MIN_FREE = 1 * 1024 ** 3
ATTACHMENT_LOCK = threading.Lock()
# BeautifulSoup/tinycss2 and ZIP central-directory scans are CPU/IO heavy.
# Waitress has a small thread pool, so cap concurrent heavy renders.
HEAVY_SLOTS = threading.BoundedSemaphore(int(os.environ.get('LIVEFILE_HEAVY_CONCURRENCY', '4')))
_SCHEMA_READY = set()
_SCHEMA_LOCK = threading.Lock()


@contextmanager
def heavy_request():
    if not HEAVY_SLOTS.acquire(timeout=0.5):
        abort(503, 'server is busy, retry shortly')
    try:
        yield
    finally:
        HEAVY_SLOTS.release()


def heavy_endpoint(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with heavy_request():
            return fn(*args, **kwargs)
    return wrapped


def _image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _attachment_dir(db_path, document_id: str) -> Path:
    root = Path(db_path).expanduser().parent / "attachments" / document_id
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    return root


def _attachment_payload(row) -> dict:
    return {
        "id": row["id"],
        "comment_id": row["comment_id"],
        "filename": row["filename"],
        "mime": row["mime"],
        "size": row["size"],
        "url": url_for('comment_attachment', attachment_id=row["id"]),
        "local_path": row["path"],
    }


def _attachment_total(db_path) -> int:
    with database(db_path) as db:
        row = db.execute(
            "SELECT COALESCE(SUM(size), 0) FROM comment_attachments WHERE deleted_at IS NULL"
        ).fetchone()
    return int(row[0] or 0)


def _prune_orphan_attachments(db_path, older_than_seconds: int = 3600) -> int:
    """Drop uploads that were never attached to a comment and are stale."""
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=older_than_seconds)).isoformat()
    removed = 0
    with database(db_path) as db:
        rows = db.execute(
            "SELECT id, path FROM comment_attachments "
            "WHERE comment_id IS NULL AND deleted_at IS NULL AND created_at < ?",
            (cutoff,),
        ).fetchall()
        now = datetime.now(timezone.utc).isoformat()
        for row in rows:
            try:
                os.unlink(row["path"])
            except OSError:
                pass
            db.execute(
                "UPDATE comment_attachments SET deleted_at=? WHERE id=?",
                (now, row["id"]),
            )
            removed += 1
    return removed


def _ensure_column(connection, table, column, ddl):
    """Add one column to an existing table without touching existing rows."""
    if column not in {row['name'] for row in connection.execute(f'PRAGMA table_info({table})')}:
        connection.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')


def _initialize_schema(connection):
    connection.execute('PRAGMA journal_mode = WAL')
    connection.executescript('''
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, path TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            view_mode TEXT NOT NULL DEFAULT 'native',
            doc_type TEXT NOT NULL DEFAULT 'file',
            type TEXT NOT NULL DEFAULT 'document',
            lifecycle_state TEXT NOT NULL DEFAULT 'active',
            access_mode TEXT NOT NULL DEFAULT 'link'
        );
        CREATE TABLE IF NOT EXISTS assets (
            document_id TEXT NOT NULL REFERENCES documents(id), token TEXT NOT NULL,
            ref_path TEXT NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL,
            PRIMARY KEY (document_id, token), UNIQUE (document_id, ref_path)
        );
        CREATE TABLE IF NOT EXISTS explicit_assets (
            document_id TEXT NOT NULL REFERENCES documents(id), path TEXT NOT NULL,
            PRIMARY KEY (document_id, path)
        );
        CREATE TABLE IF NOT EXISTS nested_roots (
            document_id TEXT NOT NULL REFERENCES documents(id), path TEXT NOT NULL,
            PRIMARY KEY (document_id, path)
        );
        CREATE TABLE IF NOT EXISTS nested_links (
            document_id TEXT NOT NULL REFERENCES documents(id), token TEXT NOT NULL,
            path TEXT NOT NULL, name TEXT NOT NULL,
            PRIMARY KEY (document_id, token)
        );
        CREATE TABLE IF NOT EXISTS aliases (
            alias TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
            title TEXT NOT NULL, project TEXT NOT NULL, category TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sites (
            name TEXT PRIMARY KEY, root TEXT UNIQUE NOT NULL, title TEXT NOT NULL, manifest TEXT, entry TEXT NOT NULL DEFAULT 'index.html'
        );
        CREATE TABLE IF NOT EXISTS imported_comments (
            source TEXT NOT NULL, source_comment_id INTEGER NOT NULL,
            target_comment_id INTEGER NOT NULL,
            PRIMARY KEY(source, source_comment_id)
        );
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id TEXT NOT NULL REFERENCES documents(id),
            parent_id INTEGER REFERENCES comments(id),
            author TEXT NOT NULL, text TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'comment',
            item_id TEXT, section TEXT, status TEXT,
            resolved_at TEXT, resolution_note TEXT,
            anchor TEXT, source_hash TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS comment_attachments (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES documents(id),
            comment_id INTEGER,
            filename TEXT NOT NULL,
            mime TEXT NOT NULL,
            size INTEGER NOT NULL,
            path TEXT NOT NULL,
            created_at TEXT NOT NULL,
            deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS tag_aliases (
            alias_key TEXT NOT NULL, tag_key TEXT NOT NULL,
            name TEXT NOT NULL, kind TEXT NOT NULL,
            PRIMARY KEY (alias_key, tag_key)
        );
        CREATE TABLE IF NOT EXISTS document_tags (
            document_id TEXT NOT NULL REFERENCES documents(id),
            tag_key TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
            source TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (document_id, tag_key)
        );
        CREATE INDEX IF NOT EXISTS document_tags_kind ON document_tags(kind, name);
        CREATE TABLE IF NOT EXISTS type_tags (
            type TEXT NOT NULL, tag_key TEXT NOT NULL, label TEXT NOT NULL,
            aliases TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'discovered', status TEXT NOT NULL DEFAULT 'confirmed',
            sort_order INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (type, tag_key)
        );
        CREATE TABLE IF NOT EXISTS document_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id TEXT NOT NULL REFERENCES documents(id),
            kind TEXT NOT NULL, from_type TEXT, to_type TEXT,
            from_tags TEXT, to_tags TEXT,
            actor TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS previews (
            document_id TEXT PRIMARY KEY REFERENCES documents(id),
            source_mtime_ns INTEGER NOT NULL,
            source_size INTEGER NOT NULL,
            image_path TEXT,
            status TEXT NOT NULL,
            error TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tag_weights (
            tag_key TEXT PRIMARY KEY,
            boost REAL NOT NULL DEFAULT 0,
            pinned INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS document_pins (
            project TEXT NOT NULL,
            category TEXT NOT NULL,
            document_id TEXT NOT NULL REFERENCES documents(id),
            pinned_at TEXT NOT NULL,
            PRIMARY KEY (project, category)
        );
        -- Who read or wrote what, for the admin access-stats page.
        CREATE TABLE IF NOT EXISTS access_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS access_log_document ON access_log(document_id, id);
        -- Which document a cached Mermaid SVG was rendered from, so /diagram can
        -- be authorized instead of being an open cache.
        CREATE TABLE IF NOT EXISTS diagram_owners (
            sha TEXT NOT NULL,
            document_id TEXT NOT NULL REFERENCES documents(id),
            created_at TEXT NOT NULL,
            PRIMARY KEY (sha, document_id)
        );
        -- Per-reader display preferences. Scope is one signed-in account and the
        -- columns are independent, so a partial update never touches the other
        -- choices. No row means "use the defaults" and never rewrites old data.
        CREATE TABLE IF NOT EXISTS user_preferences (
            email TEXT PRIMARY KEY,
            theme TEXT NOT NULL,
            page_width TEXT NOT NULL,
            text_width TEXT NOT NULL,
            content_zoom INTEGER NOT NULL DEFAULT 100,
            updated_at TEXT NOT NULL
        );
        -- One row per state-changing action, with the server-side identity that
        -- performed it. Reads stay in access_log; this table answers "who changed
        -- what, and when".
        CREATE TABLE IF NOT EXISTS audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            target TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS audit_events_created ON audit_events(created_at, id);
    ''')
    # Older preference tables may predate any of these columns. Add each one
    # before the first SELECT so reading a legacy row never fails with a 500.
    for column, ddl in (
        ('theme', "TEXT NOT NULL DEFAULT 'auto'"),
        ('page_width', "TEXT NOT NULL DEFAULT 'standard'"),
        ('text_width', "TEXT NOT NULL DEFAULT 'full'"),
        ('content_zoom', 'INTEGER NOT NULL DEFAULT 100'),
        ('updated_at', "TEXT NOT NULL DEFAULT ''"),
    ):
        _ensure_column(connection, 'user_preferences', column, ddl)
    if 'view_mode' not in {row['name'] for row in connection.execute('PRAGMA table_info(documents)')}:
        connection.execute("ALTER TABLE documents ADD COLUMN view_mode TEXT NOT NULL DEFAULT 'native'")
    if 'manifest' not in {row['name'] for row in connection.execute('PRAGMA table_info(sites)')}:
        connection.execute('ALTER TABLE sites ADD COLUMN manifest TEXT')
    if 'entry' not in {row['name'] for row in connection.execute('PRAGMA table_info(sites)')}:
        connection.execute("ALTER TABLE sites ADD COLUMN entry TEXT NOT NULL DEFAULT 'index.html'")
    comment_columns = {row['name'] for row in connection.execute('PRAGMA table_info(comments)')}
    if 'deleted_at' not in comment_columns:
        connection.execute('ALTER TABLE comments ADD COLUMN deleted_at TEXT')
    for column, ddl in (
        ('kind', "TEXT NOT NULL DEFAULT 'comment'"),
        ('item_id', 'TEXT'),
        ('section', 'TEXT'),
        ('status', 'TEXT'),
        ('resolved_at', 'TEXT'),
        ('resolution_note', 'TEXT'),
        # Display name captured at write time, so a comment keeps the
        # author's name even when a different reader views it later.
        ('author_name', 'TEXT'),
    ):
        if column not in comment_columns:
            connection.execute(f'ALTER TABLE comments ADD COLUMN {column} {ddl}')
    document_columns = {row['name'] for row in connection.execute('PRAGMA table_info(documents)')}
    if 'doc_type' not in document_columns:
        connection.execute("ALTER TABLE documents ADD COLUMN doc_type TEXT NOT NULL DEFAULT 'file'")
    if 'type' not in document_columns:
        connection.execute("ALTER TABLE documents ADD COLUMN type TEXT NOT NULL DEFAULT 'document'")
        for row in connection.execute('SELECT id, path, doc_type FROM documents').fetchall():
            type_key = 'requirement' if row['doc_type'] == 'issue' else document_types.infer_type(row['path'])
            connection.execute('UPDATE documents SET type=? WHERE id=?', (type_key, row['id']))
    if 'registered_at' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN registered_at TEXT')
    if 'last_opened_at' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN last_opened_at TEXT')
    if 'expiry_days' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN expiry_days INTEGER NOT NULL DEFAULT 20')
    if 'archived_at' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN archived_at TEXT')
    if 'archive_reason' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN archive_reason TEXT')
    if 'lifecycle_state' not in document_columns:
        connection.execute("ALTER TABLE documents ADD COLUMN lifecycle_state TEXT NOT NULL DEFAULT 'active'")
        connection.execute("UPDATE documents SET lifecycle_state='staged' WHERE archived_at IS NOT NULL")
    if 'open_count' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN open_count INTEGER NOT NULL DEFAULT 0')
    if 'source_missing_since' not in document_columns:
        connection.execute('ALTER TABLE documents ADD COLUMN source_missing_since TEXT')
    if 'access_mode' not in document_columns:
        # Existing documents become link-readable after one login. Owners can
        # move a sensitive document to `restricted` afterwards.
        connection.execute("ALTER TABLE documents ADD COLUMN access_mode TEXT NOT NULL DEFAULT 'link'")
    if 'missing_since' not in {row['name'] for row in connection.execute('PRAGMA table_info(sites)')}:
        connection.execute('ALTER TABLE sites ADD COLUMN missing_since TEXT')
    connection.execute(
        'UPDATE documents SET registered_at=? WHERE registered_at IS NULL',
        (lifecycle.now_iso(),),
    )
    connection.execute('CREATE INDEX IF NOT EXISTS documents_archived ON documents(archived_at)')
    connection.execute('CREATE INDEX IF NOT EXISTS documents_type_state ON documents(type, lifecycle_state)')
    connection.execute('CREATE INDEX IF NOT EXISTS comments_kind_status ON comments(document_id, kind, status)')
    connection.execute('CREATE INDEX IF NOT EXISTS comment_attachments_comment ON comment_attachments(comment_id)')
    connection.execute('CREATE INDEX IF NOT EXISTS comment_attachments_document ON comment_attachments(document_id, deleted_at)')
    if connection.execute('SELECT COUNT(*) FROM type_tags').fetchone()[0] == 0:
        connection.execute(
            "INSERT OR IGNORE INTO type_tags(type, tag_key, label, aliases, description, source, status, sort_order) "
            "SELECT d.type, dt.tag_key, MAX(dt.name), '', '', 'discovered', 'confirmed', 0 "
            "FROM document_tags dt JOIN documents d ON d.id = dt.document_id "
            "GROUP BY d.type, dt.tag_key"
        )
    connection.commit()


def connect(db_path):
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    connection = sqlite3.connect(str(path), timeout=10)
    os.chmod(str(path), 0o600)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA busy_timeout = 10000')
    connection.execute('PRAGMA foreign_keys = ON')
    connection.execute('PRAGMA synchronous = NORMAL')
    key = str(path)
    if key in _SCHEMA_READY:
        return connection
    with _SCHEMA_LOCK:
        if key not in _SCHEMA_READY:
            _initialize_schema(connection)
            _SCHEMA_READY.add(key)
    return connection


@contextmanager
def database(db_path):
    connection = connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


DIAGRAM_SRC_RE = re.compile(r'/diagram/([0-9a-f]{64})\.svg')
# Inline SVG keeps the cache hash on the root element instead of an <img> URL.
DIAGRAM_SHA_ATTR_RE = re.compile(r'data-mermaid-sha\s*=\s*(["\'])([0-9a-f]{64})\1')

# Endpoints that expose the content of exactly one document; the gate uses
# this set to tell document reads apart from management surfaces.
DOC_READ_ENDPOINTS = frozenset({
    'alias_view', 'design_alias', 'view', 'render', 'inline', 'media', 'archive',
    'sidecar', 'asset', 'thumb', 'raw',
    'subview', 'subrender', 'subraw', 'subinline', 'subasset',
    'directory', 'directory_file',
    'comments', 'comment_attachment',
    'document_status', 'issue_detail', 'issue_version', 'requirement_submissions',
    'site_view',
})

# Site routes that serve a registered directory entry. `site_view` renders a
# document shell and is therefore in the document set above, so a restricted
# document inside a site cannot bypass its ACL.
SITE_READ_ENDPOINTS = frozenset({
    'site_file', 'site_index', 'site_short',
})


def accounts_enabled():
    """The public edition always requires a local account; there is no
    anonymous or externally-authenticated mode to switch off."""
    return True


def account_role(username):
    """'admin', 'user' or None for a local account name."""
    if not username:
        return None
    data = load_security()
    admin = data.get('admin') or {}
    if username == admin.get('user'):
        return 'admin'
    record = (data.get('users') or {}).get(username) or {}
    return record.get('role') if record else None


def is_admin_email(email):
    """Kept name for call sites that protect a target account: True when the
    named account is an administrator account."""
    return account_role(email) == 'admin'
# Display uses the local part when an author string looks like an email, so
# one account keeps one short name. Historical author_name values stay on the
# row but no longer affect display. Other names pass through unchanged.
def comment_display_name(author):
    if isinstance(author, str) and '@' in author.strip() and ' ' not in author.strip():
        return author.strip().split('@', 1)[0]
    return author


def static_version(filename):
    """Cache-busting value for a file under static/."""
    path = Path(__file__).resolve().with_name('static') / filename
    return int(path.stat().st_mtime_ns) if path.is_file() else 0


def share_tokens_enabled():
    """Share tokens do not exist in the public edition: reading a document
    always requires a signed-in account."""
    return False
def share_token_hash(token):
    return hashlib.sha256(str(token).encode('utf-8')).hexdigest()


def resolve_document_ref(db, ref):
    """Accept a document id or an alias and return the document id."""
    ref = (ref or '').strip()
    if not ref:
        return None
    row = db.execute('SELECT id FROM documents WHERE id = ?', (ref,)).fetchone()
    if row is not None:
        return row['id']
    row = db.execute('SELECT document_id FROM aliases WHERE alias = ?', (ref,)).fetchone()
    if row is not None:
        return row['document_id']
    return None


def record_diagram_owners(db_path, document_id, html):
    """Remember which document a cached Mermaid SVG came from.

    New Markdown inlines the SVG and only keeps ``data-mermaid-sha``; pages
    rendered before that still point an ``<img>`` at ``/diagram/<sha>.svg``.
    Both sources feed the same ownership table, so /diagram stays authorized by
    the owning document regardless of how the page was rendered.
    """
    html = html or ''
    shas = set(DIAGRAM_SRC_RE.findall(html))
    shas.update(match.group(2) for match in DIAGRAM_SHA_ATTR_RE.finditer(html))
    if not shas:
        return
    try:
        with database(db_path) as db:
            db.executemany(
                'INSERT OR IGNORE INTO diagram_owners(sha, document_id, created_at) VALUES (?, ?, ?)',
                [(sha, document_id, lifecycle.now_iso()) for sha in shas],
            )
    except sqlite3.Error:
        pass


def acl_add(db_path, ref, email):
    email = (email or '').strip().lower()
    if not email:
        raise ValueError('an email is required')
    with database(db_path) as db:
        document_id = resolve_document_ref(db, ref)
        if not document_id:
            raise ValueError('unknown document: %s' % ref)
        db.execute(
            'INSERT OR IGNORE INTO doc_acl(document_id, email, created_at) VALUES (?, ?, ?)',
            (document_id, email, lifecycle.now_iso()),
        )
    return document_id, email


def acl_remove(db_path, ref, email):
    """Return (document_id, email) when the reader was dropped, else (None, email)."""
    email = (email or '').strip().lower()
    with database(db_path) as db:
        document_id = resolve_document_ref(db, ref)
        if not document_id:
            raise ValueError('unknown document: %s' % ref)
        cursor = db.execute(
            'DELETE FROM doc_acl WHERE document_id = ? AND email = ?', (document_id, email)
        )
    return (document_id, email) if cursor.rowcount else (None, email)


def acl_list(db_path, ref):
    with database(db_path) as db:
        document_id = resolve_document_ref(db, ref)
        if not document_id:
            raise ValueError('unknown document: %s' % ref)
        rows = db.execute(
            'SELECT email, created_at FROM doc_acl WHERE document_id = ? ORDER BY email',
            (document_id,),
        ).fetchall()
    return document_id, [dict(row) for row in rows]


def record_event(db_path, actor, action, target='', detail=''):
    """Append one audit row. Never raises: auditing must not break the action."""
    try:
        with database(db_path) as db:
            db.execute(
                'INSERT INTO audit_events(actor, action, target, detail, created_at) '
                'VALUES (?, ?, ?, ?, ?)',
                ((actor or 'anonymous')[:120], (action or '')[:60], (target or '')[:200],
                 (detail or '')[:1000], lifecycle.now_iso()),
            )
    except sqlite3.Error:
        pass


def audit_events(db_path, limit=100):
    with database(db_path) as db:
        return [dict(row) for row in db.execute(
            'SELECT id, actor, action, target, detail, created_at FROM audit_events '
            'ORDER BY id DESC LIMIT ?', (int(limit),)
        )]


ACCESS_MODES = ('link', 'restricted')


def document_access_state(db_path, document_id):
    with database(db_path) as db:
        row = db.execute(
            'SELECT access_mode, lifecycle_state FROM documents WHERE id = ?',
            (document_id,),
        ).fetchone()
    if row is None:
        return None
    return {'access_mode': row['access_mode'] or 'link',
            'lifecycle_state': row['lifecycle_state'] or 'active'}


def document_access_mode(db_path, document_id):
    state = document_access_state(db_path, document_id)
    return state['access_mode'] if state else None


def access_log_rows(db_path, ref, limit=50):
    with database(db_path) as db:
        document_id = resolve_document_ref(db, ref)
        if not document_id:
            raise ValueError('unknown document: %s' % ref)
        rows = db.execute(
            'SELECT id, document_id, actor, action, created_at FROM access_log '
            'WHERE document_id = ? ORDER BY id DESC LIMIT ?',
            (document_id, max(1, int(limit))),
        ).fetchall()
    return document_id, [dict(row) for row in rows]


def open_checked(ref, expected):
    if os.path.realpath(ref) != expected:
        raise FileNotFoundError('registered target changed')
    fd = os.open(expected, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FileNotFoundError('not a regular file')
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


def read_checked(ref, expected, limit=TEXT_LIMIT):
    with open_checked(ref, expected) as fp:
        data = fp.read(limit + 1)
    if len(data) > limit:
        raise ValueError('document exceeds render size limit')
    return data


def human_size(size):
    if size is None:
        return '—'
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return '{:.0f} {}'.format(value, unit) if unit == 'B' else '{:.1f} {}'.format(value, unit)
        value /= 1024
    return '{:.1f} TB'.format(value)


def download_prompt_html(name):
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<link rel="stylesheet" href="{}"></head>'
            '<body class="preview-notice-page"><div class="preview-notice">'
            '<h2>文件较大，未在页面中渲染</h2>'
            '<p><strong>{}</strong> 超过约 2 MB。为避免浏览器卡顿，Livefile 只提供下载。</p>'
            '<p>请使用页面顶部的“下载原文件”查看，仍可添加全文评论。</p>'
            '</div></body></html>').format(prefixed('/static/file-preview.css'), html.escape(name))


def code_view_html(text):
    """Render text as a line-numbered code view.

    Line numbers are CSS generated content (``data-line`` + ``::before``), so they
    are absent from ``body.textContent``: comment anchors keep the exact source
    text, and selecting/copying the code never picks up the gutter. The source is
    HTML-escaped and never reformatted (JSON stays byte-for-byte in text form).
    """
    lines = ['<span class="code-line" data-line="{}">{}</span>'.format(number, html.escape(line))
             for number, line in enumerate(text.split('\n'), 1)]
    return ('<!doctype html><html><head><meta charset="utf-8"></head>'
            '<body class="code-preview-body"><div class="code-view"><pre class="code-block">{}</pre>'
            '</div></body></html>').format('\n'.join(lines))


def pdf_sidecar(path):
    """Return a readable same-directory, same-stem PDF next to a PPT/PPTX file.

    The path is derived from the registered document path only; no request value
    reaches the filesystem. Symlinks that escape the source directory are rejected.
    """
    source = Path(path)
    for suffix in ('.pdf', '.PDF'):
        candidate = source.with_suffix(suffix)
        try:
            resolved = str(candidate.resolve(strict=True))
        except OSError:
            continue
        if Path(resolved).suffix.lower() != '.pdf' or Path(resolved).parent != source.parent:
            continue
        try:
            with open_checked(resolved, resolved):
                pass
        except OSError:
            continue
        return resolved
    return None


def list_archive(path):
    """Read only the ZIP central directory; never extract or write anything."""
    listing = {'error': None, 'entries': [], 'truncated': False,
               'total_entries': 0, 'total_size': 0}
    try:
        if os.path.getsize(path) > ARCHIVE_SOURCE_LIMIT:
            listing['error'] = '压缩包体积超过 {}，未展示目录。'.format(human_size(ARCHIVE_SOURCE_LIMIT))
            return listing
        with open_checked(path, path) as fp, zipfile.ZipFile(fp) as bundle:
            infos = bundle.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError):
        listing['error'] = '压缩包已损坏或不是有效的 ZIP 文件。'
        return listing
    except (OSError, ValueError, RuntimeError, NotImplementedError):
        listing['error'] = '无法读取压缩包目录，请下载原文件检查。'
        return listing
    except Exception:
        # Defensive: a malformed central directory must never turn into a 500.
        listing['error'] = '无法读取压缩包目录，请下载原文件检查。'
        return listing
    listing['total_entries'] = len(infos)
    if any(info.flag_bits & 0x1 or info.flag_bits & 0x40 for info in infos):
        listing['error'] = '压缩包包含加密条目，未展示目录。请下载原文件后解密查看。'
        return listing
    total = 0
    for info in infos:
        total += max(0, info.file_size)
        if total > ARCHIVE_TOTAL_LIMIT:
            listing['error'] = '压缩包解压后总大小超过 {}，未展示目录。'.format(human_size(ARCHIVE_TOTAL_LIMIT))
            return listing
        if len(listing['entries']) >= ARCHIVE_MAX_ENTRIES:
            listing['truncated'] = True
            continue
        name = ''.join(ch if ord(ch) >= 32 and ord(ch) != 127 else '?' for ch in info.filename)
        is_dir = info.is_dir()
        if is_dir:
            name = name.rstrip('/')
        listing['entries'].append({'name': name or ('/' if is_dir else ''),
                                   'directory': posixpath.dirname(name),
                                   'is_dir': is_dir,
                                   'size': max(0, info.file_size),
                                   'compressed': max(0, info.compress_size)})
    listing['total_size'] = total
    return listing


def source_hash(path):
    digest = hashlib.sha256()
    with open_checked(path, path) as fp:
        for block in iter(lambda: fp.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def document_hash(doc):
    """Hash only the requirement definition for issue documents.

    Appending a plan, test record, or review must not make existing inline
    comments stale. Non-issue documents keep the whole-file hash.
    """
    if doc.get('doc_type') == 'issue' and Path(doc['path']).suffix.lower() in ('.md', '.markdown'):
        return issue.definition_hash(doc['path'])
    return source_hash(doc['path'])


def evidence_root(path):
    """Find the .agents/evidence directory for a requirement document."""
    resolved = Path(path).expanduser().resolve()
    for parent in resolved.parents:
        if parent.name == '.agents':
            return parent / 'evidence'
    return resolved.parent.parent / 'evidence'


def discover_type_tags(db, type_key):
    """Populate a type's tag catalog from tags currently used by its documents."""
    db.execute(
        "INSERT OR IGNORE INTO type_tags(type, tag_key, label, aliases, description, source, status, sort_order) "
        "SELECT ?, dt.tag_key, MAX(dt.name), '', '', 'discovered', 'confirmed', 0 "
        "FROM document_tags dt JOIN documents d ON d.id = dt.document_id "
        "WHERE d.type = ? GROUP BY dt.tag_key",
        (type_key, type_key),
    )


def move_document(db, document_id, type_key, tags=None, actor='cli', note=''):
    """Reclassify a document without moving or copying its source file."""
    row = db.execute('SELECT * FROM documents WHERE id=?', (document_id,)).fetchone()
    if not row:
        return None
    spec = document_types.spec(type_key)
    if Path(row['path']).is_dir() and spec.key != 'file':
        raise ValueError('directory bundles must stay type=file')
    from_tags = [item['name'] for item in db.execute(
        'SELECT name FROM document_tags WHERE document_id=? ORDER BY kind, name', (document_id,)
    )]
    db.execute(
        'UPDATE documents SET type=?, doc_type=?, view_mode=?, expiry_days=? WHERE id=?',
        (spec.key, spec.legacy_doc_type, 'native', spec.expiry_days, document_id),
    )
    if tags is not None:
        db.execute('DELETE FROM document_tags WHERE document_id=?', (document_id,))
        for raw in tags:
            label = str(raw).strip()
            key = tagging.tag_key(label)
            if not key:
                continue
            db.execute(
                'INSERT OR IGNORE INTO document_tags(document_id, tag_key, name, kind, source, confidence) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                (document_id, key, label, tagging.TOPIC, 'move', 1.0),
            )
            db.execute(
                "INSERT OR IGNORE INTO type_tags(type, tag_key, label, aliases, description, source, status, sort_order) "
                "VALUES (?, ?, ?, '', '', 'discovered', 'confirmed', 0)",
                (spec.key, key, label),
            )
    to_tags = [item['name'] for item in db.execute(
        'SELECT name FROM document_tags WHERE document_id=? ORDER BY kind, name', (document_id,)
    )]
    db.execute(
        'INSERT INTO document_events(document_id, kind, from_type, to_type, from_tags, to_tags, actor, note, created_at) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (document_id, 'move', row['type'], spec.key, json.dumps(from_tags, ensure_ascii=False),
         json.dumps(to_tags, ensure_ascii=False), actor or 'cli', note or '', lifecycle.now_iso()),
    )
    return dict(db.execute('SELECT * FROM documents WHERE id=?', (document_id,)).fetchone())


META_TAG = re.compile(r'<meta\s+[^>]*name\s*=\s*["\']description["\'][^>]*>', re.I)
META_CONTENT = re.compile(r'content\s*=\s*(["\'])(.*?)\1', re.I | re.S)
TITLE_TAG = re.compile(r'<title[^>]*>(.*?)</title>', re.I | re.S)
HEADING = re.compile(r'^#{1,3}\s+(.+?)\s*#*$', re.M)
TAG_STRIP = re.compile(r'<[^>]+>')


MD_PREFIX = re.compile(r'^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+\.\s+)*')
MD_INLINE = re.compile(r'(`{1,3}|!?\[|\]\([^)]*\)|\*\*|__|\*|_)')


def document_meta(path, filename):
    """Summarise a document for the portal: update time, size, summary, section count.

    Only the head of the file is read, so the portal stays fast even when a guide
    is several megabytes, and no markdown/HTML is rendered here.
    """
    meta = {'updated': None, 'size': None, 'summary': '', 'sections': 0}
    try:
        info = os.stat(path)
        meta['updated'] = datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec='seconds')
        meta['size'] = info.st_size
    except OSError:
        return meta
    try:
        with open_checked(path, path) as fp:
            head = fp.read(256 * 1024).decode('utf-8', 'replace')
    except OSError:
        return meta
    is_markdown = Path(filename).suffix.lower() in ('.md', '.markdown')
    description = META_TAG.search(head)
    if description:
        content = META_CONTENT.search(description.group(0))
        meta['summary'] = html.unescape(TAG_STRIP.sub('', content.group(2))).strip() if content else ''
    if not meta['summary'] and is_markdown:
        # First real paragraph: skip headings, front matter, tables, code fences.
        for block in re.split(r'\n\s*\n', head):
            block = block.strip()
            if (not block or block.startswith(('---', '|', '```', '~~~', '<'))
                    or block.lstrip().startswith('#')):
                continue
            lines = [MD_PREFIX.sub('', line, count=1) for line in block.splitlines()]
            meta['summary'] = MD_INLINE.sub('', ' '.join(lines)).strip()
            if meta['summary']:
                break
    if not meta['summary']:
        title = TITLE_TAG.search(head)
        if title:
            meta['summary'] = html.unescape(TAG_STRIP.sub('', title.group(1))).strip()
    meta['summary'] = re.sub(r'\s+', ' ', meta['summary'])[:280]
    if is_markdown:
        meta['sections'] = len(HEADING.findall(head))
    else:
        meta['sections'] = len(re.findall(r'<h2\b', head, re.I))
    return meta


def parse_local(ref, directory):
    try:
        parts = urlsplit(ref.strip())
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith('/'):
            return None
        decoded = unquote(parts.path)
        if '\x00' in decoded or '\\' in decoded:
            return None
        return os.path.abspath(os.path.join(directory, decoded))
    except (ValueError, TypeError):
        return None


def html_for(data, suffix, render_diagrams=False):
    text = data.decode('utf-8', errors='replace')
    if suffix.lower() in ('.md', '.markdown'):
        if rich_markdown is not None:
            body = rich_markdown.render(text, render_diagrams=render_diagrams)
        else:
            body = markdown.markdown(text, extensions=['tables', 'fenced_code', 'sane_lists'])
        return '<!doctype html><html><head><meta charset="utf-8"></head><body>{}</body></html>'.format(body)
    if suffix.lower() in TEXT_EXTS:
        return code_view_html(text)
    return text


def html_refs(text):
    soup = BeautifulSoup(text, 'html.parser')
    result = []
    for tag in soup.find_all(['img', 'source']):
        if tag.get('src'):
            result.append(tag['src'])
    for tag in soup.find_all('link', href=True):
        if 'stylesheet' in [x.lower() for x in tag.get('rel', [])]:
            result.append(tag['href'])
    for tag in soup.find_all(style=True):
        result.extend(css_refs(tag['style']))
    for tag in soup.find_all('style'):
        result.extend(css_refs(tag.get_text()))
    return result


def css_refs(text):
    return [(m.group(1) or m.group(2)).strip() for m in CSS_RE.finditer(text)]


def scan_assets(source, explicit_assets, site_roots=()):
    """Collect local resources a document references.

    A page may sit in a subdirectory and pull "../assets/report.css"; that file is
    outside the page's own directory but inside the registered site root the page
    belongs to. Without the site root the stylesheet silently became about:blank
    and the page lost all its styling in the reader. ``site_roots`` are the roots
    already published through /sites/, so nothing new is exposed by scanning them.
    """
    suffix = source.suffix.lower()
    if source.is_dir():
        return []
    if suffix not in ('.html', '.htm', '.md', '.markdown'):
        return []
    root = str(source.parent)
    contained = [root] + [str(Path(path).resolve()) for path in site_roots]
    try:
        initial = html_refs(html_for(read_checked(str(source), str(source)), suffix))
    except ValueError:
        # Oversized sources can still be registered for raw download.
        return []
    allowed_external = set(explicit_assets)
    pending = [(str(source.parent), ref) for ref in initial]
    seen = set()
    result = []
    while pending:
        directory, ref = pending.pop()
        lexical = parse_local(ref, directory)
        if not lexical or lexical in seen:
            continue
        seen.add(lexical)
        try:
            target = str(Path(lexical).resolve(strict=True))
            inside = any(os.path.commonpath([base, target]) == base for base in contained)
            if not inside and target not in allowed_external:
                continue
            if Path(target).suffix.lower() not in RESOURCE_EXTS:
                continue
            with open_checked(lexical, target):
                pass
            if len(result) >= 300:
                raise ValueError('too many resources')
            token = hashlib.sha256(lexical.encode('utf-8')).hexdigest()[:32]
            result.append((token, lexical, target, Path(target).name))
            if Path(target).suffix.lower() == '.css':
                css = read_checked(lexical, target, limit=2 * 1024 * 1024).decode('utf-8', 'replace')
                pending.extend((os.path.dirname(lexical), child) for child in css_refs(css))
        except (OSError, ValueError):
            continue
    return result


def register(db_path, filename, explicit_assets=(), catalog_entry=None, doc_type=None,
             extra_roots=(), type_key=None, view_mode=None, nested_roots=()):
    source = Path(filename).expanduser().resolve(strict=True)
    is_directory = source.is_dir()
    if is_directory:
        if type_key not in (None, 'file') or doc_type not in (None, 'file'):
            raise ValueError('directories can only be published as type=file')
    elif not source.is_file() or not os.access(str(source), os.R_OK):
        raise ValueError('source must be a readable regular file or directory')
    new_assets = []
    for filename in explicit_assets:
        target = Path(filename).expanduser().resolve(strict=True)
        if not target.is_file() or not os.access(str(target), os.R_OK):
            raise ValueError('explicit asset must be a readable regular file')
        new_assets.append(str(target))
    new_nested_roots = []
    for directory in nested_roots:
        root = Path(directory).expanduser().resolve(strict=True)
        if not root.is_dir() or not os.access(str(root), os.R_OK):
            raise ValueError('nested root must be an existing readable directory')
        new_nested_roots.append(str(root))
    with database(db_path) as db:
        existing = db.execute('SELECT * FROM documents WHERE path = ?', (str(source),)).fetchone()
        explicit_type = type_key is not None or doc_type is not None
        if type_key is None:
            if doc_type == 'issue':
                type_key = 'requirement'
            elif existing is not None and existing['type']:
                type_key = existing['type']
            else:
                type_key = document_types.infer_type(source)
        if is_directory:
            type_key = 'file'
            doc_type = 'file'
            view_mode = 'directory'
        spec = document_types.spec(type_key)
        type_key = spec.key
        if doc_type is None:
            if type_key == 'requirement':
                doc_type = 'issue'
            elif explicit_type or existing is None:
                doc_type = spec.legacy_doc_type
            else:
                doc_type = existing['doc_type'] or spec.legacy_doc_type
        if existing is None:
            db.execute(
                'INSERT INTO documents (id, path, name, registered_at, doc_type, type, '
                'lifecycle_state, view_mode, expiry_days) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (secrets.token_urlsafe(18), str(source), source.name, lifecycle.now_iso(),
                 doc_type, type_key, 'active', view_mode or 'native', spec.expiry_days),
            )
            row = db.execute('SELECT * FROM documents WHERE path = ?', (str(source),)).fetchone()
        else:
            row = existing
            updates = []
            params = []
            if (row['type'] or '') != type_key:
                updates.append('type=?')
                params.append(type_key)
            if (row['doc_type'] or '') != doc_type:
                updates.append('doc_type=?')
                params.append(doc_type)
            if view_mode and (row['view_mode'] or 'native') != view_mode:
                updates.append('view_mode=?')
                params.append(view_mode)
            if updates:
                db.execute('UPDATE documents SET ' + ', '.join(updates) + ' WHERE id=?',
                           (*params, row['id']))
                row = db.execute('SELECT * FROM documents WHERE id = ?', (row['id'],)).fetchone()
        if catalog_entry:
            upsert_alias(db, *catalog_entry, row['id'])
        elif not is_directory and not db.execute('SELECT 1 FROM aliases WHERE document_id=?', (row['id'],)).fetchone():
            tagging.auto_tag_document(db, row['id'])
        db.executemany('INSERT OR IGNORE INTO explicit_assets (document_id, path) VALUES (?, ?)',
                       [(row['id'], path) for path in new_assets])
        # Re-publishing accumulates nested roots, exactly like explicit assets:
        # an already trusted directory is never silently dropped.
        db.executemany('INSERT OR IGNORE INTO nested_roots (document_id, path) VALUES (?, ?)',
                       [(row['id'], path) for path in new_nested_roots])
        authorized = [asset['path'] for asset in db.execute('SELECT path FROM explicit_assets WHERE document_id = ?', (row['id'],))]
        sites = [site['root'] for site in db.execute('SELECT root FROM sites')]
        assets = scan_assets(source, authorized, list(sites) + list(extra_roots))
        db.execute('DELETE FROM assets WHERE document_id = ?', (row['id'],))
        db.executemany('INSERT INTO assets VALUES (?, ?, ?, ?, ?)',
                       [(row['id'], *asset) for asset in assets])
        return dict(row)


def import_database(db_path, source_path):
    source = Path(source_path).expanduser().resolve(strict=True)
    if source == Path(db_path).expanduser().resolve():
        raise ValueError('source and destination databases are identical')
    uri = 'file:' + quote(str(source), safe='/') + '?mode=ro'
    source_db = sqlite3.connect(uri, uri=True)
    source_db.row_factory = sqlite3.Row
    report = {'documents_added': 0, 'comments_added': 0}
    try:
        source_db.execute('BEGIN')
        with database(db_path) as target:
            for row in source_db.execute('SELECT id,path,name FROM documents'):
                existing = target.execute('SELECT id,path,name FROM documents WHERE id=? OR path=?', (row['id'], row['path'])).fetchall()
                if existing:
                    if len(existing) != 1 or dict(existing[0]) != dict(row):
                        raise ValueError('document identity conflict; migrate explicitly')
                else:
                    target.execute(
                        'INSERT INTO documents(id,path,name,registered_at) VALUES(?,?,?,?)',
                        (*tuple(row), lifecycle.now_iso()),
                    )
                    report['documents_added'] += 1
            for table, columns in (('assets', 'document_id,token,ref_path,path,name'),
                                   ('explicit_assets', 'document_id,path')):
                for row in source_db.execute('SELECT ' + columns + ' FROM ' + table):
                    placeholders = ','.join('?' for _ in row)
                    target.execute('INSERT OR IGNORE INTO ' + table + '(' + columns + ') VALUES(' + placeholders + ')', tuple(row))
            rows = list(source_db.execute('SELECT * FROM comments ORDER BY CASE WHEN parent_id IS NULL THEN 0 ELSE 1 END,id'))
            provenance = str(source)
            for row in rows:
                prior = target.execute('SELECT target_comment_id FROM imported_comments WHERE source=? AND source_comment_id=?', (provenance, row['id'])).fetchone()
                if prior:
                    continue
                parent = None
                if row['parent_id'] is not None:
                    mapped = target.execute('SELECT target_comment_id FROM imported_comments WHERE source=? AND source_comment_id=?', (provenance, row['parent_id'])).fetchone()
                    if not mapped:
                        raise ValueError('reply parent is missing from import')
                    parent = mapped['target_comment_id']
                cursor = target.execute('INSERT INTO comments(document_id,parent_id,author,text,anchor,source_hash,created_at) VALUES(?,?,?,?,?,?,?)',
                                        (row['document_id'], parent, row['author'], row['text'], row['anchor'], row['source_hash'], row['created_at']))
                target.execute('INSERT INTO imported_comments(source,source_comment_id,target_comment_id) VALUES(?,?,?)', (provenance, row['id'], cursor.lastrowid))
                report['comments_added'] += 1
    finally:
        source_db.close()
    return report


def upsert_alias(db, alias, title, project, category, document_id):
    parts = alias.split('/')
    if (not parts or any(not part or part in ('.', '..') or part.startswith('.') for part in parts)
            or not re.fullmatch(r'[A-Za-z0-9_./-]+', alias) or len(alias) > 240):
        raise ValueError('invalid alias path')
    doc = db.execute('SELECT * FROM documents WHERE id=?', (document_id,)).fetchone()
    if not doc:
        raise ValueError('document is not registered')
    existing = db.execute('SELECT document_id FROM aliases WHERE alias=?', (alias,)).fetchone()
    if existing and existing['document_id'] != document_id:
        raise ValueError('alias is already assigned to a different document')
    head = tagging.read_head(doc['path'])
    inferred = tagging.infer_tags(db, doc['path'], title or '', project or '', category or '', head, alias_path=alias)
    title = (title or '').strip() or inferred['title']
    if not title.strip():
        raise ValueError('title could not be inferred')
    project = inferred['project']['name']
    category = tagging.canonical_category(category, db) or inferred['category']['name']
    if category == '未分类':
        category = inferred['category']['name']
    db.execute('INSERT INTO aliases(alias,document_id,title,project,category) VALUES(?,?,?,?,?) '
               'ON CONFLICT(alias) DO UPDATE SET title=excluded.title,project=excluded.project,category=excluded.category',
               (alias, document_id, title.strip(), project, category))
    tagging.store_tags(db, document_id, inferred['tags'])


def register_alias(db_path, alias, document_id, title, project, category):
    with database(db_path) as db:
        upsert_alias(db, alias, title, project, category, document_id)
    return alias


class SiteReferenceParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ('src', 'href') and value:
                self.references.add(value)


def create_site_manifest(root, pages, output):
    site_root = Path(root).expanduser().resolve(strict=True)
    manifest = Path(output).expanduser().resolve()
    manifest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with sqlite3.connect(str(manifest)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS files(relative TEXT PRIMARY KEY)')
        entries = set()
        for page in pages:
            entry = site_root / page
            resolved = entry.resolve(strict=True)
            if not resolved.is_file() or os.path.commonpath([str(site_root), str(resolved)]) != str(site_root):
                raise ValueError('site page is not a regular file inside the root')
            entries.add(entry.relative_to(site_root).as_posix())
            parser = SiteReferenceParser()
            with open_checked(str(entry), str(resolved)) as fp:
                decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
                for chunk in iter(lambda: fp.read(256 * 1024), b''):
                    parser.feed(decoder.decode(chunk))
                parser.feed(decoder.decode(b'', final=True))
                parser.close()
            for ref in parser.references:
                lexical = parse_local(ref, str(entry.parent))
                if not lexical:
                    continue
                path = Path(lexical)
                try:
                    relative = path.relative_to(site_root)
                    resolved = path.resolve(strict=True)
                    if (any(part.startswith('.') for part in relative.parts)
                            or os.path.commonpath([str(site_root), str(resolved)]) != str(site_root)
                            or not resolved.is_file() or path.suffix.lower() not in SITE_EXTS):
                        continue
                    with open_checked(str(path), str(resolved)):
                        pass
                    entries.add(relative.as_posix())
                except (OSError, ValueError):
                    continue
        db.executemany('INSERT OR IGNORE INTO files(relative) VALUES(?)', [(entry,) for entry in entries])
    os.chmod(str(manifest), 0o600)
    return len(entries)


def register_site(db_path, name, root, title, manifest=None, entry='index.html'):
    if (not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', name) or not title.strip()
            or name in {'view', 'design', 'sites', 'site-view', 'static', 'asset', 'api', 'render', 'inline',
                        'media', 'archive', 'sidecar'}):
        raise ValueError('invalid site name or title')
    if any(not part or part in ('.', '..') or part.startswith('.') for part in entry.split('/')):
        raise ValueError('invalid site entry')
    path = Path(root).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise ValueError('site root must be an existing directory')
    manifest_path = None
    if manifest is not None:
        manifest_path = str(Path(manifest).expanduser().resolve(strict=True))
        with sqlite3.connect('file:' + quote(manifest_path, safe='/') + '?mode=ro', uri=True) as check:
            check.execute('SELECT relative FROM files LIMIT 1').fetchall()
    with database(db_path) as db:
        previous = db.execute('SELECT root FROM sites WHERE name=?', (name,)).fetchone()
        if previous and previous['root'] != str(path):
            raise ValueError('site name is already assigned to a different root')
        db.execute('INSERT INTO sites(name,root,title,manifest,entry) VALUES(?,?,?,?,?) '
                   'ON CONFLICT(name) DO UPDATE SET title=excluded.title,manifest=excluded.manifest,entry=excluded.entry',
                   (name, str(path), title.strip(), manifest_path, entry))
    return name


SITE_EXTS = {'.html', '.htm', '.md', '.markdown', '.css', '.js', '.mjs', '.json', '.png', '.jpg', '.jpeg',
             '.gif', '.webp', '.avif', '.svg', '.ico', '.woff', '.woff2', '.ttf', '.otf', '.pdf', '.txt',
             '.mp4', '.webm', '.zip'}


def with_base_path(base):
    """Append the configured mount prefix to a public base URL (never twice)."""
    prefix = configured_base_path()
    if prefix and not base.endswith(prefix):
        return base + prefix
    return base


def urls(document, host, port, base_url=None):
    base = base_url.rstrip('/') if base_url else 'http://{}:{}'.format(host, port)
    base = with_base_path(base)
    suffix = '/{}/{}'.format(document['id'], quote(document['name'], safe=''))
    return {'id': document['id'], 'name': document['name'],
            'raw_url': base + suffix, 'view_url': base + '/view' + suffix}


def asset_mapping(db, document_id):
    return {row['ref_path']: dict(row) for row in db.execute('SELECT * FROM assets WHERE document_id = ?', (document_id,))}


def safe_data_image(ref):
    match = re.fullmatch(r'data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/]*={0,2})', ref.strip(), re.I)
    if not match:
        return False
    try:
        data = base64.b64decode(match.group(2), validate=True)
    except (ValueError, binascii.Error):
        return False
    kind = match.group(1).lower()
    return ((kind == 'png' and data.startswith(b'\x89PNG\r\n\x1a\n'))
            or (kind == 'jpeg' and data.startswith(b'\xff\xd8\xff'))
            or (kind == 'gif' and data.startswith((b'GIF87a', b'GIF89a')))
            or (kind == 'webp' and data.startswith(b'RIFF') and data[8:12] == b'WEBP'))


def asset_link(ref, directory, mapping, document_id, asset_prefix=None):
    if safe_data_image(ref):
        return ref.strip()
    if ref.strip().lower().startswith('data:'):
        # Only raster images are allowed inline; a data: URI for a font, stylesheet
        # or script would otherwise survive as-is or silently become about:blank.
        return None
    lexical = parse_local(ref, directory)
    if not lexical or lexical not in mapping:
        return None
    row = mapping[lexical]
    base = asset_prefix or prefixed('/asset/{}/'.format(document_id))
    result = base + '{}/{}'.format(row['token'], quote(row['name'], safe=''))
    parts = urlsplit(ref)
    if parts.fragment:
        result += '#' + quote(parts.fragment, safe='')
    return result


def rewrite_css(css, directory, mapping, document_id, asset_prefix=None):
    def replace(match):
        original = (match.group(1) or match.group(2)).strip()
        new = asset_link(original, directory, mapping, document_id, asset_prefix) or 'about:blank'
        if match.group(2) is not None:
            return '@import url("{}")'.format(new)
        return 'url("{}")'.format(new)
    return CSS_RE.sub(replace, css)


def _serialize_lenient(nodes):
    """Serialize CSS nodes, dropping parse errors instead of raising.

    A document may carry a construct tinycss2 cannot parse; that must not turn
    the whole page into a 500, and it must not echo the broken text back.
    """
    chunks = []
    for node in nodes:
        try:
            chunks.append(tinycss2.serialize([node]))
        except Exception:
            continue
    return ''.join(chunks)


def _split_selectors(selector):
    parts, depth, start = [], 0, 0
    for index, char in enumerate(selector):
        if char in '([':
            depth += 1
        elif char in ')]':
            depth = max(0, depth - 1)
        elif char == ',' and depth == 0:
            parts.append(selector[start:index])
            start = index + 1
    parts.append(selector[start:])
    return [part.strip() for part in parts if part.strip()]


def guard_document_css(css):
    """Keep a document's own text styles from overriding the reader's layout.

    A document must be able to colour its own components (sidebar, callouts,
    figures), but its global element rules must not cancel the reader's typography
    and width. Every global selector inside a rule is therefore emitted as
    ``:where(<sel>):not(<sentinel>)``: specificity drops to 0, so reader.css always
    wins, and the sentinel matches no element — so the document still styles its
    own markup. Component selectors (".hero", ".part-title") are left untouched.
    """
    if tinycss2 is None:
        return css
    try:
        rules = tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)
    except Exception:
        return css
    return _serialize_lenient(_guard_rules(rules))


def _guard_rules(rules):
    kept = []
    for rule in rules:
        if rule.type == 'error':
            # Unparsable text must not be echoed into the rendered page.
            continue
        kept.append(rule)
        if rule.type == 'at-rule' and rule.content is not None:
            # @media / @supports / @layer blocks hold their own rules.
            nested = tinycss2.parse_rule_list(rule.content, skip_comments=True, skip_whitespace=True)
            rule.content = _guard_rules(nested)
            continue
        if rule.type != 'qualified-rule':
            continue
        original = tinycss2.serialize(rule.prelude).strip()
        guarded = []
        changed = False
        for part in _split_selectors(original):
            first = part.split()[0].strip() if part.split() else ''
            if first.lower() in GUARDED_SELECTORS:
                guarded.append(':where({}):not{}'.format(part, GUARD_SENTINEL))
                changed = True
            else:
                guarded.append(part)
        if changed:
            rule.prelude = tinycss2.parse_component_value_list(', '.join(guarded))
    return kept


REVIEW_MODE_CSS = '''
html[data-livefile-review="1"] body { max-width: none !important; margin: 0 !important; padding: 0 !important; overflow: auto !important; height: auto !important; background: var(--paper, #f7f6f2); }
html[data-livefile-review="1"] .deck { width: auto !important; height: auto !important; }
html[data-livefile-review="1"] .page { display: flex !important; width: 100%; max-width: 1440px; height: auto; min-height: 760px; margin: 0 auto 18px; box-shadow: none; overflow: visible; }
html[data-livefile-review="1"] .nav { display: none !important; }
@media (max-width: 1100px) {
  html[data-livefile-review="1"] .page { padding: 18px 20px; min-height: 100vh; margin-bottom: 12px; }
}
'''


def build_nested_resolver(db_path, document_id, base_roots, exclude_path=None):
    """Resolve a relative document link into an unlisted nested-subdocument URL.

    The returned callable only accepts regular, readable HTML/text/image/PDF
    files that stay inside one of ``base_roots``. Every accepted target is
    recorded in ``nested_links`` so the read routes can re-verify containment
    and serve the live file under the parent document's permissions.
    ``exclude_path`` keeps a document's links to itself relative, so
    same-document fragment links still scroll inside the existing preview
    instead of reloading the whole shell.
    """
    roots = [str(Path(root).resolve()) for root in base_roots]

    def contained(target):
        for root in roots:
            try:
                if os.path.commonpath([root, target]) == root:
                    return True
            except ValueError:
                continue
        return False

    def resolve(href, current_dir):
        if not isinstance(href, str):
            return None
        value = href.strip()
        if not value or value.startswith('#') or value.startswith('/'):
            return None
        try:
            parts = urlsplit(value)
        except (TypeError, ValueError):
            return None
        if parts.scheme or parts.netloc or not parts.path:
            return None
        lexical = parse_local(parts.path, current_dir)
        if not lexical:
            return None
        try:
            target_path = Path(lexical).resolve(strict=True)
            if target_path.is_dir():
                # A link to a directory opens its README, matching how readers
                # browse a docs folder in a repository.
                readme = target_path / 'README.md'
                if not readme.is_file():
                    return None
                target_path = readme.resolve(strict=True)
            target = str(target_path)
            if exclude_path is not None and target == exclude_path:
                return None
            if target_path.suffix.lower() not in NESTED_DOC_EXTS:
                return None
            if not contained(target):
                return None
            with open_checked(target, target):
                pass
        except (OSError, ValueError):
            return None
        token = hashlib.sha256(target.encode('utf-8')).hexdigest()[:32]
        try:
            with database(db_path) as db:
                db.execute(
                    'INSERT OR REPLACE INTO nested_links (document_id, token, path, name) VALUES (?, ?, ?, ?)',
                    (document_id, token, target, target_path.name),
                )
        except sqlite3.Error:
            return None
        url = prefixed('/subview/{}/{}/{}'.format(document_id, token, quote(target_path.name, safe='')))
        if parts.fragment:
            url += '#' + quote(parts.fragment, safe='')
        return url

    return resolve


THEME_CHOICES = ('auto', 'light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper')
PAGE_WIDTH_CHOICES = ('standard', 'wide', 'full')
TEXT_WIDTH_CHOICES = ('narrow', 'standard', 'wide', 'full')
CONTENT_ZOOM_CHOICES = (80, 90, 100, 110, 120, 130, 140, 150, 160)
DEFAULT_PREFERENCES = {'theme': 'auto', 'page_width': 'standard',
                       'text_width': 'full', 'content_zoom': 100}


CATALOG_CAP = 10


def _valid_choice(value, choices):
    return value if value in choices else None


def request_account_user():
    """The signed-in account name for this request, or None.

    Identity comes only from the local account session (set by /login) or
    from HTTP Basic credentials verified against the local account store.
    There is no external identity provider and no trusted header.
    """
    if not has_request_context():
        return None
    try:
        user = session.get('account_user')
    except RuntimeError:
        user = None
    if user:
        return user
    header = request.headers.get('Authorization', '')
    if header.lower().startswith('basic '):
        try:
            raw = base64.b64decode(header.split(' ', 1)[1]).decode('utf-8', 'replace')
            name, _, password = raw.partition(':')
        except (ValueError, binascii.Error):
            return None
        if name and verify_account(load_security(), name, password):
            return name
    return None


def request_account_name():
    """Display name for the signed-in account (the account name itself)."""
    return request_account_user() or ''
def _preferences_db_path():
    try:
        return current_app.config.get('LIVEFILE_DB_PATH')
    except RuntimeError:
        return None


def stored_preferences(db_path, email):
    """The one row for this email, or None when the reader keeps defaults."""
    if not db_path or not email:
        return None
    with database(db_path) as db:
        row = db.execute(
            'SELECT theme, page_width, text_width, content_zoom FROM user_preferences WHERE email=?',
            (email,),
        ).fetchone()
    return dict(row) if row is not None else None


def current_preferences():
    """Resolve the signed-in reader's preferences once per request.

    The result is cached on ``g`` so a page that both renders an iframe and
    passes template context still issues a single preference query. Anonymous
    requests never touch the table and fall back to browser-local storage.
    """
    prefs = dict(DEFAULT_PREFERENCES)
    prefs['account'] = False
    prefs['stored'] = False
    if not has_request_context():
        return prefs
    cached = getattr(g, '_livefile_preferences', None)
    if cached is not None:
        return cached
    email = request_account_user()
    prefs['account'] = bool(email)
    if email:
        row = stored_preferences(_preferences_db_path(), email)
        if row is not None:
            prefs.update(row)
            prefs['stored'] = True
    g._livefile_preferences = prefs
    return prefs


def request_theme():
    """Resolve the theme for a rendered document.

    Priority: a valid ?theme= argument, then the signed-in reader's stored
    theme, then the livefile-theme cookie, then auto. Outside a request context
    (tests, CLI) the default is auto.
    """
    if not has_request_context():
        return 'auto'
    url_theme = _valid_choice(request.args.get('theme'), THEME_CHOICES)
    if url_theme:
        return url_theme
    prefs = current_preferences()
    if prefs.get('account') and prefs.get('stored'):
        stored_theme = _valid_choice(prefs.get('theme'), THEME_CHOICES)
        if stored_theme:
            return stored_theme
    cookie_theme = _valid_choice(request.cookies.get('livefile-theme'), THEME_CHOICES)
    return cookie_theme or 'auto'


def with_theme(url, theme):
    """Append a valid theme to a preview URL so the iframe's first paint matches
    the shell's temporary ?theme= override. Never persists anything."""
    if not url or not theme:
        return url
    separator = '&' if urlsplit(url).query else '?'
    return url + separator + 'theme=' + quote(theme)


def rewrite_html(text, directory, mapping, document_id, document_hash, review_mode=False,
                 code_preview=False, issue_mode=False, nested_resolver=None, asset_prefix=None):
    soup = BeautifulSoup(text, 'html.parser')
    if not soup.html:
        head = soup.find('head', recursive=False)
        body = soup.find('body', recursive=False)
        head = head.extract() if head else soup.new_tag('head')
        body = body.extract() if body else soup.new_tag('body')
        for node in list(soup.contents):
            if not isinstance(node, Doctype):
                body.append(node.extract())
        html_root = soup.new_tag('html')
        html_root.append(head)
        html_root.append(body)
        soup.append(html_root)
    elif not soup.head:
        soup.html.insert(0, soup.new_tag('head'))
    for meta in soup.find_all('meta', attrs={'name': 'document-source-sha256'}):
        meta.decompose()
    hash_meta = soup.new_tag('meta', attrs={'name': 'document-source-sha256', 'content': document_hash})
    soup.head.insert(0, hash_meta)
    # Pin the document to the reader's resolved theme instead of the source
    # document's own preference. The value comes from ?theme=/cookie/auto; the
    # shell syncs it again after load so shell and iframe stay in step. Do not
    # emit a `color-scheme: light only` meta: data-theme is the contract and
    # native controls must keep following the active palette.
    theme = request_theme()
    prefs = current_preferences()
    layout_attrs = {
        'data-theme': theme,
        'data-page-width': _valid_choice(prefs.get('page_width'), PAGE_WIDTH_CHOICES) or 'standard',
        'data-text-width': _valid_choice(prefs.get('text_width'), TEXT_WIDTH_CHOICES) or 'full',
        'data-content-zoom': str(_valid_choice(prefs.get('content_zoom'), CONTENT_ZOOM_CHOICES) or 100),
    }
    for key, value in layout_attrs.items():
        soup.html[key] = value
    for body_tag in soup.find_all('body'):
        for key, value in layout_attrs.items():
            body_tag[key] = value
    if review_mode:
        soup.html['data-livefile-review'] = '1'
    # Append our trusted reader styles after source resources are rewritten.
    for tag in soup.find_all(['base', 'script', 'iframe', 'object', 'embed', 'form']):
        tag.decompose()
    for tag in soup.find_all('meta'):
        if tag.get('http-equiv', '').lower() == 'refresh':
            tag.decompose()
    for tag in soup.find_all(['img', 'source']):
        if tag.get('src'):
            tag['src'] = asset_link(tag['src'], directory, mapping, document_id, asset_prefix) or 'about:blank'
        tag.attrs.pop('srcset', None)
    for tag in soup.find_all('img', attrs={'data-mermaid-sha': True}):
        sha = tag.get('data-mermaid-sha', '')
        if re.fullmatch(r'[0-9a-f]{64}', sha):
            tag['src'] = prefixed('/diagram/' + sha + '.svg')
        else:
            tag.decompose()
    for tag in soup.find_all('link', href=True):
        if 'stylesheet' in [x.lower() for x in tag.get('rel', [])]:
            tag['href'] = asset_link(tag['href'], directory, mapping, document_id, asset_prefix) or 'about:blank'
    for tag in soup.find_all(style=True):
        tag['style'] = rewrite_css(tag['style'], directory, mapping, document_id, asset_prefix)
    for tag in soup.find_all('style'):
        tag.string = guard_document_css(rewrite_css(tag.get_text(), directory, mapping, document_id, asset_prefix))
    if nested_resolver is not None:
        for tag in soup.find_all('a', href=True):
            rewritten = nested_resolver(tag['href'], directory)
            if rewritten:
                tag['href'] = rewritten
                tag['data-nested-doc'] = '1'
    reader_style = soup.new_tag('link', attrs={'rel': 'stylesheet', 'href': prefixed('/static/reader.css'),
                                              'data-reader-style': 'true'})
    # reader.css consumes the shared --lf-* tokens, so the token sheet must be
    # present inside the rendered document (the shell's copy does not cross the
    # iframe boundary). This is a stylesheet, not an inline script.
    soup.head.append(soup.new_tag('link', attrs={'rel': 'stylesheet', 'href': prefixed('/static/theme.css'),
                                                 'data-theme-style': 'true'}))
    soup.head.append(reader_style)
    if code_preview:
        # Added after source-resource rewriting so it cannot become about:blank.
        soup.head.append(soup.new_tag('link', attrs={'rel': 'stylesheet',
                                                     'href': prefixed('/static/file-preview.css'),
                                                     'data-file-preview-style': 'true'}))
    if issue_mode:
        soup.head.append(soup.new_tag('link', attrs={'rel': 'stylesheet', 'href': prefixed('/static/issue.css'),
                                                     'data-issue-style': 'true'}))
    if review_mode:
        review_style = soup.new_tag('style', attrs={'data-livefile-review-style': 'true'})
        review_style.string = REVIEW_MODE_CSS
        soup.head.append(review_style)
    return str(soup)


# --- write rate limiting ------------------------------------------------------
# A signed-in agent can still flood the database, so every write endpoint has a
# small per-actor budget. The window is per process; the proxy also limits.
WRITE_LIMITS = {
    'comments': (20, 60.0),
    'attachments': (20, 60.0),
    'preferences': (30, 60.0),
    'access-request': (5, 60.0),
    'renew': (10, 60.0),
    'move': (10, 60.0),
    'access-control': (20, 60.0),
}
_WRITE_BUCKETS = {}
_WRITE_LOCK = threading.Lock()


def write_rate_limited(actor, action):
    """True when this actor exhausted the budget for ``action``."""
    limit, window = WRITE_LIMITS.get(action, (30, 60.0))
    key = (action, (actor or 'anonymous').lower())
    now = time.monotonic()
    with _WRITE_LOCK:
        bucket = _WRITE_BUCKETS.setdefault(key, [])
        while bucket and now - bucket[0] > window:
            bucket.pop(0)
        if len(bucket) >= limit:
            return True
        bucket.append(now)
        if len(_WRITE_BUCKETS) > 5000:
            for stale in [k for k, v in _WRITE_BUCKETS.items() if not v or now - v[-1] > window]:
                _WRITE_BUCKETS.pop(stale, None)
    return False


# --- page icons ---------------------------------------------------------------
# The tab icon tells the reader what kind of page is open: the document hub, a
# document, a requirement, a shared file, the portal.
FAVICON_GLYPHS = {
    'document': ('#2457B2', '文'),
    'requirement': ('#B45309', '需'),
    'portal': ('#1F2937', '文'),
}
_CATALOG_ICON = (
    "<circle cx='32' cy='32' r='31' fill='#0B1F3A'/>"
    "<circle cx='32' cy='32' r='28' fill='none' stroke='#94A3B8' stroke-width='2'/>"
    "<path d='M19 49 L32 13 L45 49 M24 38 H40' fill='none' stroke='#FFFFFF' "
    "stroke-width='6' stroke-linecap='square' stroke-linejoin='miter'/>"
)
_FOLDER_ICON = (
    "<path d='M6 16a6 6 0 0 1 6-6h13l6 8h27a6 6 0 0 1 6 6v24a6 6 0 0 1-6 6H12a6 6 0 0 1-6-6z' "
    "fill='#2457B2'/><path d='M6 26h52v22a6 6 0 0 1-6 6H12a6 6 0 0 1-6-6z' fill='#4C82E0'/>"
)


def favicon_data_uri(kind):
    """Return a data: URI SVG tab icon for a page kind."""
    kind = (kind or 'document').strip().lower()
    if kind == 'catalog':
        svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>{}</svg>".format(_CATALOG_ICON)
    elif kind == 'file':
        svg = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>{}</svg>".format(_FOLDER_ICON)
    else:
        background, glyph = FAVICON_GLYPHS.get(kind, FAVICON_GLYPHS['document'])
        svg = (
            "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
            "<rect width='64' height='64' rx='14' fill='{bg}'/>"
            "<text x='32' y='45' font-size='38' font-family='sans-serif' font-weight='700' "
            "text-anchor='middle' fill='#FFFFFF'>{glyph}</text></svg>"
        ).format(bg=background, glyph=glyph)
    return 'data:image/svg+xml,' + quote(svg, safe='')


def request_is_https():
    """Whether the client reached us over TLS, directly or through the proxy."""
    if request.is_secure:
        return True
    forwarded = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
    return forwarded == 'https'


def same_origin():
    """Compare Origin against Host, accepting http and https behind a TLS proxy.

    When the proxy reports a scheme, the Origin must use the same one, so a
    plaintext page cannot post into an https session.
    """
    origin = request.headers.get('Origin')
    if not origin:
        return False
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or parsed.netloc.lower() != request.host.lower():
        return False
    forwarded = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
    if forwarded in ('http', 'https'):
        return parsed.scheme == forwarded
    return True


def same_referrer():
    """Allow a normal same-origin form POST that carries Referer but no Origin."""
    referer = request.headers.get('Referer')
    if not referer:
        return False
    parsed = urlsplit(referer)
    return parsed.scheme in ('http', 'https') and parsed.netloc.lower() == request.host.lower()


def create_app(db_path, allowed_hosts):
    app = Flask(__name__)
    app.jinja_env.globals['favicon'] = favicon_data_uri
    log_handler = logging.StreamHandler()
    log_handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    app.logger.handlers = [log_handler]
    app.logger.setLevel(logging.INFO)
    app.logger.propagate = False
    allowed_hosts = {host.lower() for host in allowed_hosts}
    # Module-level helpers (request_theme, current_preferences) read the same
    # database without holding a closure, so the preference query stays opt-in.
    app.config['LIVEFILE_DB_PATH'] = db_path
    app.config['MAX_CONTENT_LENGTH'] = max(16 * 1024 * 1024, DIRECTORY_UPLOAD_LIMIT)
    app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
    sandbox_csp = "sandbox allow-same-origin; default-src 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:"
    # Serve the app under a path prefix: SCRIPT_NAME drives `url_for`, and the
    # session cookie path has to follow it by hand.
    app.wsgi_app = PrefixMiddleware(app.wsgi_app)
    app.session_interface = PrefixSessionInterface()

    @app.context_processor
    def inject_base_path():
        prefs = current_preferences()
        return {
            'base_path': base_path(),
            'preference_theme': prefs['theme'],
            'preference_page_width': prefs['page_width'],
            'preference_text_width': prefs['text_width'],
            'preference_content_zoom': prefs['content_zoom'],
            'preference_account': prefs['account'],
            'initial_theme': request_theme(),
        }

    @app.before_request
    def align_cookie_security():
        # Flask reads this flag when it writes the session cookie, so a TLS
        # deployment gets Secure cookies and a plaintext one keeps working.
        app.config['SESSION_COOKIE_SECURE'] = request_is_https()

    @app.before_request
    def check_host():
        if request.host.lower() not in allowed_hosts:
            abort(400)

    security_state = {'mtime': None, 'data': load_security()}

    def security():
        try:
            mtime = SECURITY_FILE.stat().st_mtime
        except OSError:
            mtime = None
        if security_state['mtime'] != mtime:
            security_state['data'] = load_security()
            security_state['mtime'] = mtime
            # Rotating the secret in security.json invalidates every issued
            # cookie without restarting the service.
            app.secret_key = security_state['data']['session_secret']
        return security_state['data']

    initial_security = security()
    app.secret_key = initial_security['session_secret']
    app.config.update(
        PERMANENT_SESSION_LIFETIME=timedelta(days=int(initial_security.get('session_days') or 30)),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=False,
    )

    def public_aliases():
        return set(security().get('public_aliases') or [])

    def secret_fingerprint():
        secret = str(security().get('session_secret') or '')
        return hashlib.sha256(secret.encode()).hexdigest()[:16]

    def admin_from_request():
        if session.get('admin_user') and session.get('key_fp') == secret_fingerprint():
            return True
        header = request.headers.get('Authorization', '')
        if not header.lower().startswith('basic '):
            return False
        try:
            raw = base64.b64decode(header.split(' ', 1)[1]).decode('utf-8', 'replace')
            user, _, password = raw.partition(':')
        except (ValueError, binascii.Error):
            return False
        return verify_account(security(), user, password) == 'admin'

    def alias_matches_public(alias):
        aliases = public_aliases()
        if alias in aliases:
            return True
        return any(alias.startswith(item.rstrip('/') + '/') for item in aliases)

    def alias_is_public(alias):
        """Anonymous access needs both a shared alias and an active document."""
        if not alias_matches_public(alias):
            return False
        with database(db_path) as db:
            row = db.execute(
                'SELECT d.lifecycle_state FROM aliases a'
                ' JOIN documents d ON d.id = a.document_id WHERE a.alias = ?',
                (alias,),
            ).fetchone()
        if row is None:
            return False
        return (row['lifecycle_state'] or '') == 'active'

    def document_is_public(document_id):
        if not public_aliases():
            return False
        with database(db_path) as db:
            row = db.execute('SELECT lifecycle_state FROM documents WHERE id = ?', (document_id,)).fetchone()
            if row is None or (row['lifecycle_state'] or '') != 'active':
                return False
            rows = db.execute('SELECT alias FROM aliases WHERE document_id = ?', (document_id,)).fetchall()
        return any(alias_matches_public(item['alias']) for item in rows)

    # Endpoints that are readable when (and only when) the document is shared.
    DOC_ENDPOINTS = {
        'alias_view', 'view', 'render', 'inline', 'media', 'asset', 'archive',
        'sidecar', 'thumb', 'comments', 'upload_comment_attachment',
        'delete_comment', 'comment_attachment', 'issue_detail',
        'requirement_submissions', 'create_requirement_item',
        'submit_requirement', 'document_status',
        'subview', 'subrender', 'subraw', 'subinline', 'subasset',
    }

    # --- account gate: the public edition has exactly one mode ---
    # every route requires a signed-in local account (see require_account).

    def account_user():
        """The signed-in account name, or None (see request_account_user)."""
        return request_account_user()

    def account_name():
        """The display name for the signed-in account, or ''."""
        return request_account_name()

    def rate_actor():
        """Who to charge for a write: the signed-in email, else the client IP."""
        return account_user() or request_ip(request, bool(security().get('trust_proxy')))


    def is_admin_email(email):
        """Whether this address is on the administrator list.

        Unlike ``is_admin_account`` this never looks at the current request, so it
        can be used to protect a *target* address from being banned or demoted.
        """
        return bool(email) and email.strip().lower() in admin_emails()

    def is_admin_account(email):
        """Whether the named account is an administrator account.

        Admin rights come only from the local account store: the `init`
        administrator, or a `users` record whose role is 'admin'.
        """
        return account_role(email) == 'admin'

    def _merged_document_target(document_id):
        """The target of an explicit document merge, or None.

        A merged document keeps its row and original ID, but reads are served
        from the canonical target so old links and comment APIs stay usable.
        """
        if not document_id:
            return None
        with database(db_path) as db:
            row = db.execute(
                'SELECT archived_at, archive_reason FROM documents WHERE id = ?',
                (document_id,),
            ).fetchone()
        if row is None or not row['archived_at']:
            return None
        reason = (row['archive_reason'] or '').strip()
        if not reason.startswith('merged-into:'):
            return None
        return reason.split(':', 1)[1].strip() or None

    def _document_exists(document_id, name=None):
        if not document_id:
            return False
        document_id = _merged_document_target(document_id) or document_id
        with database(db_path) as db:
            if name is None:
                row = db.execute('SELECT 1 FROM documents WHERE id = ?', (document_id,)).fetchone()
            else:
                row = db.execute(
                    'SELECT 1 FROM documents WHERE id = ? AND name = ?', (document_id, name)
                ).fetchone()
        return row is not None

    def _document_id_for_alias(alias):
        if not alias:
            return None
        with database(db_path) as db:
            row = db.execute('SELECT document_id FROM aliases WHERE alias = ?', (alias,)).fetchone()
        return row['document_id'] if row is not None else None

    def _request_document_id(endpoint):
        """Resolve the single document a read route can expose, or None."""
        args = request.view_args or {}
        if endpoint in ('alias_view', 'design_alias'):
            return _document_id_for_alias(args.get('alias') or '')
        document_id = args.get('document_id')
        name = args.get('name')
        if endpoint == 'view':
            # `/view/<document_id>/<name>` falls back to the two-segment alias.
            resolved_id = _merged_document_target(document_id) or document_id
            if resolved_id and name and _document_exists(resolved_id, name):
                return resolved_id
            return _document_id_for_alias('%s/%s' % (document_id or '', name or ''))
        if endpoint == 'raw':
            # `/<document_id>/<name>` may also be a site; only a real document counts.
            resolved_id = _merged_document_target(document_id) or document_id
            if resolved_id and name and _document_exists(resolved_id, name):
                return resolved_id
            return None
        if endpoint == 'comment_attachment':
            attachment_id = args.get('attachment_id')
            with database(db_path) as db:
                row = db.execute(
                    'SELECT document_id FROM comment_attachments WHERE id = ?',
                    (attachment_id,),
                ).fetchone()
            return row['document_id'] if row is not None else None
        if endpoint == 'site_view':
            site = args.get('site') or ''
            relative = args.get('relative') or ''
            with database(db_path) as db:
                site_row = db.execute('SELECT root FROM sites WHERE name = ?', (site,)).fetchone()
                if site_row is None:
                    return None
                resolved = os.path.realpath(os.path.join(site_row['root'], *relative.split('/')))
                doc_row = db.execute('SELECT id FROM documents WHERE path = ?', (resolved,)).fetchone()
            return doc_row['id'] if doc_row is not None else None
        if not document_id:
            return None
        resolved_id = _merged_document_target(document_id) or document_id
        if not _document_exists(resolved_id):
            return None
        return resolved_id

    def _document_label(document_id):
        with database(db_path) as db:
            row = db.execute(
                'SELECT d.name, d.lifecycle_state, d.access_mode, '
                'COALESCE((SELECT MIN(a.alias) FROM aliases a WHERE a.document_id = d.id), d.name) AS alias '
                'FROM documents d WHERE d.id = ?',
                (document_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def _deny(email, kind='auth', document_id=None):
        """Anonymous browsers go to the local login page; API clients get a
        bare status. Signed-in non-admins get a short explanation page."""
        wants_html = request.method in ('GET', 'HEAD') and 'text/html' in (request.headers.get('Accept') or '')
        if not email:
            if wants_html:
                target = base_path() + request.full_path.rstrip('?')
                return redirect(url_for('login') + '?next=' + quote(target, safe=''))
            response = make_response('Authentication required', 401)
            response.headers['Content-Type'] = 'text/plain; charset=utf-8'
            return response
        if not wants_html:
            response = make_response('Forbidden', 403)
            response.headers['Content-Type'] = 'text/plain; charset=utf-8'
            return response
        if kind == 'document':
            heading = '这份文档暂不可见'
            detail = '<p>当前登录账号：<code>%s</code></p><p>这份文档在暂存箱或归档中，只对管理员可见。</p>' % html.escape(email)
        else:
            heading = '仅管理员可访问'
            detail = '<p>当前登录账号：<code>%s</code></p><p>这个页面只对管理员开放。</p>' % html.escape(email)
        page = (
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s</title><style>'
            'body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f2f2f7;color:#1c1c1e;'
            'font:16px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}'
            '@media (prefers-color-scheme: dark){body{background:#000;color:#f5f5f7}}'
            '.card{max-width:520px;margin:24px;padding:28px 24px;border-radius:20px;background:#fff;'
            'box-shadow:0 1px 2px rgba(0,0,0,.05),0 12px 32px rgba(0,0,0,.1)}'
            '@media (prefers-color-scheme: dark){.card{background:#1c1c1e}}'
            'h1{margin:0 0 12px;font-size:22px}code{font-size:13px;word-break:break-all}'
            'p{margin:0 0 12px}'
            '</style></head><body><div class="card"><h1>%s</h1>%s</div></body></html>'
        ) % (heading, heading, detail)
        response = make_response(page, 403)
        response.headers['Content-Type'] = 'text/html; charset=utf-8'
        response.headers['Cache-Control'] = 'no-store'
        return response

    OPEN_ENDPOINTS = {'login', 'register', 'logout', 'static'}
    ADMIN_ENDPOINTS = {
        'lost_files', 'lost_api', 'staging', 'ranking_page', 'ranking_tag',
        'pin_card', 'archive_card', 'restore_card', 'days_card',
        'restore_all_staged', 'restore_document', 'access_stats_page',
        'catalog_upload', 'directory_upload', 'move_document_api',
        'renew_document', 'add_type_tag',
    }

    @app.before_request
    def require_account():
        """One rule for the whole public edition: no account, no content.

        Signed-in users can browse the catalogue, read active documents and
        comment. Staged/archived documents and every management surface are
        administrator-only.
        """
        endpoint = request.endpoint or ''
        if endpoint in OPEN_ENDPOINTS:
            return None
        user = account_user()
        if not user:
            return _deny(None, kind='auth')
        if endpoint in ADMIN_ENDPOINTS and not (is_admin_account(user) or admin_from_request()):
            return _deny(user, kind='admin')
        document_id = None
        if endpoint == 'diagram':
            with database(db_path) as db:
                row = db.execute(
                    'SELECT document_id FROM diagram_owners WHERE sha = ?',
                    ((request.view_args or {}).get('sha') or '',),
                ).fetchone()
            document_id = row['document_id'] if row else None
            if document_id is None:
                abort(404)
        elif endpoint in DOC_READ_ENDPOINTS:
            document_id = _request_document_id(endpoint)
        if document_id:
            state = document_access_state(db_path, document_id)
            if state is not None:
                if state['lifecycle_state'] != 'active' and not is_admin_account(user):
                    return _deny(user, kind='document', document_id=document_id)
                g.access_record = {'document_id': document_id, 'actor': user}
        return None

    @app.after_request
    def record_access(response):
        record = getattr(g, 'access_record', None)
        if record is not None and response.status_code < 400:
            try:
                with database(db_path) as db:
                    db.execute(
                        'INSERT INTO access_log(document_id, actor, action, created_at) '
                        'VALUES (?, ?, ?, ?)',
                        (record['document_id'], record['actor'],
                         'read' if request.method in ('GET', 'HEAD') else 'write',
                         lifecycle.now_iso()),
                    )
            except sqlite3.Error:
                app.logger.warning('access log write failed for %s', record['document_id'])
        return response

    @app.after_request
    def safety_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Permissions-Policy'] = (
            'camera=(), microphone=(), geolocation=(), payment=(), usb=()'
        )
        response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        response.headers['X-Permitted-Cross-Domain-Policies'] = 'none'
        if accounts_enabled():
            # Authorized content must never sit in a shared cache: a thumbnail
            # or diagram fetched with a token could otherwise be replayed to
            # somebody else.
            response.headers['Cache-Control'] = 'no-store'
        else:
            response.headers['Cache-Control'] = (
                'public, max-age=3600' if request.endpoint == 'thumb'
                else 'public, max-age=31536000, immutable' if request.endpoint == 'diagram'
                else 'no-store'
            )
        if request.endpoint == 'diagram':
            response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        elif request.endpoint in ('raw', 'render', 'asset', 'inline', 'archive', 'directory_file',
                                  'subrender', 'subraw', 'subinline', 'subasset') and not getattr(g, 'site_response', False):
            response.headers['Content-Security-Policy'] = sandbox_csp
        elif request.endpoint in ('site_file', 'site_short') or getattr(g, 'site_response', False):
            # A mapped site is a display surface: styles and images load, scripts
            # never run, so a site file cannot act as same-origin script against
            # the reader's session.
            response.headers['Content-Security-Policy'] = "sandbox allow-same-origin; default-src 'self' data:; script-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'"
        elif request.endpoint == 'login':
            response.headers['Content-Security-Policy'] = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
        elif request.endpoint in ('view', 'alias_view', 'design_alias', 'site_view', 'catalog', 'staging', 'directory', 'subview'):
            response.headers['Content-Security-Policy'] = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
        return response

    def document(document_id, name=None):
        seen = set()
        while True:
            with database(db_path) as db:
                row = db.execute('SELECT * FROM documents WHERE id = ?', (document_id,)).fetchone()
            if row is None or (name is not None and row['name'] != name):
                abort(404)
            if document_id in seen:
                abort(404)
            target = _merged_document_target(document_id)
            if target is None:
                return dict(row)
            seen.add(document_id)
            document_id = target

    def _nested_base_roots(doc):
        """Allowed roots for a document's nested links.

        A directory bundle may link into its own tree. A single file shares only
        what `--nested-root` explicitly allows, so a relative link can never open
        a sibling file the author did not publish. Paths are stored resolved, so
        a later symlink replacement cannot widen the boundary.
        """
        with database(db_path) as db:
            rows = db.execute('SELECT path FROM nested_roots WHERE document_id = ?', (doc['id'],)).fetchall()
        roots = [row['path'] for row in rows]
        if os.path.isdir(doc['path']):
            roots.insert(0, str(Path(doc['path']).resolve()))
        return roots

    def _resolve_subdoc(document_id, token, expected_name=None):
        """Look up a nested link and fail closed if it moved or escaped its roots."""
        doc = document(document_id)
        with database(db_path) as db:
            row = db.execute(
                'SELECT * FROM nested_links WHERE document_id = ? AND token = ?',
                (document_id, token),
            ).fetchone()
        if row is None:
            abort(404)
        target = row['path']
        if expected_name is not None and Path(target).name != expected_name:
            abort(404)
        roots = _nested_base_roots(doc)
        try:
            with open_checked(target, target):
                pass
            inside = any(os.path.commonpath([root, target]) == root for root in roots)
        except (OSError, ValueError):
            abort(404)
        if not inside:
            abort(404)
        return doc, dict(row), roots

    def _subasset_mapping(assets):
        return {
            lexical: {'token': token, 'name': name, 'path': path, 'ref_path': lexical}
            for token, lexical, path, name in assets
        }

    login_failures = {}
    login_failures_lock = threading.Lock()

    def login_locked(client_ip):
        now = time.time()
        with login_failures_lock:
            recent = [stamp for stamp in login_failures.get(client_ip, []) if now - stamp < LOGIN_WINDOW_SECONDS]
            login_failures[client_ip] = recent
            return len(recent) >= LOGIN_MAX_FAILURES

    def record_login_failure(client_ip):
        with login_failures_lock:
            login_failures.setdefault(client_ip, []).append(time.time())

    def clear_login_failures(client_ip):
        with login_failures_lock:
            login_failures.pop(client_ip, None)

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        error = ''
        next_url = request.values.get('next') or url_for('catalog')
        if not next_url.startswith('/') or next_url.startswith('//'):
            next_url = url_for('catalog')
        # Keep the post-login redirect inside the mount prefix, whatever built `next`.
        base = base_path()
        if base and next_url != base and not next_url.startswith(base + '/'):
            next_url = base + next_url
        # Browsers that send neither Origin nor Referer (both headers are
        # suppressed by the no-referrer policy this app sets) still have to be
        # able to log in, so the form carries a session-bound token.
        csrf = session.get('login_csrf') or ''
        if request.method == 'POST':
            token = request.form.get('csrf') or ''
            token_ok = bool(csrf) and secrets.compare_digest(token, csrf)
            if not (token_ok or same_origin() or same_referrer()):
                abort(403)
            user = request.form.get('user') or ''
            password = request.form.get('password') or ''
            client_ip = request_ip(request, bool(security().get('trust_proxy')))
            if login_locked(client_ip):
                app.logger.warning('login blocked ip=%s user=%s', client_ip, user)
                return make_response('Too many failed logins, try again later', 429)
            role = verify_account(security(), user, password)
            if role:
                clear_login_failures(client_ip)
                app.logger.info('login ok ip=%s user=%s role=%s', client_ip, user, role)
                session.pop('login_csrf', None)
                session.permanent = request.form.get('remember', '1') == '1'
                session['account_user'] = user
                session['account_role'] = role
                if role == 'admin':
                    session['admin_user'] = user
                    session['key_fp'] = secret_fingerprint()
                return redirect(next_url)
            record_login_failure(client_ip)
            app.logger.warning('login failed ip=%s user=%s', client_ip, user)
            error = '用户名或密码错误'
        if not csrf:
            csrf = secrets.token_urlsafe(32)
            session['login_csrf'] = csrf
        page = render_template('login.html', error=error, next=next_url, csrf=csrf)
        return page, (401 if error else 200)

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('login'))

    @app.route('/register', methods=['GET', 'POST'], endpoint='register')
    def register_page():
        """Self-registration for a regular account (role 'user').

        Administrators are never created here: the first administrator comes
        from `livefile init`, extra ones from `livefile user add --role admin`.
        Set LIVEFILE_ALLOW_REGISTRATION=off to close this page and have an
        administrator create every account instead.
        """
        error = ''
        csrf = session.get('login_csrf') or ''
        if request.method == 'POST':
            token = request.form.get('csrf') or ''
            token_ok = bool(csrf) and secrets.compare_digest(token, csrf)
            if not (token_ok or same_origin() or same_referrer()):
                abort(403)
            if not registration_enabled():
                error = '本站已关闭自助注册，请联系管理员开通账号'
            else:
                user = (request.form.get('user') or '').strip()
                password = request.form.get('password') or ''
                confirm = request.form.get('confirm') or ''
                data = security()
                taken = user == (data.get('admin') or {}).get('user') or user in (data.get('users') or {})
                if not re.fullmatch(r'[A-Za-z0-9_.\-]{3,32}', user or ''):
                    error = '用户名需 3-32 位，只能用字母、数字、点、下划线、连字符'
                elif len(password) < 8:
                    error = '密码至少 8 位'
                elif password != confirm:
                    error = '两次密码不一致'
                elif taken:
                    error = '这个用户名已被占用'
                else:
                    set_user_password(data, user, password, role='user')
                    save_security(data)
                    app.logger.info('registered account user=%s', user)
                    session.pop('login_csrf', None)
                    return redirect(url_for('login'))
        if not csrf:
            csrf = secrets.token_urlsafe(32)
            session['login_csrf'] = csrf
        page = render_template('register.html', error=error, csrf=csrf,
                               registration_enabled=registration_enabled())
        return page, (400 if error else 200)

    @app.get('/')
    def catalog():
        sort = request.args.get('sort', 'score')
        if sort not in ('score', 'time', 'name', 'status', 'size'):
            sort = 'score'
        type_filter = request.args.get('type') or None
        if type_filter not in document_types.TYPES:
            type_filter = None
        tag_filter = request.args.get('tag') or None
        with database(db_path) as db:
            lifecycle.archive_expired(db)
            scores = ranking.snapshot(db)
            rows = db.execute('SELECT a.*, d.path, d.name AS filename, '
                              'd.registered_at, d.last_opened_at, d.expiry_days, d.archived_at, '
                              'd.type, d.lifecycle_state, d.doc_type, d.open_count, '
                              '(SELECT COUNT(*) FROM comments c WHERE c.document_id = a.document_id AND c.deleted_at IS NULL) AS comments '
                              'FROM aliases a JOIN documents d ON d.id = a.document_id '
                              'WHERE d.archived_at IS NULL '
                              'AND (? IS NULL OR d.type = ?) '
                              'AND (? IS NULL OR EXISTS ('
                              '  SELECT 1 FROM document_tags dt WHERE dt.document_id = d.id AND dt.name = ?)) '
                              'ORDER BY a.project, a.category, a.title',
                              (type_filter, type_filter, tag_filter, tag_filter)).fetchall()
            aliases = []
            # A document reachable through several aliases is one entry in the portal,
            # listed under the shortest alias, so the page never shows the same file twice.
            seen = {}
            for row in sorted(rows, key=lambda item: len(item['alias'])):
                if row['document_id'] in seen:
                    continue
                item = dict(row)
                item.update(document_meta(item['path'], item['filename']))
                seen[row['document_id']] = item
                aliases.append(item)
            aliases.sort(key=lambda item: (item['project'], item['category'], item['title']))
            for item in aliases:
                item['is_directory'] = os.path.isdir(item['path'])
            upload_targets = [
                {'id': row['id'], 'title': row['name']}
                for row in db.execute(
                    'SELECT id, name, path FROM documents WHERE archived_at IS NULL ORDER BY name'
                )
                if os.path.isdir(row['path'])
            ]
            tags_by_document = {}
            for row in db.execute('SELECT document_id, tag_key, name, kind FROM document_tags ORDER BY kind, name'):
                tags_by_document.setdefault(row['document_id'], []).append(dict(row))
            previews_ready = previews.available_map(db)
            for item in aliases:
                item['tags'] = [
                    tag for tag in tags_by_document.get(item['document_id'], [])
                    if tag['name'] not in (item['project'], item['category'])
                ]
                item['preview'] = (
                    url_for('thumb', document_id=item['document_id'])
                    if previews_ready.get(item['document_id']) else None
                )
                item['remaining_days'] = lifecycle.remaining_days(item)
                score = scores['docs'].get(item['document_id'], {})
                item['rank_score'] = score.get('score', 0.0)
                item['last_ts'] = score.get('last_ts', 0.0)
                item['open_count'] = item.get('open_count') or 0
                flags = ranking.quality_signals(
                    item['path'], item['filename'], item.get('summary'), item.get('size'))
                item['quality_flags'] = flags
                item['quality_penalty'] = ranking.quality_penalty(flags)
                item['display_score'] = round(item['rank_score'] - item['quality_penalty'], 2)
                item['pinned'] = False
                item['type_label'] = document_types.spec(item['type']).label
                text = None
                if item['type'] in ('requirement', 'document'):
                    try:
                        text = Path(item['path']).read_text(encoding='utf-8', errors='replace')
                    except OSError:
                        text = None
                item.update(document_types.status_info(item, text))
            pins = {
                (row['project'], row['category']): row['document_id']
                for row in db.execute('SELECT project, category, document_id FROM document_pins')
            }
            for item in aliases:
                item['pinned'] = pins.get((item['project'], item['category'])) == item['document_id']
            sites = [dict(row) for row in db.execute(
                'SELECT name,title,entry FROM sites WHERE missing_since IS NULL ORDER BY title')]
            archived_count = db.execute(
                'SELECT COUNT(*) FROM documents WHERE archived_at IS NOT NULL'
            ).fetchone()[0]
            lost_count = db.execute(
                "SELECT COUNT(*) FROM documents "
                "WHERE source_missing_since IS NOT NULL OR archive_reason='source-missing'"
            ).fetchone()[0]
            type_counts = {
                row['type']: row['n']
                for row in db.execute(
                    'SELECT type, COUNT(*) AS n FROM documents WHERE archived_at IS NULL GROUP BY type'
                )
            }
            staged_counts = {
                row['type']: row['n']
                for row in db.execute(
                    'SELECT type, COUNT(*) AS n FROM documents WHERE archived_at IS NOT NULL GROUP BY type'
                )
            }
        groups = {}
        if type_filter:
            for item in aliases:
                tag_names = [tag['name'] for tag in item['tags'] if tag['name'] not in ('未分类', 'uncategorized')]
                tag = tag_names[0] if tag_names else (item['project'] or '未分类')
                item['group_key'] = tag
                groups.setdefault(tag, {}).setdefault(tag, []).append(item)
        else:
            for item in aliases:
                item['group_key'] = item['project']
                groups.setdefault(item['project'], {}).setdefault(item['category'], []).append(item)

        def category_key(project, category):
            items = groups[project][category]
            base = scores['categories'].get((project, category), {})
            tag_key = None
            for kind, key in tagging.match_tag(category):
                if kind in (tagging.TOPIC, tagging.TYPE):
                    tag_key = key
                    break
            tag_stat = scores['topics'].get(tag_key, {}) if tag_key else {}
            score = base.get('score')
            if score is None:
                score = sum(item['rank_score'] for item in items)
            last_ts = base.get('last_ts')
            if last_ts is None:
                last_ts = max((item['last_ts'] for item in items), default=0.0)
            return ranking.order_key({
                'name': category,
                'score': score + (tag_stat.get('boost') or 0),
                'last_ts': last_ts,
                'pinned': tag_stat.get('pinned') or 0,
            }, sort, category)

        def item_key(item):
            if sort == 'status':
                return (0 if item['pinned'] else 1, item.get('status_order', 999),
                        item.get('priority') or 'P9', item['title'])
            if sort == 'size':
                return (0 if item['pinned'] else 1, -(item.get('size') or 0), item['title'])
            return (0 if item['pinned'] else 1, ranking.doc_key({
                'name': item['title'],
                'score': item['display_score'],
                'last_ts': item['last_ts'],
            }, sort, item['title']))

        def uncategorized_last(name):
            # "未分类" is a fallback bucket, so it always trails the real topics.
            return 1 if str(name).strip().lower() in ('未分类', 'uncategorized') else 0

        ordered = {}
        for project in sorted(
            groups,
            key=lambda name: (uncategorized_last(name), ranking.order_key(
                scores['projects'].get(ranking.project_key(name), {}), sort, name,
            )),
        ):
            ordered[project] = {}
            for category in sorted(
                groups[project],
                key=lambda value: (uncategorized_last(value), category_key(project, value)),
            ):
                ordered[project][category] = sorted(groups[project][category], key=item_key)
        groups = ordered

        # A topic with dozens of working files would bury the documents worth
        # reading, so the portal shows the best CATALOG_CAP per topic and keeps
        # the rest one click away.
        show_all = request.args.get('all') == '1'
        view_mode = request.args.get('view') or 'card'
        if view_mode not in ('card', 'list'):
            view_mode = 'card'
        for categories in groups.values():
            for items in categories.values():
                for index, item in enumerate(items):
                    item['capped'] = (not show_all) and index >= CATALOG_CAP

        css_path = Path(__file__).resolve().parent / 'static' / 'catalog.css'
        css_version = int(css_path.stat().st_mtime_ns) if css_path.is_file() else 0
        type_tabs = [
            {'key': key, 'label': spec.label, 'count': type_counts.get(key, 0),
             'staged': staged_counts.get(key, 0)}
            for key, spec in document_types.TYPES.items()
        ]
        current_type_label = document_types.spec(type_filter).label if type_filter else '全部'
        return render_template('catalog.html', aliases=aliases, groups=groups, sites=sites,
                               css_version=css_version, archived_count=archived_count,
                               lost_count=lost_count, sort=sort,
                               view=view_mode, show_all=show_all, cap=CATALOG_CAP,
                               type_tabs=type_tabs, current_type=type_filter,
                               current_type_label=current_type_label, tag_filter=tag_filter,
                               staged_counts=staged_counts, upload_targets=upload_targets,
                               updated=max((item['updated'] for item in aliases if item['updated']), default=None))

    @app.get('/lost')
    def lost_files():
        """Dedicated lost-and-found page for documents whose source is gone."""
        with database(db_path) as db:
            # Mark newly missing sources now; the grace period still decides
            # when a document moves from "missing" to the staged box.
            lifecycle.sweep_missing(db)
            items = lifecycle.lost_documents(db)
        counts = {
            'total': len(items),
            'missing': sum(1 for item in items if item['state'] == 'missing'),
            'staged': sum(1 for item in items if item['state'] == 'staged'),
            'restorable': sum(1 for item in items if item['can_restore']),
        }
        css_path = Path(__file__).resolve().parent / 'static' / 'lost.css'
        css_version = int(css_path.stat().st_mtime_ns) if css_path.is_file() else 0
        return render_template(
            'lost.html', items=items, counts=counts, css_version=css_version,
            grace_hours=lifecycle.MISSING_GRACE_HOURS,
            updated=max((item['missing_since'] for item in items if item['missing_since']), default=None),
        )

    @app.get('/api/lost')
    def lost_api():
        """Agent-friendly lost-file inventory with original paths and names."""
        with database(db_path) as db:
            if request.args.get('refresh') == '1':
                lifecycle.sweep_missing(db)
            items = lifecycle.lost_documents(db)
        return jsonify({
            'generated_at': lifecycle.now_iso(),
            'count': len(items),
            'documents': items,
            'agent_hint': 'Search search_root for search_name; restore through the lost page after the file returns.',
        })

    @app.get('/staging')
    def staging():
        sort = request.args.get('sort', 'time')
        if sort not in ('time', 'name'):
            sort = 'time'
        type_filter = request.args.get('type') or None
        if type_filter not in document_types.TYPES:
            type_filter = None
        with database(db_path) as db:
            lifecycle.archive_expired(db)
            rows = db.execute('SELECT a.*, d.path, d.name AS filename, '
                              'd.registered_at, d.last_opened_at, d.expiry_days, '
                              'd.archived_at, d.archive_reason, d.type, d.lifecycle_state, d.doc_type, '
                              '(SELECT COUNT(*) FROM comments c WHERE c.document_id = a.document_id AND c.deleted_at IS NULL) AS comments '
                              'FROM aliases a JOIN documents d ON d.id = a.document_id '
                              'WHERE d.archived_at IS NOT NULL '
                              'AND (? IS NULL OR d.type = ?) '
                              'ORDER BY a.project, a.category, a.title',
                              (type_filter, type_filter)).fetchall()
            aliases = []
            seen = {}
            for row in sorted(rows, key=lambda item: len(item['alias'])):
                if row['document_id'] in seen:
                    continue
                item = dict(row)
                item.update(document_meta(item['path'], item['filename']))
                seen[row['document_id']] = item
                aliases.append(item)
            aliases.sort(key=lambda item: (item['project'], item['category'], item['title']))
            tags_by_document = {}
            for row in db.execute('SELECT document_id, tag_key, name, kind FROM document_tags ORDER BY kind, name'):
                tags_by_document.setdefault(row['document_id'], []).append(dict(row))
            previews_ready = previews.available_map(db)
            for item in aliases:
                item['tags'] = [
                    tag for tag in tags_by_document.get(item['document_id'], [])
                    if tag['name'] not in (item['project'], item['category'])
                ]
                item['preview'] = (
                    url_for('thumb', document_id=item['document_id'])
                    if previews_ready.get(item['document_id']) else None
                )
                item['type_label'] = document_types.spec(item['type']).label
                text = None
                if item['type'] in ('requirement', 'document'):
                    try:
                        text = Path(item['path']).read_text(encoding='utf-8', errors='replace')
                    except OSError:
                        text = None
                item.update(document_types.status_info(item, text))
        groups = {}
        if type_filter:
            for item in aliases:
                tag_names = [tag['name'] for tag in item['tags'] if tag['name'] not in ('未分类', 'uncategorized')]
                tag = tag_names[0] if tag_names else (item['project'] or '未分类')
                item['group_key'] = tag
                groups.setdefault(tag, {}).setdefault(tag, []).append(item)
        else:
            for item in aliases:
                item['group_key'] = item['project']
                groups.setdefault(item['project'], {}).setdefault(item['category'], []).append(item)

        def stamp(item):
            parsed = lifecycle.parse_ts(item.get('archived_at'))
            return parsed.timestamp() if parsed else 0.0

        def newest(items):
            return max((stamp(item) for item in items), default=0.0)

        def project_order(name):
            items = [item for category in groups[name].values() for item in category]
            return (-newest(items), name.casefold()) if sort == 'time' else (name.casefold(),)

        def category_order(project, category):
            return ((-newest(groups[project][category]), category.casefold())
                    if sort == 'time' else (category.casefold(),))

        def item_order(item):
            return ((-stamp(item), item['title'].casefold())
                    if sort == 'time' else (item['title'].casefold(),))

        ordered = {}
        for project in sorted(groups, key=project_order):
            ordered[project] = {}
            for category in sorted(groups[project], key=lambda value: category_order(project, value)):
                ordered[project][category] = sorted(groups[project][category], key=item_order)
        groups = ordered

        css_path = Path(__file__).resolve().parent / 'static' / 'catalog.css'
        css_version = int(css_path.stat().st_mtime_ns) if css_path.is_file() else 0
        with database(db_path) as db:
            staged_counts = {
                row['type']: row['n']
                for row in db.execute(
                    'SELECT type, COUNT(*) AS n FROM documents WHERE archived_at IS NOT NULL GROUP BY type'
                )
            }
        type_tabs = [
            {'key': key, 'label': spec.label, 'staged': staged_counts.get(key, 0)}
            for key, spec in document_types.TYPES.items()
        ]
        current_type_label = document_types.spec(type_filter).label if type_filter else '全部'
        return render_template('staging.html', aliases=aliases, groups=groups, sort=sort,
                               css_version=css_version, archived_count=sum(staged_counts.values()),
                               filtered_count=len(aliases), type_tabs=type_tabs,
                               current_type=type_filter, current_type_label=current_type_label,
                               updated=max((item['archived_at'] for item in aliases if item['archived_at']), default=None))

    @app.get('/ranking')
    def ranking_page():
        sort = request.args.get('sort', 'score')
        if sort not in ('score', 'time', 'name'):
            sort = 'score'
        with database(db_path) as db:
            snap = ranking.snapshot(db)
            counts = lifecycle.counts(db)
        projects = sorted(snap['projects'].values(), key=lambda stat: ranking.order_key(stat, sort))
        topics = sorted(snap['topics'].values(), key=lambda stat: ranking.order_key(stat, sort))
        css_path = Path(__file__).resolve().parent / 'static' / 'catalog.css'
        css_version = int(css_path.stat().st_mtime_ns) if css_path.is_file() else 0
        return render_template('ranking.html', projects=projects, topics=topics,
                               weights=snap['weights'], weights_path=snap['weights_path'],
                               counts=counts, sort=sort, css_version=css_version)

    @app.get('/ranking/tag/<tag_key>')
    def ranking_tag(tag_key):
        sort = request.args.get('sort', 'score')
        if sort not in ('score', 'time', 'name'):
            sort = 'score'
        with database(db_path) as db:
            snap = ranking.snapshot(db)
            tag = snap['projects'].get(tag_key) or snap['topics'].get(tag_key)
            if not tag:
                abort(404)
            rows = db.execute(
                'SELECT d.id, d.name, d.registered_at, d.last_opened_at, d.expiry_days, '
                'a.title, a.alias, a.category, a.project '
                'FROM documents d LEFT JOIN aliases a ON a.document_id=d.id '
                'WHERE d.archived_at IS NULL ORDER BY LENGTH(a.alias)'
            ).fetchall()
            documents = {}
            for row in rows:
                documents.setdefault(row['id'], dict(row))
            items = []
            for document_id in tag['doc_ids']:
                row = documents.get(document_id)
                if not row:
                    continue
                score = snap['docs'].get(document_id, {})
                items.append({
                    **row,
                    'title': row['title'] or row['name'],
                    'comments': score.get('comments', 0),
                    'opens': score.get('opens', 0),
                    'last_activity': score.get('last_activity'),
                    'last_ts': score.get('last_ts', 0.0),
                    'score': score.get('score', 0.0),
                    'remaining_days': lifecycle.remaining_days(row),
                })
            items.sort(key=lambda item: ranking.doc_key(item, sort, item['title']))
        css_path = Path(__file__).resolve().parent / 'static' / 'catalog.css'
        css_version = int(css_path.stat().st_mtime_ns) if css_path.is_file() else 0
        return render_template('ranking_tag.html', tag=tag, items=items, sort=sort,
                               weights=snap['weights'], weights_path=snap['weights_path'],
                               css_version=css_version)

    def check_card_origin():
        # JSON writes are only accepted from the same origin. Do not allow a
        # missing Origin here: a plain curl on the LAN must not mutate cards.
        if not same_origin():
            abort(403)

    @app.post('/api/cards/<document_id>/pin')
    def pin_card(document_id):
        check_card_origin()
        payload = request.get_json(silent=True) or {}
        project = str(payload.get('project') or '').strip()
        category = str(payload.get('category') or '').strip()
        pinned = bool(payload.get('pinned', True))
        with database(db_path) as db:
            if not db.execute('SELECT 1 FROM documents WHERE id=?', (document_id,)).fetchone():
                abort(404)
            if not project or not category:
                abort(400)
            if not db.execute(
                'SELECT 1 FROM aliases WHERE document_id=? AND project=? AND category=?',
                (document_id, project, category),
            ).fetchone():
                abort(400)
            if pinned:
                db.execute(
                    'DELETE FROM document_pins WHERE project=? AND category=?',
                    (project, category),
                )
                db.execute(
                    'INSERT INTO document_pins(project,category,document_id,pinned_at) VALUES(?,?,?,?)',
                    (project, category, document_id, lifecycle.now_iso()),
                )
            else:
                db.execute(
                    'DELETE FROM document_pins WHERE project=? AND category=? AND document_id=?',
                    (project, category, document_id),
                )
        return jsonify({'ok': True, 'pinned': pinned})

    @app.post('/api/cards/<document_id>/archive')
    def archive_card(document_id):
        check_card_origin()
        with database(db_path) as db:
            if not db.execute('SELECT 1 FROM documents WHERE id=?', (document_id,)).fetchone():
                abort(404)
            lifecycle.archive(db, document_id, 'manual')
        return jsonify({'ok': True})

    @app.post('/api/cards/<document_id>/restore')
    def restore_card(document_id):
        check_card_origin()
        with database(db_path) as db:
            if not db.execute('SELECT 1 FROM documents WHERE id=?', (document_id,)).fetchone():
                abort(404)
            lifecycle.restore(db, document_id)
        return jsonify({'ok': True})

    @app.post('/api/cards/<document_id>/days')
    def days_card(document_id):
        check_card_origin()
        payload = request.get_json(silent=True) or {}
        try:
            days = int(payload.get('days'))
        except (TypeError, ValueError):
            abort(400)
        with database(db_path) as db:
            if not db.execute('SELECT 1 FROM documents WHERE id=?', (document_id,)).fetchone():
                abort(404)
            try:
                lifecycle.set_days(db, document_id, days)
            except ValueError as exc:
                abort(400, str(exc))
        return jsonify({'ok': True, 'days': days})

    @app.post('/staging/restore-all')
    def restore_all_staged():
        if not (same_origin() or same_referrer()):
            abort(403)
        with database(db_path) as db:
            lifecycle.restore_all(db)
        return redirect(url_for('staging'))

    @app.post('/staging/<document_id>/restore')
    def restore_document(document_id):
        if not (same_origin() or same_referrer()):
            abort(403)
        with database(db_path) as db:
            if not lifecycle.restore(db, document_id):
                abort(404)
        return redirect(url_for('catalog'))

    @app.get('/thumb/<document_id>')
    def thumb(document_id):
        with database(db_path) as db:
            row = db.execute(
                'SELECT p.image_path, p.source_mtime_ns, p.source_size, d.path '
                'FROM previews p JOIN documents d ON d.id=p.document_id '
                'WHERE p.document_id=? AND p.status="ready"',
                (document_id,),
            ).fetchone()
            if not row or not row['image_path']:
                abort(404)
            try:
                stat = Path(row['path']).stat()
            except OSError:
                abort(404)
            if stat.st_mtime_ns != row['source_mtime_ns'] or stat.st_size != row['source_size']:
                abort(404)
            image = Path(row['image_path'])
        if not image.is_file():
            abort(404)
        return send_file(str(image), mimetype='image/png', max_age=3600)

    @app.get('/view/<path:alias>')
    def alias_view(alias):
        with database(db_path) as db:
            row = db.execute('SELECT d.id,d.name FROM aliases a JOIN documents d ON d.id=a.document_id WHERE a.alias=?', (alias,)).fetchone()
        if not row:
            abort(404)
        return view(row['id'], row['name'])

    @app.get('/design/<path:alias>')
    def design_alias(alias):
        return alias_view(alias)

    @app.get('/sites/<site>/<path:relative>')
    def site_file(site, relative):
        g.site_response = True
        with database(db_path) as db:
            row = db.execute('SELECT root,manifest FROM sites WHERE name=?', (site,)).fetchone()
        if not row:
            abort(404)
        parts = relative.split('/')
        if any(not part or part in ('.', '..') or part.startswith('.') for part in parts):
            abort(404)
        if Path(relative).suffix.lower() not in SITE_EXTS:
            abort(404)
        root = row['root']
        if row['manifest']:
            try:
                uri = 'file:' + quote(row['manifest'], safe='/') + '?mode=ro'
                with sqlite3.connect(uri, uri=True) as manifest:
                    if not manifest.execute('SELECT 1 FROM files WHERE relative=?', (relative,)).fetchone():
                        abort(404)
            except sqlite3.Error:
                abort(404)
        lexical = os.path.join(root, *parts)
        try:
            resolved = os.path.realpath(lexical)
            if os.path.commonpath([root, resolved]) != root:
                abort(404)
            fp = open_checked(lexical, resolved)
        except (OSError, ValueError):
            abort(404)
        mimetype = mimetypes.guess_type(relative)[0] or 'application/octet-stream'
        if Path(relative).suffix.lower() == '.md':
            mimetype = 'text/plain'
        # A file inside a site root can also be a registered document. Restricted
        # and staged documents keep their own rules instead of being readable
        # just because the site root is mapped.
        if accounts_enabled():
            # The file itself, or any directory bundle above it, may be a
            # registered document with its own rules. The strictest owner wins.
            owners = []
            with database(db_path) as db:
                probe = resolved
                while probe and probe != '/':
                    row = db.execute('SELECT id FROM documents WHERE path = ?', (probe,)).fetchone()
                    if row:
                        owners.append(row['id'])
                    parent = os.path.dirname(probe)
                    if parent == probe:
                        break
                    probe = parent
            email = account_user()
            for owner_id in owners:
                state = document_access_state(db_path, owner_id)
                if state is None:
                    continue
                if state['lifecycle_state'] != 'active':
                    if not is_admin_account(email):
                        abort(403)
        return send_file(fp, mimetype=mimetype, conditional=False)

    @app.get('/site-view/<site>/<path:relative>')
    def site_view(site, relative):
        with database(db_path) as db:
            site_row = db.execute('SELECT root FROM sites WHERE name=?', (site,)).fetchone()
            if not site_row:
                abort(404)
            parts = relative.split('/')
            if any(not part or part in ('.', '..') or part.startswith('.') for part in parts):
                abort(404)
            resolved = os.path.realpath(os.path.join(site_row['root'], *parts))
            if os.path.commonpath([site_row['root'], resolved]) != site_row['root']:
                abort(404)
            doc = db.execute('SELECT id,name FROM documents WHERE path=?', (resolved,)).fetchone()
        if not doc:
            abort(404)
        return view(doc['id'], doc['name'], original_url=url_for('site_file', site=site, relative=relative))

    @app.get('/sites/<site>/')
    @app.get('/<site>/')
    def site_index(site):
        with database(db_path) as db:
            row = db.execute('SELECT entry FROM sites WHERE name=?', (site,)).fetchone()
        if not row:
            abort(404)
        return redirect(url_for('site_file', site=site, relative=row['entry']), code=302)

    @app.get('/<site>/<path:relative>')
    def site_short(site, relative):
        return site_file(site, relative)

    @app.get('/<document_id>/<name>')
    def raw(document_id, name):
        with database(db_path) as db:
            is_site = db.execute('SELECT 1 FROM sites WHERE name=?', (document_id,)).fetchone()
        if is_site:
            return site_file(document_id, name)
        doc = document(document_id, name)
        try:
            fp = open_checked(doc['path'], doc['path'])
        except OSError:
            abort(404)
        header_name = ''.join(ch if ord(ch) >= 32 and ord(ch) != 127 else '_' for ch in doc['name'])
        return send_file(fp, as_attachment=True, download_name=header_name, mimetype=mimetypes.guess_type(doc['name'])[0] or 'application/octet-stream', conditional=False)

    @app.get('/render/<document_id>/<name>')
    @heavy_endpoint
    def render(document_id, name):
        doc = document(document_id, name)
        ext = Path(name).suffix.lower()
        is_issue = doc.get('doc_type') == 'issue' and ext in ('.md', '.markdown')
        code_preview = ext in TEXT_EXTS and not is_issue
        try:
            if code_preview:
                try:
                    data = read_checked(doc['path'], doc['path'], CODE_PREVIEW_LIMIT)
                except ValueError:
                    return make_response((download_prompt_html(doc['name']), 200, {'Content-Type': 'text/html; charset=utf-8'}))
            else:
                data = read_checked(doc['path'], doc['path'])
            with database(db_path) as db:
                mapping = asset_mapping(db, document_id)
            nested_resolver = build_nested_resolver(
                db_path, document_id, _nested_base_roots(doc),
                exclude_path=str(Path(doc['path']).resolve()),
            )
            if is_issue:
                decoded = data.decode('utf-8', errors='replace')
                text = issue.render_issue(decoded)
                doc_hash = issue.definition_hash_text(decoded)
            else:
                text = html_for(data, ext, render_diagrams=True)
                doc_hash = hashlib.sha256(data).hexdigest()
            review_mode = request.args.get('mode') == 'review'
            result = rewrite_html(text, os.path.dirname(doc['path']), mapping, document_id,
                                  doc_hash, review_mode, code_preview, issue_mode=is_issue,
                                  nested_resolver=nested_resolver)
            record_diagram_owners(db_path, document_id, result)
        except OSError:
            abort(404)
        except ValueError:
            abort(413)
        return make_response((result, 200, {'Content-Type': 'text/html; charset=utf-8'}))

    @app.get('/inline/<document_id>/<name>')
    def inline(document_id, name):
        doc = document(document_id, name)
        if Path(name).suffix.lower() != '.pdf':
            abort(404)
        try:
            fp = open_checked(doc['path'], doc['path'])
        except OSError:
            abort(404)
        return send_file(fp, mimetype='application/pdf', conditional=False)

    @app.get('/media/<document_id>/<name>')
    def media(document_id, name):
        doc = document(document_id, name)
        ext = Path(name).suffix.lower()
        if ext not in VIDEO_EXTS:
            abort(404)
        try:
            with open_checked(doc['path'], doc['path']):
                pass
        except OSError:
            abort(404)
        # A path (not a file object) is required for conditional/Range handling,
        # so the browser can seek without downloading the whole video.
        response = send_file(doc['path'], mimetype=VIDEO_MIME[ext], conditional=True)
        response.headers['Accept-Ranges'] = 'bytes'
        return response

    @app.get('/archive/<document_id>/<name>')
    @heavy_endpoint
    def archive(document_id, name):
        doc = document(document_id, name)
        if Path(name).suffix.lower() not in ARCHIVE_EXTS:
            abort(404)
        try:
            with open_checked(doc['path'], doc['path']):
                pass
        except OSError:
            abort(404)
        listing = list_archive(doc['path'])
        return render_template('archive.html', doc=doc, listing=listing, human_size=human_size,
                               raw_url=url_for('raw', document_id=document_id, name=name))

    @app.get('/sidecar/<document_id>/<name>')
    def sidecar(document_id, name):
        doc = document(document_id, name)
        if Path(name).suffix.lower() not in PPT_EXTS:
            abort(404)
        candidate = pdf_sidecar(doc['path'])
        if not candidate:
            abort(404)
        try:
            with open_checked(candidate, candidate):
                pass
        except OSError:
            abort(404)
        return send_file(candidate, mimetype='application/pdf', conditional=True)

    def _safe_upload_name(raw):
        name = (raw or '').replace('\\', '/').split('/')[-1]
        name = ''.join(ch for ch in name if ord(ch) >= 32 and ch != '\x7f')
        name = name.strip().strip('.')
        if not name:
            name = 'upload'
        if len(name) > 180:
            stem, dot, ext = name.rpartition('.')
            name = (stem[:170] + dot + ext) if dot else name[:180]
        return name

    def _alias_safe(value):
        value = re.sub(r'[^A-Za-z0-9_.-]+', '-', value or '')
        value = re.sub(r'-{2,}', '-', value).strip('-')
        return value or 'file'

    def _unique_target(directory, name):
        target = directory / name
        if not target.exists():
            return target
        stem, suffix = os.path.splitext(name)
        for index in range(2, 1000):
            candidate = directory / ('%s-%d%s' % (stem, index, suffix))
            if not candidate.exists():
                return candidate
        raise ValueError('too many files with the same name')

    @app.post('/catalog-upload')
    def catalog_upload():
        """Upload new files as Livefile documents (the catalog 'new document' path)."""
        if not (same_origin() or same_referrer()):
            abort(403)
        uploads = [item for item in request.files.getlist('files') if item and item.filename]
        if not uploads:
            abort(400, 'no files')
        root = Path(os.environ.get(
            'LIVEFILE_UPLOAD_DIR', str(Path.home() / 'livefile' / 'uploads')
        )).expanduser()
        target_dir = root / datetime.now(timezone.utc).strftime('%Y-%m')
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            abort(500, 'cannot create upload directory')
        saved, errors = [], []
        for upload in uploads:
            name = _safe_upload_name(upload.filename)
            target = None
            try:
                target = _unique_target(target_dir, name)
                size = 0
                with open(target, 'xb') as handle:
                    while True:
                        chunk = upload.stream.read(DIRECTORY_UPLOAD_CHUNK)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > DIRECTORY_UPLOAD_LIMIT:
                            raise ValueError('file exceeds %d bytes' % DIRECTORY_UPLOAD_LIMIT)
                        handle.write(chunk)
                safe_stem = _alias_safe(target.stem)
                alias = 'uploads/%s/%s%s' % (target.parent.name, safe_stem, target.suffix.lower())
                type_key = document_types.infer_type(target)
                attempt = 2
                while True:
                    try:
                        item = register(
                            db_path, target,
                            catalog_entry=(alias, target.stem, '上传', 'Files'),
                            type_key=type_key,
                        )
                        break
                    except ValueError as exc:
                        if 'already assigned' in str(exc) and attempt < 50:
                            alias = 'uploads/%s/%s-%d%s' % (
                                target.parent.name, safe_stem, attempt, target.suffix.lower())
                            attempt += 1
                            continue
                        raise
                app.logger.info(
                    'upload: file=%r alias=%r type=%s size=%d remote=%s',
                    upload.filename, alias, type_key, size, request.remote_addr,
                )
                saved.append({
                    'id': item['id'],
                    'name': target.name,
                    'alias': alias,
                    'type': type_key,
                    'size': size,
                    'url': url_for('alias_view', alias=alias),
                })
            except Exception as exc:  # noqa: BLE001 - surface per-file failures
                errors.append({'name': name, 'error': str(exc)})
                if target is not None:
                    try:
                        target.unlink()
                    except OSError:
                        pass
        if not saved:
            status = 413 if any('exceeds' in item['error'] for item in errors) else 400
            return jsonify({'saved': [], 'errors': errors}), status
        return jsonify({'saved': saved, 'errors': errors})

    @app.post('/directory-upload/<document_id>')
    def directory_upload(document_id):
        if not (same_origin() or same_referrer()):
            abort(403)
        doc = document(document_id)
        root = Path(doc['path']).resolve()
        if not root.is_dir():
            abort(404)
        subdir = (request.form.get('subdir') or '').strip().strip('/')
        target_dir = root
        if subdir:
            parts = Path(subdir).parts
            if any(part in ('..', '') for part in parts):
                abort(400, 'invalid subdir')
            target_dir = (root / subdir).resolve()
            if os.path.commonpath([str(root), str(target_dir)]) != str(root):
                abort(400, 'invalid subdir')
        uploads = [item for item in request.files.getlist('files') if item and item.filename]
        if not uploads:
            abort(400, 'no files')
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            abort(500, 'cannot create target directory')
        saved, errors = [], []
        for upload in uploads:
            name = _safe_upload_name(upload.filename)
            target = None
            try:
                target = _unique_target(target_dir, name)
                size = 0
                with open(target, 'xb') as handle:
                    while True:
                        chunk = upload.stream.read(DIRECTORY_UPLOAD_CHUNK)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > DIRECTORY_UPLOAD_LIMIT:
                            raise ValueError('file exceeds %d bytes' % DIRECTORY_UPLOAD_LIMIT)
                        handle.write(chunk)
                saved.append({
                    'path': target.relative_to(root).as_posix(),
                    'name': target.name,
                    'size': size,
                })
            except Exception as exc:  # noqa: BLE001 - surface per-file failures
                errors.append({'name': name, 'error': str(exc)})
                if target is not None:
                    try:
                        target.unlink()
                    except OSError:
                        pass
        if not saved:
            status = 413 if any('exceeds' in item['error'] for item in errors) else 400
            return jsonify({'saved': [], 'errors': errors}), status
        return jsonify({'saved': saved, 'errors': errors})

    @app.get('/directory/<document_id>/<name>')
    @heavy_endpoint
    def directory(document_id, name):
        doc = document(document_id, name)
        root = Path(doc['path'])
        if not root.is_dir():
            abort(404)
        entries = []
        try:
            for path in sorted(root.rglob('*')):
                if len(entries) >= 500:
                    break
                if not path.is_file():
                    continue
                info = path.stat()
                entries.append({
                    'path': path.relative_to(root).as_posix(),
                    'name': path.name,
                    'size': info.st_size,
                    'mtime': datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec='seconds'),
                    'ext': path.suffix.lower().lstrip('.'),
                })
        except OSError:
            abort(404)
        can_write = is_admin_account(account_user())
        css_version = static_version('directory.css')
        return render_template('directory.html', doc=doc, entries=entries,
                               human_size=human_size, can_write=can_write,
                               catalog_accessible=can_write or not accounts_enabled(),
                               css_version=css_version)

    @app.get('/directory-file/<document_id>/<path:relative>')
    def directory_file(document_id, relative):
        doc = document(document_id)
        root = Path(doc['path']).resolve()
        if not root.is_dir():
            abort(404)
        target = (root / relative).resolve()
        if os.path.commonpath([str(root), str(target)]) != str(root) or not target.is_file():
            abort(404)
        return send_file(target, mimetype=mimetypes.guess_type(target.name)[0] or 'application/octet-stream', conditional=True)

    @app.get('/view/<document_id>/<name>')
    def view(document_id, name, original_url=None):
        with database(db_path) as db:
            matching = db.execute('SELECT 1 FROM documents WHERE id=? AND name=?', (document_id, name)).fetchone()
        if not matching:
            return alias_view(document_id + '/' + name)
        doc = document(document_id, name)
        is_directory = Path(doc['path']).is_dir() or doc.get('view_mode') == 'directory'
        if not is_directory:
            try:
                with open_checked(doc['path'], doc['path']):
                    pass
            except OSError:
                abort(404)
        with database(db_path) as db:
            lifecycle.touch(db, document_id)
        ext = Path(name).suffix.lower()
        requested_mode = request.args.get('mode')
        view_mode = requested_mode if requested_mode in ('review', 'native') else (doc.get('view_mode') or 'native')
        preview_note = None
        issue_items = []
        issue_catalog = []
        issue_background = ''
        if is_directory:
            preview_kind = 'directory'
            preview_url = url_for('directory', document_id=document_id, name=name)
        elif doc.get('doc_type') == 'issue' and ext in ('.md', '.markdown'):
            preview_kind = 'issue'
            preview_url = url_for('render', document_id=document_id, name=name)
            try:
                issue_text = Path(doc['path']).read_text(encoding='utf-8', errors='replace')
                issue_items = issue.item_summaries(issue_text)
                issue_catalog = issue.parse_catalog(issue_text)
                issue_background = issue.parse_background(issue_text)
            except OSError:
                abort(404)
        elif ext in HTML_EXTS or ext in TEXT_EXTS:
            try:
                oversized = ext in TEXT_EXTS and os.path.getsize(doc['path']) > CODE_PREVIEW_LIMIT
            except OSError:
                abort(404)
            if oversized:
                preview_kind = 'download'
                preview_url = None
                preview_note = '文件超过约 2 MB，已停止页面内渲染以避免浏览器卡顿。请下载原文件查看，仍可添加全文评论。'
            else:
                preview_kind = 'text'
                preview_url = url_for('render', document_id=document_id, name=name)
                if view_mode == 'review':
                    preview_url += '?mode=review'
        elif ext in VIDEO_EXTS:
            preview_kind = 'video'
            preview_url = url_for('media', document_id=document_id, name=name)
        elif ext in ARCHIVE_EXTS:
            preview_kind = 'archive'
            preview_url = url_for('archive', document_id=document_id, name=name)
        elif ext == '.pdf':
            preview_kind = 'pdf'
            preview_url = url_for('inline', document_id=document_id, name=name)
        elif ext in PPT_EXTS:
            if pdf_sidecar(doc['path']):
                preview_kind = 'pdf'
                preview_url = url_for('sidecar', document_id=document_id, name=name)
            else:
                preview_kind = 'download'
                preview_url = None
                preview_note = '未找到同目录同名 PDF，PPT 原文件可下载；仍可添加全文评论。'
        else:
            preview_kind = 'download'
            preview_url = None
        # A ?theme= on the shell URL is a temporary override. Forward it to the
        # iframe so its first server render matches the shell, without writing a
        # cookie or touching the stored preference.
        url_theme = _valid_choice(request.args.get('theme'), THEME_CHOICES)
        if preview_kind in ('text', 'issue'):
            preview_url = with_theme(preview_url, url_theme)
        # A signed-in reader may comment; the
        # template shows a fixed identity chip instead of an author input.
        account_email = account_user()
        # Deleting is stricter than commenting: enforcement keeps it admin-only,
        # while the historical (unenforced) mode keeps the old behaviour.
        can_delete = (not accounts_enabled()) or is_admin_account(account_email)
        can_upload = can_delete
        access_people = []
        return render_template('view.html', doc=doc, preview_kind=preview_kind,
                               preview_url=preview_url, preview_note=preview_note,
                               issue_items=issue_items, issue_catalog=issue_catalog,
                               issue_background=issue_background, submitted=request.args.get('submitted'),
                               raw_url=None if is_directory else url_for('raw', document_id=document_id, name=name),
                               original_url=original_url,
                               can_write=is_admin_account(account_email),
                               can_delete=can_delete,
                               can_upload=can_upload,
                               access_people=access_people,
                               comment_identity=comment_display_name(account_email) if account_email else '',
                               view_css_version=static_version('view.css'),
                               view_js_version=static_version('view.js'),
                               extension=extensions.for_document(doc['path']))

    @app.get('/access-stats')
    def access_stats_page():
        if not is_admin_account(account_user()):
            abort(403)
        import access_stats as access_stats_module
        pending = 0
        return render_template(
            'access_stats.html',
            stats=access_stats_module.summarize(db_path),
            pending_requests=pending,
            banned=[],
            admin_email=account_user() or '',
        )

    @app.post('/api/documents/<document_id>/renew')
    def renew_document(document_id):
        """Push a document's expiry forward. Administrators only."""
        if not same_origin():
            abort(403)
        if not is_admin_account(account_user()):
            abort(403)
        if write_rate_limited(account_user(), 'renew'):
            abort(429)
        document(document_id)
        payload = request.get_json(silent=True) if request.is_json else {}
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            abort(400)
        days = payload.get('days')
        if days is not None:
            if type(days) is not int or days < 1 or days > lifecycle.MAX_DAYS:
                abort(400)
        with database(db_path) as db:
            renewed = lifecycle.renew(db, document_id, days)
            row = db.execute('SELECT * FROM documents WHERE id = ?', (document_id,)).fetchone()
        record_event(db_path, account_user() or 'admin-session', 'document.renew', document_id,
                     json.dumps({'days': days, 'renewed': renewed}))
        return jsonify({'renewed': renewed, 'remaining_days': lifecycle.remaining_days(row)})

    @app.get('/diagram/<sha>.svg')
    def diagram(sha):
        path = mermaid_diagrams.cached_svg(sha) if mermaid_diagrams is not None else None
        if path is None:
            abort(404)
        return send_file(path, mimetype='image/svg+xml', conditional=True, max_age=31536000)

    @app.get('/asset/<document_id>/<token>/<name>')
    def asset(document_id, token, name):
        document(document_id)
        with database(db_path) as db:
            row = db.execute('SELECT * FROM assets WHERE document_id=? AND token=? AND name=?', (document_id, token, name)).fetchone()
            mapping = asset_mapping(db, document_id)
        if row is None:
            abort(404)
        try:
            if Path(row['name']).suffix.lower() == '.css':
                css = read_checked(row['ref_path'], row['path'], 2 * 1024 * 1024).decode('utf-8', 'replace')
                return make_response((rewrite_css(css, os.path.dirname(row['ref_path']), mapping, document_id), 200, {'Content-Type': 'text/css; charset=utf-8'}))
            fp = open_checked(row['ref_path'], row['path'])
        except (OSError, ValueError):
            abort(404)
        return send_file(fp, mimetype=mimetypes.guess_type(row['name'])[0] or 'application/octet-stream', conditional=False)

    @app.get('/subview/<document_id>/<token>/<name>')
    def subview(document_id, token, name):
        """Reader shell for an unlisted nested sub-document.

        Nothing is inserted into `documents` or `aliases`: the catalog, search
        and type counts only ever see documents that were explicitly published.
        """
        doc, row, _roots = _resolve_subdoc(document_id, token, name)
        target = row['path']
        ext = Path(target).suffix.lower()
        sub_doc = dict(doc, name=row['name'], type=doc.get('type') or 'document', view_mode='native')
        if ext == '.pdf':
            preview_kind = 'pdf'
            preview_url = url_for('subinline', document_id=document_id, token=token, name=name)
        elif ext in IMAGE_EXTS:
            preview_kind = 'image'
            preview_url = url_for('subraw', document_id=document_id, token=token, name=name)
        elif ext in HTML_EXTS or ext in TEXT_EXTS:
            preview_kind = 'text'
            preview_url = url_for('subrender', document_id=document_id, token=token, name=name)
        else:
            preview_kind = 'download'
            preview_url = None
        url_theme = _valid_choice(request.args.get('theme'), THEME_CHOICES)
        if preview_kind == 'text':
            preview_url = with_theme(preview_url, url_theme)
        account_email = account_user()
        can_delete = (not accounts_enabled()) or is_admin_account(account_email)
        return render_template(
            'view.html', doc=sub_doc, preview_kind=preview_kind,
            preview_url=preview_url, preview_note=None,
            issue_items=[], issue_catalog=[], issue_background='', submitted=None,
            raw_url=url_for('subraw', document_id=document_id, token=token, name=name),
            original_url=None, extension=None,
            is_subdoc=True, parent_doc=doc,
            parent_url=url_for('view', document_id=document_id, name=doc['name']),
            can_write=is_admin_account(account_email),
            can_delete=can_delete,
            can_upload=can_delete,
            access_people=[],
            comment_identity=comment_display_name(account_email) if account_email else '',
            view_css_version=static_version('view.css'),
            view_js_version=static_version('view.js'),
        )

    @app.get('/subrender/<document_id>/<token>/<name>')
    @heavy_endpoint
    def subrender(document_id, token, name):
        """Render a nested sub-document from its live source file.

        Links inside the child are resolved again against the same roots, so
        second, third and later hops keep working without registration.
        """
        _doc, row, roots = _resolve_subdoc(document_id, token, name)
        target = row['path']
        ext = Path(target).suffix.lower()
        if ext not in HTML_EXTS and ext not in TEXT_EXTS:
            abort(404)
        code_preview = ext in TEXT_EXTS
        try:
            if code_preview:
                try:
                    data = read_checked(target, target, CODE_PREVIEW_LIMIT)
                except ValueError:
                    return make_response((download_prompt_html(row['name']), 200, {'Content-Type': 'text/html; charset=utf-8'}))
            else:
                data = read_checked(target, target)
        except OSError:
            abort(404)
        except ValueError:
            abort(413)
        assets = scan_assets(Path(target), (), roots)
        mapping = _subasset_mapping(assets)
        text = html_for(data, ext, render_diagrams=True)
        doc_hash = hashlib.sha256(data).hexdigest()
        result = rewrite_html(
            text, os.path.dirname(target), mapping, document_id, doc_hash,
            code_preview=code_preview,
            nested_resolver=build_nested_resolver(db_path, document_id, roots, exclude_path=target),
            asset_prefix=prefixed('/subasset/{}/{}/'.format(document_id, token)),
        )
        record_diagram_owners(db_path, document_id, result)
        return make_response((result, 200, {'Content-Type': 'text/html; charset=utf-8'}))

    @app.get('/subraw/<document_id>/<token>/<name>')
    def subraw(document_id, token, name):
        _doc, row, _roots = _resolve_subdoc(document_id, token, name)
        target = row['path']
        try:
            fp = open_checked(target, target)
        except OSError:
            abort(404)
        mimetype = mimetypes.guess_type(row['name'])[0] or 'application/octet-stream'
        if Path(target).suffix.lower() in IMAGE_EXTS or Path(target).suffix.lower() == '.pdf':
            return send_file(fp, mimetype=mimetype, conditional=False)
        return send_file(fp, as_attachment=True, download_name=row['name'], mimetype=mimetype, conditional=False)

    @app.get('/subinline/<document_id>/<token>/<name>')
    def subinline(document_id, token, name):
        _doc, row, _roots = _resolve_subdoc(document_id, token, name)
        if Path(row['path']).suffix.lower() != '.pdf':
            abort(404)
        try:
            fp = open_checked(row['path'], row['path'])
        except OSError:
            abort(404)
        return send_file(fp, mimetype='application/pdf', conditional=False)

    @app.get('/subasset/<document_id>/<sub_token>/<asset_token>/<name>')
    def subasset(document_id, sub_token, asset_token, name):
        _doc, row, roots = _resolve_subdoc(document_id, sub_token)
        assets = scan_assets(Path(row['path']), (), roots)
        match = next((asset for asset in assets if asset[0] == asset_token and asset[3] == name), None)
        if match is None:
            abort(404)
        _token, lexical, target, asset_name = match
        prefix = prefixed('/subasset/{}/{}/'.format(document_id, sub_token))
        try:
            if Path(target).suffix.lower() == '.css':
                css = read_checked(lexical, target, 2 * 1024 * 1024).decode('utf-8', 'replace')
                return make_response((rewrite_css(css, os.path.dirname(lexical), _subasset_mapping(assets),
                                                  document_id, prefix),
                                      200, {'Content-Type': 'text/css; charset=utf-8'}))
            fp = open_checked(lexical, target)
        except (OSError, ValueError):
            abort(404)
        return send_file(fp, mimetype=mimetypes.guess_type(asset_name)[0] or 'application/octet-stream', conditional=False)

    @app.route('/api/preferences', methods=['GET', 'POST'])
    def preferences():
        """Read or partially update the signed-in reader's own preferences.

        Anonymous callers keep using browser-local storage; the API stays
        unavailable to them. POST is same-origin JSON and only writes the
        fields it was given, so a theme change can never clobber page width.
        """
        email = account_user()
        if not email:
            return jsonify({'error': 'login required'}), 401
        if request.method == 'GET':
            prefs = dict(DEFAULT_PREFERENCES)
            row = stored_preferences(db_path, email)
            if row is not None:
                prefs.update(row)
            return jsonify(prefs)
        if not same_origin():
            abort(403)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400)
        if set(payload) - set(DEFAULT_PREFERENCES):
            abort(400)
        validated = {}
        for field, value in payload.items():
            if field == 'theme':
                value = _valid_choice(value, THEME_CHOICES)
            elif field == 'page_width':
                value = _valid_choice(value, PAGE_WIDTH_CHOICES)
            elif field == 'text_width':
                value = _valid_choice(value, TEXT_WIDTH_CHOICES)
            elif field == 'content_zoom':
                # bool is an int subclass; never accept True/False as a zoom.
                if type(value) is not int or value not in CONTENT_ZOOM_CHOICES:
                    value = None
            if value is None:
                abort(400)
            validated[field] = value
        merged = dict(DEFAULT_PREFERENCES)
        row = stored_preferences(db_path, email)
        if row is not None:
            merged.update(row)
        merged.update(validated)
        with database(db_path) as db:
            db.execute(
                'INSERT INTO user_preferences(email, theme, page_width, text_width, content_zoom, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?) '
                'ON CONFLICT(email) DO UPDATE SET theme=excluded.theme, page_width=excluded.page_width, '
                'text_width=excluded.text_width, content_zoom=excluded.content_zoom, updated_at=excluded.updated_at',
                (email, merged['theme'], merged['page_width'], merged['text_width'],
                 merged['content_zoom'], lifecycle.now_iso()),
            )
        g._livefile_preferences = dict(merged, account=True, stored=True)
        return jsonify(merged)

    @app.route('/api/comments/<document_id>', methods=['GET', 'POST'])
    def comments(document_id):
        if request.method == 'POST' and not same_origin():
            abort(403)
        if request.method == 'POST' and write_rate_limited(rate_actor(), 'comments'):
            abort(429)
        doc = document(document_id)
        target_id = doc['id']
        try:
            current_hash = document_hash(doc)
        except OSError:
            abort(404)
        if request.method == 'GET':
            with database(db_path) as db:
                rows = db.execute(
                    "SELECT id, parent_id, author, author_name, text, anchor, source_hash, created_at, deleted_at "
                    "FROM comments WHERE document_id=? AND (kind IS NULL OR kind='comment') ORDER BY id",
                    (target_id,),
                ).fetchall()
                attachment_rows = db.execute(
                    "SELECT id, comment_id, filename, mime, size, path FROM comment_attachments "
                    "WHERE document_id=? AND deleted_at IS NULL ORDER BY created_at, id",
                    (target_id,),
                ).fetchall()
            # The server path is only useful to an administrator or an agent on
            # this machine; other readers get the URL alone.
            show_paths = is_admin_account(account_user()) or not accounts_enabled()
            by_comment: dict[int, list[dict]] = {}
            for row in attachment_rows:
                if row['comment_id'] is not None:
                    payload = _attachment_payload(row)
                    if not show_paths:
                        payload.pop('local_path', None)
                    by_comment.setdefault(int(row['comment_id']), []).append(payload)
            deleted_ids = {row['id'] for row in rows if row['deleted_at']}
            rows = [row for row in rows if not row['deleted_at'] and row['parent_id'] not in deleted_ids]
            result = []
            for row in rows:
                item = dict(row)
                item.pop('author_name', None)
                item['author'] = comment_display_name(item['author'])
                item['anchor'] = json.loads(item['anchor']) if item['anchor'] else None
                item['stale'] = item['source_hash'] != current_hash
                item['attachments'] = by_comment.get(int(row['id']), [])
                result.append(item)
            return jsonify({'comments': result, 'source_hash': current_hash, 'deleted_count': len(deleted_ids)})

        if not request.is_json:
            abort(400)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400)
        requested_hash = payload.get('source_hash')
        if requested_hash is not None and requested_hash != current_hash:
            abort(409)
        author, content = payload.get('author'), payload.get('text')
        # The signed-in account is the author. Only an admin's reply may use
        # the established AI assistant identity; readers cannot spoof it. The
        # full email is stored for people and only its local part is exposed.
        identity = account_user()
        author_name = ''
        if identity:
            if author == 'AI 助手' and payload.get('parent_id') is not None and is_admin_account(identity):
                author = 'AI 助手'
            else:
                author = identity
                author_name = comment_display_name(identity)
        elif not isinstance(author, str) or not author.strip() or len(author) > 80:
            abort(400)
        attachment_ids = payload.get('attachment_ids') or []
        if not isinstance(attachment_ids, list) or any(not isinstance(value, str) for value in attachment_ids):
            abort(400)
        attachment_ids = list(dict.fromkeys(attachment_ids))
        if len(attachment_ids) > ATTACHMENT_MAX_PER_COMMENT:
            abort(400)
        if content is None:
            content = ''
        if not isinstance(content, str) or len(content) > 10000:
            abort(400)
        if not content.strip() and not attachment_ids:
            abort(400)
        parent_id = payload.get('parent_id')
        if parent_id is not None and (type(parent_id) is not int or parent_id < 1):
            abort(400)
        anchor = payload.get('anchor')
        if anchor is not None:
            if not isinstance(anchor, dict) or parent_id is not None:
                abort(400)
            exact, prefix, suffix = anchor.get('exact'), anchor.get('prefix', ''), anchor.get('suffix', '')
            if (not isinstance(exact, str) or not exact.strip() or len(exact) > 2048
                    or not isinstance(prefix, str) or len(prefix) > 128
                    or not isinstance(suffix, str) or len(suffix) > 128):
                abort(400)
            normalized = {'exact': exact, 'prefix': prefix, 'suffix': suffix}
            if 'version' in anchor:
                # New selections are captured against the inline SVG (version 2).
                # Anchors written before that have no version and are treated as
                # version 1 at read time, so only version 2 needs persisting.
                version = anchor['version']
                if type(version) is not int or version not in (1, 2):
                    abort(400)
                if version == 2:
                    normalized['version'] = 2
            anchor = normalized
        with database(db_path) as db:
            if parent_id is not None:
                parent = db.execute('SELECT id FROM comments WHERE id=? AND document_id=? AND parent_id IS NULL AND deleted_at IS NULL', (parent_id, target_id)).fetchone()
                if not parent:
                    abort(400)
            if attachment_ids:
                placeholders = ','.join(['?'] * len(attachment_ids))
                rows = db.execute(
                    f"SELECT id FROM comment_attachments WHERE document_id=? AND comment_id IS NULL "
                    f"AND deleted_at IS NULL AND id IN ({placeholders})",
                    (target_id, *attachment_ids),
                ).fetchall()
                if len(rows) != len(attachment_ids):
                    abort(400)
            cursor = db.execute('INSERT INTO comments (document_id, parent_id, author, author_name, text, kind, anchor, source_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                                (target_id, parent_id, author.strip(), author_name, content.strip(), 'comment', json.dumps(anchor, ensure_ascii=False) if anchor else None, current_hash, datetime.now(timezone.utc).isoformat()))
            new_id = cursor.lastrowid
            if attachment_ids:
                placeholders = ','.join(['?'] * len(attachment_ids))
                db.execute(
                    f"UPDATE comment_attachments SET comment_id=? WHERE id IN ({placeholders})",
                    (new_id, *attachment_ids),
                )
        record_event(db_path, author, 'comment.create', target_id,
                     json.dumps({'parent_id': parent_id, 'anchored': bool(anchor),
                                 'agent': author == 'AI 助手'}, ensure_ascii=False))
        return jsonify({'id': new_id}), 201

    @app.post('/api/comments/<document_id>/attachments')
    def upload_comment_attachment(document_id):
        if not same_origin():
            abort(403)
        if accounts_enabled() and not is_admin_account(account_user()):
            abort(403)
        if write_rate_limited(rate_actor(), 'attachments'):
            abort(429)
        doc = document(document_id)
        target_id = doc['id']
        upload = request.files.get('file')
        if upload is None or not upload.filename:
            abort(400)
        data = upload.read(ATTACHMENT_LIMIT + 1)
        if not data or len(data) > ATTACHMENT_LIMIT:
            abort(413)
        mime = _image_mime(data)
        if mime not in ATTACHMENT_MIME:
            abort(415)
        attachment_id = 'att_' + uuid4().hex
        suffix = ATTACHMENT_MIME[mime]
        target_dir = _attachment_dir(db_path, target_id)
        path = target_dir / f'{attachment_id}{suffix}'
        filename = Path(upload.filename).name[:200] or f'attachment{suffix}'
        now = datetime.now(timezone.utc).isoformat()
        try:
            total_limit = int(os.environ.get('LIVEFILE_ATTACHMENT_TOTAL_LIMIT', ATTACHMENT_TOTAL_LIMIT))
            min_free = int(os.environ.get('LIVEFILE_ATTACHMENT_MIN_FREE', ATTACHMENT_MIN_FREE))
        except ValueError:
            total_limit, min_free = ATTACHMENT_TOTAL_LIMIT, ATTACHMENT_MIN_FREE
        with ATTACHMENT_LOCK:
            total = _attachment_total(db_path)
            if total + len(data) > total_limit:
                _prune_orphan_attachments(db_path)
                total = _attachment_total(db_path)
            if total + len(data) > total_limit:
                abort(413, 'attachment storage quota exceeded')
            try:
                free = shutil.disk_usage(target_dir).free
            except OSError:
                abort(503, 'cannot determine free disk space')
            if free < len(data) + min_free:
                abort(503, 'server disk space is low')
            path.write_bytes(data)
            os.chmod(path, 0o600)
            with database(db_path) as db:
                db.execute(
                    "INSERT INTO comment_attachments "
                    "(id, document_id, comment_id, filename, mime, size, path, created_at) "
                    "VALUES (?, ?, NULL, ?, ?, ?, ?, ?)",
                    (attachment_id, target_id, filename, mime, len(data), str(path), now),
                )
        payload = {
            'id': attachment_id,
            'filename': filename,
            'mime': mime,
            'size': len(data),
            'url': url_for('comment_attachment', attachment_id=attachment_id),
        }
        if is_admin_account(account_user()) or not accounts_enabled():
            payload['local_path'] = str(path)
        return jsonify(payload), 201

    @app.get('/api/attachments/<attachment_id>')
    def comment_attachment(attachment_id):
        with database(db_path) as db:
            row = db.execute(
                "SELECT id, filename, mime, path, deleted_at FROM comment_attachments WHERE id=?",
                (attachment_id,),
            ).fetchone()
        if row is None or row['deleted_at']:
            abort(404)
        try:
            fp = open_checked(row['path'], row['path'])
        except OSError:
            abort(404)
        return send_file(fp, mimetype=row['mime'], download_name=row['filename'], conditional=False)

    @app.route('/api/comments/<document_id>/<int:comment_id>', methods=['DELETE'])
    def delete_comment(document_id, comment_id):
        # Soft delete only: the row stays so imported_comments references remain valid.
        # Same-origin check as POST. Deletion is administrator-only while
        # enforcement is on; the legacy mode keeps the historical behaviour.
        if not same_origin():
            abort(403)
        if accounts_enabled() and not is_admin_account(account_user()):
            abort(403)
        document(document_id)
        with database(db_path) as db:
            target = db.execute(
                "SELECT id FROM comments WHERE id=? AND document_id=? AND deleted_at IS NULL "
                "AND (kind IS NULL OR kind='comment')",
                (comment_id, document_id),
            ).fetchone()
            if not target:
                abort(404)
            now = datetime.now(timezone.utc).isoformat()
            cursor = db.execute(
                "UPDATE comments SET deleted_at=? WHERE deleted_at IS NULL AND (id=? OR parent_id=?) "
                "AND (kind IS NULL OR kind='comment')",
                (now, comment_id, comment_id),
            )
            db.execute(
                "UPDATE comment_attachments SET deleted_at=? WHERE comment_id=? AND deleted_at IS NULL",
                (now, comment_id),
            )
        record_event(db_path, account_user() or ('admin-session' if admin_from_request() else 'legacy'),
                     'comment.delete', document_id, json.dumps({'comment_id': comment_id}))
        return jsonify({'deleted': cursor.rowcount}), 200

    @app.get('/api/types')
    def types_api():
        return jsonify({'types': document_types.public_specs()})

    @app.get('/api/types/<type_key>/tags')
    def type_tags(type_key):
        if type_key not in document_types.TYPES:
            abort(404)
        with database(db_path) as db:
            discover_type_tags(db, type_key)
            rows = db.execute(
                'SELECT type, tag_key, label, aliases, description, source, status, sort_order '
                'FROM type_tags WHERE type=? ORDER BY sort_order, label',
                (type_key,),
            ).fetchall()
        return jsonify({'type': type_key, 'tags': [dict(row) for row in rows]})

    @app.post('/api/types/<type_key>/tags')
    def add_type_tag(type_key):
        if not same_origin():
            abort(403)
        if type_key not in document_types.TYPES:
            abort(404)
        payload = request.get_json(silent=True) or {}
        tag_key = (payload.get('key') or '').strip().lower()
        label = (payload.get('label') or '').strip()
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,63}', tag_key) or not label or len(label) > 80:
            abort(400)
        aliases = payload.get('aliases') or ''
        description = payload.get('description') or ''
        if not isinstance(aliases, str) or len(aliases) > 500 or not isinstance(description, str) or len(description) > 1000:
            abort(400)
        with database(db_path) as db:
            db.execute(
                'INSERT INTO type_tags(type, tag_key, label, aliases, description, source, status, sort_order) '
                "VALUES (?, ?, ?, ?, ?, 'manual', 'confirmed', 0) "
                'ON CONFLICT(type, tag_key) DO UPDATE SET label=excluded.label, aliases=excluded.aliases, '
                'description=excluded.description, status=excluded.status',
                (type_key, tag_key, label, aliases, description),
            )
        return jsonify({'type': type_key, 'tag_key': tag_key, 'label': label}), 201

    @app.get('/api/documents/<document_id>/status')
    def document_status(document_id):
        doc = document(document_id)
        text = None
        if Path(doc['path']).suffix.lower() in ('.md', '.markdown'):
            try:
                text = Path(doc['path']).read_text(encoding='utf-8', errors='replace')
            except OSError:
                abort(404)
        info = document_types.status_info(doc, text)
        return jsonify({
            'document_id': document_id,
            'type': doc.get('type') or 'document',
            'lifecycle_state': doc.get('lifecycle_state') or 'active',
            **info,
        })

    @app.post('/api/documents/<document_id>/move')
    def move_document_api(document_id):
        if not same_origin():
            abort(403)
        # Moving rewrites catalogue metadata, so it stays an administrator
        # action: an admin session, or admin Basic credentials (agents).
        if not (is_admin_account(account_user()) or admin_from_request()):
            abort(403)
        if write_rate_limited(rate_actor(), 'move'):
            abort(429)
        payload = request.get_json(silent=True) or {}
        type_key = payload.get('type')
        if type_key not in document_types.TYPES:
            abort(400)
        tags = payload.get('tags')
        if tags is not None and (not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)):
            abort(400)
        if tags is not None and len(tags) > 30:
            abort(400)
        # The acting identity: explicit admin Basic credentials (agents) win
        # over a browser session, so the audit log names who really acted.
        actor = account_user()
        header = request.headers.get('Authorization', '')
        if header.lower().startswith('basic '):
            try:
                raw = base64.b64decode(header.split(' ', 1)[1]).decode('utf-8', 'replace')
                basic_user, _, basic_password = raw.partition(':')
            except (ValueError, binascii.Error):
                basic_user = ''
            if basic_user and verify_account(security(), basic_user, basic_password) == 'admin':
                actor = basic_user
        with database(db_path) as db:
            try:
                document = move_document(
                    db, document_id, type_key, tags=tags,
                    actor=actor[:80],
                    note=(payload.get('note') or '')[:1000],
                )
            except ValueError:
                abort(400)
        if not document:
            abort(404)
        record_event(db_path, actor, 'document.move', document_id,
                     json.dumps({'type': type_key, 'tags': tags}, ensure_ascii=False))
        return jsonify({'document': document})

    def issue_document(document_id):
        doc = document(document_id)
        if doc.get('doc_type') != 'issue' or Path(doc['path']).suffix.lower() not in ('.md', '.markdown'):
            abort(404)
        return doc

    def read_issue_text(doc):
        try:
            return Path(doc['path']).read_text(encoding='utf-8', errors='replace')
        except OSError:
            abort(404)

    @app.get('/api/issues/<document_id>')
    def issue_detail(document_id):
        doc = issue_document(document_id)
        return jsonify(issue.issue_json(document_id, read_issue_text(doc)))

    @app.get('/api/issues/<document_id>/version')
    def issue_version(document_id):
        doc = issue_document(document_id)
        try:
            info = os.stat(doc['path'])
            return jsonify({
                'source_hash': document_hash(doc),
                'source_mtime_ns': info.st_mtime_ns,
                'updated_at': datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(timespec='seconds'),
            })
        except OSError:
            abort(404)

    @app.get('/api/requirements/<document_id>/submissions')
    def requirement_submissions(document_id):
        issue_document(document_id)
        status = request.args.get('status')
        query = ("SELECT id, item_id, section, text, author, status, resolution_note, created_at, resolved_at "
                 "FROM comments WHERE document_id=? AND kind='requirement_edit'")
        params = [document_id]
        if status:
            query += ' AND status=?'
            params.append(status)
        query += ' ORDER BY id'
        with database(db_path) as db:
            rows = db.execute(query, params).fetchall()
        return jsonify({'submissions': [dict(row) for row in rows]})

    @app.post('/api/requirements/<document_id>/items')
    def create_requirement_item(document_id):
        if not (same_origin() or same_referrer()):
            abort(403)
        doc = issue_document(document_id)
        payload = request.get_json(silent=True) or {}
        title = (payload.get('title') or '').strip()
        goal = payload.get('goal') or ''
        requirements = payload.get('requirements') or ''
        acceptance = payload.get('acceptance') or ''
        caveats = payload.get('caveats') or ''
        context = payload.get('context') or ''
        kind = (payload.get('kind') or 'fix').strip()
        scopes = payload.get('scopes') or []
        priority = (payload.get('priority') or 'P2').strip().upper()
        author = (payload.get('author') or 'livefile').strip()
        if not title or len(title) > 200 or '\n' in title or '\r' in title:
            abort(400)
        if not (goal.strip() or requirements.strip()):
            abort(400)
        for value, limit in ((goal, 4000), (requirements, 8000), (acceptance, 8000),
                             (caveats, 4000), (context, 4000), (author, 80)):
            if not isinstance(value, str) or len(value) > limit:
                abort(400)
        if any('<!--' in value or '-->' in value for value in
               (title, goal, requirements, acceptance, caveats, context)):
            abort(400)
        if '\n' in author or '\r' in author:
            abort(400)
        if priority not in ('P0', 'P1', 'P2', 'P3'):
            abort(400)
        if kind not in issue.KIND_LABELS:
            abort(400)
        if not isinstance(scopes, list) or any(not isinstance(scope, str) for scope in scopes):
            abort(400)
        if len(scopes) > 10:
            abort(400)
        issue_text = read_issue_text(doc)
        catalog = issue.parse_catalog(issue_text)
        catalog_map = {row['id']: row for row in catalog}
        if catalog:
            if not scopes or any(scope not in catalog_map for scope in scopes):
                abort(400)
            scope_labels = [catalog_map[scope]['label'] for scope in scopes]
        else:
            scopes = [scope.strip() for scope in scopes if scope.strip()]
            scope_labels = list(scopes)
        source = Path(doc['path']).resolve()
        parts = source.parts
        if not any(parts[index] == '.agents' and parts[index + 1] == 'requirements'
                   for index in range(len(parts) - 1)):
            abort(400)
        lock_path = Path(db_path).parent / 'locks' / (document_id + '.lock')
        try:
            item = issue.append_quick_item(
                source, title=title, goal=goal, requirements=requirements,
                acceptance=acceptance, caveats=caveats, priority=priority,
                author=author, lock_path=lock_path,
                kind=kind, scopes=scopes, scope_labels=scope_labels, context=context,
            )
        except OSError:
            abort(404)
        return jsonify({
            'item': item,
            'url': url_for('view', document_id=document_id, name=doc['name']) + '#' + item['id'],
        }), 201

    @app.post('/api/requirements/<document_id>/submissions')
    def submit_requirement(document_id):
        doc = issue_document(document_id)
        is_form = not request.is_json
        if is_form:
            if not (same_origin() or same_referrer()):
                abort(403)
        elif not same_origin():
            abort(403)
        payload = request.form if is_form else (request.get_json(silent=True) or {})
        item_id = (payload.get('item_id') or '').strip()
        section = (payload.get('section') or '').strip()
        text = payload.get('text') or ''
        author = (payload.get('author') or '').strip()
        items = {item['id'] for item in issue.item_summaries(read_issue_text(doc))}
        if item_id not in items:
            abort(400)
        if section not in ISSUE_SECTIONS:
            abort(400)
        if not isinstance(text, str) or not text.strip() or len(text) > 10000:
            abort(400)
        if not author or len(author) > 80:
            abort(400)
        with database(db_path) as db:
            cursor = db.execute(
                "INSERT INTO comments(document_id,parent_id,author,text,kind,item_id,section,status,source_hash,created_at) "
                "VALUES (?,NULL,?,?,'requirement_edit',?,?,'pending',?,?)",
                (document_id, author, text.strip(), item_id, section,
                 document_hash(doc), datetime.now(timezone.utc).isoformat()),
            )
            new_id = cursor.lastrowid
        if is_form:
            return redirect(url_for('view', document_id=document_id, name=doc['name'], submitted='1'))
        return jsonify({'id': new_id}), 201

    @app.post('/api/requirements/<document_id>/submissions/<int:submission_id>/status')
    def update_requirement_submission(document_id, submission_id):
        if not same_origin():
            abort(403)
        issue_document(document_id)
        payload = request.get_json(silent=True) or {}
        status = payload.get('status')
        note = payload.get('note') or ''
        if status not in ('applied', 'rejected'):
            abort(400)
        if not isinstance(note, str) or len(note) > 1000:
            abort(400)
        with database(db_path) as db:
            cursor = db.execute(
                "UPDATE comments SET status=?, resolved_at=?, resolution_note=? "
                "WHERE id=? AND document_id=? AND kind='requirement_edit'",
                (status, datetime.now(timezone.utc).isoformat(), note.strip(), submission_id, document_id),
            )
        if not cursor.rowcount:
            abort(404)
        return jsonify({'updated': cursor.rowcount})

    extensions.register(app, db_path)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=str(DEFAULT_DB))
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('publish')
    p.add_argument('file')
    p.add_argument('--host')
    p.add_argument('--port', type=int, default=5114)
    p.add_argument('--public-url', help='absolute base URL, e.g. https://host or http://host:5191')
    p.add_argument('--no-preview', action='store_true',
                   help='skip building the catalogue preview for this document')
    p.add_argument('--asset', action='append', default=[])
    p.add_argument('--nested-root', action='append', default=[],
                   help='directory root whose relative document links inside this document may be opened online as unlisted nested sub-documents')
    p.add_argument('--store', help=argparse.SUPPRESS)
    p.add_argument('--alias')
    p.add_argument('--title')
    p.add_argument('--project')
    p.add_argument('--category')
    p.add_argument('--type', choices=('requirement', 'document', 'file', 'issue'), default=None,
                   dest='type_key', help='requirement | document | file (legacy alias: issue)')
    p.add_argument('--view', choices=('issue', 'native', 'review', 'download'), default=None,
                   help='optional rendering view; defaults from the type')
    imported = sub.add_parser('import-db')
    imported.add_argument('source_db')
    move = sub.add_parser('move')
    move.add_argument('document_id')
    move.add_argument('--type', required=True, choices=('requirement', 'document', 'file'))
    move.add_argument('--tag', action='append', default=[])
    move.add_argument('--actor', default='cli')
    move.add_argument('--note', default='')
    alias = sub.add_parser('alias')
    alias.add_argument('document_id')
    alias.add_argument('alias_path')
    alias.add_argument('--title', required=True)
    alias.add_argument('--project', required=True)
    alias.add_argument('--category', required=True)
    init_parser = sub.add_parser('init')
    init_parser.add_argument('--user')
    init_parser.add_argument('--days', type=int)
    user_parser = sub.add_parser('user', help='manage local accounts')
    user_actions = user_parser.add_subparsers(dest='user_action', required=True)
    user_add = user_actions.add_parser('add', help='create an account (or reset its password)')
    user_add.add_argument('username')
    user_add.add_argument('--role', choices=('user', 'admin'), default='user')
    user_add.add_argument('--password', help='ask interactively when omitted')
    user_actions.add_parser('list', help='list accounts and roles')
    user_remove = user_actions.add_parser('remove')
    user_remove.add_argument('username')
    audit_parser = sub.add_parser('audit', help='who read a document, and when')
    audit_parser.add_argument('document', help='document id or alias')
    audit_parser.add_argument('--limit', type=int, default=50)
    events_parser = sub.add_parser('events', help='who changed what, and when')
    events_parser.add_argument('--limit', type=int, default=50)
    admin = sub.add_parser('admin')
    admin.add_argument('admin_action', choices=('set-password', 'status', 'logout-all'))
    admin.add_argument('--user', default='admin')
    tag_parser = sub.add_parser('tags')
    tag_actions = tag_parser.add_subparsers(dest='tags_action', required=True)
    tag_actions.add_parser('list')
    tag_type_list = tag_actions.add_parser('type-list')
    tag_type_list.add_argument('--type', required=True, choices=('requirement', 'document', 'file'))
    tag_type_add = tag_actions.add_parser('type-add')
    tag_type_add.add_argument('--type', required=True, choices=('requirement', 'document', 'file'))
    tag_type_add.add_argument('--key', required=True)
    tag_type_add.add_argument('--label', required=True)
    tag_type_add.add_argument('--aliases', default='')
    tag_type_add.add_argument('--description', default='')
    tag_reindex = tag_actions.add_parser('reindex')
    tag_reindex.add_argument('--apply', action='store_true')
    preview_parser = sub.add_parser('previews')
    preview_actions = preview_parser.add_subparsers(dest='previews_action', required=True)
    preview_rebuild = preview_actions.add_parser('rebuild')
    preview_rebuild.add_argument('--base-url', default='http://127.0.0.1:5191')
    preview_rebuild.add_argument('--force', action='store_true')
    preview_rebuild.add_argument('--only')
    lost_parser = sub.add_parser('lost', help='list documents whose source file is gone')
    lost_parser.add_argument('--json', action='store_true', dest='as_json')
    lost_parser.add_argument('--refresh', action='store_true')
    lost_parser.add_argument('--paths', action='store_true')
    lost_parser.add_argument('--grace-hours', type=int, default=lifecycle.MISSING_GRACE_HOURS)
    life_parser = sub.add_parser('lifecycle')
    life_actions = life_parser.add_subparsers(dest='lifecycle_action', required=True)
    life_actions.add_parser('status')
    life_actions.add_parser('sweep')
    life_days = life_actions.add_parser('days')
    life_days.add_argument('document_id')
    life_days.add_argument('days', type=int)
    life_archive = life_actions.add_parser('archive')
    life_archive.add_argument('document_id')
    life_archive.add_argument('--reason', default='manual')
    life_restore = life_actions.add_parser('restore')
    life_restore.add_argument('document_id')
    life_renew = life_actions.add_parser('renew', help='push the expiry forward without touching identity or grants')
    life_renew.add_argument('document_id')
    life_renew.add_argument('--days', type=int, default=None,
                            help='also set the retention window to N days (default: keep the current one)')
    life_missing = life_actions.add_parser('sweep-missing')
    life_missing.add_argument('--grace-hours', type=int, default=lifecycle.MISSING_GRACE_HOURS)
    life_missing.add_argument('--dry-run', action='store_true')
    rank_parser = sub.add_parser('ranking')
    rank_actions = rank_parser.add_subparsers(dest='ranking_action', required=True)
    rank_actions.add_parser('show')
    rank_actions.add_parser('weights')
    rank_boost = rank_actions.add_parser('boost')
    rank_boost.add_argument('tag_key')
    rank_boost.add_argument('value', type=float)
    rank_pin = rank_actions.add_parser('pin')
    rank_pin.add_argument('tag_key')
    rank_unpin = rank_actions.add_parser('unpin')
    rank_unpin.add_argument('tag_key')
    rank_reset = rank_actions.add_parser('reset')
    rank_reset.add_argument('tag_key')
    manifest = sub.add_parser('site-manifest')
    manifest.add_argument('root')
    manifest.add_argument('output')
    manifest.add_argument('pages', nargs='+')
    site = sub.add_parser('site')
    site.add_argument('name')
    site.add_argument('root')
    site.add_argument('--title', required=True)
    site.add_argument('--manifest')
    site.add_argument('--entry', default='index.html')
    serve = sub.add_parser('serve')
    serve.add_argument('--host', required=True)
    serve.add_argument('--port', type=int, default=5114)
    serve.add_argument('--threads', type=int, default=8,
                       help='Waitress worker threads (default: 8)')
    serve.add_argument('--public-url', help='absolute public base URL accepted in Host/Origin checks')
    serve.add_argument('--allow-host', action='append', default=[], help='extra Host header value to accept')
    mermaid = sub.add_parser('mermaid-check', help='lint Mermaid fences with the Livefile renderer')
    mermaid.add_argument('paths', nargs='+', help='Markdown files or directories')
    mermaid.add_argument('--max-width', type=int, default=mermaid_check.MAX_WIDTH_PX,
                         help='largest allowed on-page width in px (default %(default)s)')
    mermaid.add_argument('--max-height', type=int, default=mermaid_check.MAX_HEIGHT_PX,
                         help='largest allowed on-page height in px (default %(default)s)')
    mermaid.add_argument('--max-columns', type=int, default=mermaid_check.MAX_COLUMNS,
                         help='largest allowed flowchart column count (default %(default)s)')
    mermaid.add_argument('--max-rows', type=int, default=mermaid_check.MAX_ROWS,
                         help='largest allowed flowchart row count (default %(default)s)')
    mermaid.add_argument('--allow-vertical', action='store_true',
                         help='downgrade a vertical diagram from an error to a warning')
    mermaid.add_argument('--no-render', action='store_true',
                         help='run the static rules only; sizes are not verified')
    args = parser.parse_args()
    try:
        if args.action == 'publish':
            details = (args.title, args.project, args.category)
            if not args.alias and any(details):
                raise ValueError('--title, --project and --category require --alias')
            entry = (args.alias, *(value or '' for value in details)) if args.alias else None
            if args.store:
                raise ValueError('Livefile never creates copies; publish the source file directly (--store is disabled).')
            type_key = args.type_key
            doc_type = None
            if type_key == 'issue':
                type_key = 'requirement'
                doc_type = 'issue'
            if type_key == 'requirement':
                doc_type = doc_type or 'issue'
                if Path(args.file).suffix.lower() not in ('.md', '.markdown'):
                    raise ValueError('requirement documents must be Markdown')
            extra_roots = []
            if type_key == 'requirement':
                evidence = evidence_root(args.file)
                if evidence.is_dir():
                    extra_roots.append(str(evidence))
            view_mode = args.view
            if view_mode == 'issue':
                view_mode = None
            document = register(args.db, args.file, args.asset, entry,
                                doc_type=doc_type, extra_roots=extra_roots,
                                type_key=type_key, view_mode=view_mode,
                                nested_roots=args.nested_root)
            if not args.public_url and not args.host:
                raise ValueError('publish requires --public-url or --host')
            base = args.public_url.rstrip('/') if args.public_url else 'http://{}:{}'.format(args.host, args.port)
            # The portal card shows a real first-page preview, so build it now
            # instead of leaving the placeholder until someone runs a rebuild.
            if args.public_url and not getattr(args, 'no_preview', False):
                try:
                    previews.build_for_document(args.db, base, document['id'])
                except Exception as error:  # noqa: BLE001 - publishing must not fail on a preview
                    print('preview skipped: {}'.format(error), file=sys.stderr)
            result = urls(document, args.host, args.port, base)
            result['type'] = document.get('type', 'document')
            result['doc_type'] = document.get('doc_type', 'file')
            if args.alias:
                result['alias_url'] = with_base_path(base) + '/view/' + quote(args.alias, safe='/')
            print(json.dumps(result, ensure_ascii=False))
        elif args.action == 'import-db':
            print(json.dumps(import_database(args.db, args.source_db)))
        elif args.action == 'move':
            with database(args.db) as db:
                result = move_document(
                    db, args.document_id, args.type,
                    tags=args.tag or None, actor=args.actor, note=args.note,
                )
            print(json.dumps(result, ensure_ascii=False) if result else 'not found')
        elif args.action == 'init':
            import getpass
            data = load_security()
            user = args.user or input('admin user [admin]: ').strip() or 'admin'
            first = getpass.getpass('admin password: ')
            second = getpass.getpass('repeat password: ')
            if not first or first != second:
                raise SystemExit('passwords do not match')
            days = args.days
            if days is None:
                raw = input('remember login for how many days [30]: ').strip()
                days = int(raw) if raw.isdigit() else 30
            raw_proxy = input('behind a reverse proxy? [Y/n]: ').strip().lower()
            data['trusted_networks'] = []
            data['public_aliases'] = []
            data['session_days'] = max(1, int(days))
            data['trust_proxy'] = raw_proxy not in ('n', 'no')
            data['session_secret'] = data.get('session_secret') or secrets.token_hex(32)
            set_admin_password(data, user, first)
            save_security(data)
            print('written: %s' % SECURITY_FILE)
            print('admin: %s | days: %s | proxy: %s' % (user, data['session_days'], data['trust_proxy']))
        elif args.action == 'user':
            import getpass
            data = load_security()
            if args.user_action == 'list':
                admin = data.get('admin') or {}
                if admin.get('user'):
                    print('%s\tadmin\t(init administrator)' % admin['user'])
                for name, record in sorted((data.get('users') or {}).items()):
                    print('%s\t%s' % (name, record.get('role') or 'user'))
            elif args.user_action == 'add':
                if args.username == (data.get('admin') or {}).get('user'):
                    raise SystemExit('that name is the init administrator; use `admin set-password`')
                password = args.password or getpass.getpass('password for %s: ' % args.username)
                if not password or len(password) < 8:
                    raise SystemExit('password must be at least 8 characters')
                set_user_password(data, args.username, password, role=args.role)
                save_security(data)
                print('account %s (%s) written: %s' % (args.username, args.role, SECURITY_FILE))
            elif args.user_action == 'remove':
                users = data.get('users') or {}
                if args.username not in users:
                    raise SystemExit('no such account: %s' % args.username)
                del users[args.username]
                data['users'] = users
                save_security(data)
                print('removed account %s' % args.username)
        elif args.action == 'audit':
            document_id, rows = access_log_rows(args.db, args.document, limit=args.limit)
            for row in rows:
                print('%s\t%s\t%s\t%s\t%s' % (
                    row['id'], row['document_id'], row['actor'], row['action'], row['created_at']))
            if not rows:
                print('%s: no reads recorded' % document_id)
        elif args.action == 'events':
            rows = audit_events(args.db, limit=args.limit)
            for row in rows:
                print('%s\t%s\t%s\t%s\t%s\t%s' % (
                    row['id'], row['created_at'], row['actor'], row['action'],
                    row['target'], row['detail']))
            if not rows:
                print('no state changes recorded')
        elif args.action == 'admin':
            data = load_security()
            if args.admin_action == 'logout-all':
                data['session_secret'] = secrets.token_hex(32)
                save_security(data)
                print('session secret rotated: %s' % SECURITY_FILE)
                print('all existing login cookies are now invalid')
                return
            if args.admin_action == 'status':
                admin = data.get('admin') or {}
                if not admin:
                    print('no admin account configured')
                else:
                    print('admin user: %s (file: %s)' % (admin.get('user'), SECURITY_FILE))
                    print('trusted networks: %s' % (', '.join(data.get('trusted_networks') or []) or '(none)'))
                    print('session days: %s | trust proxy: %s' % (data.get('session_days'), data.get('trust_proxy')))
                return
            import getpass
            first = getpass.getpass('new password: ')
            second = getpass.getpass('repeat password: ')
            if not first or first != second:
                raise SystemExit('passwords do not match')
            set_admin_password(data, args.user, first)
            save_security(data)
            print('admin account updated: %s' % args.user)
        elif args.action == 'alias':
            print(register_alias(args.db, args.alias_path, args.document_id, args.title, args.project, args.category))
        elif args.action == 'tags':
            with database(args.db) as db:
                if args.tags_action == 'list':
                    for kind, name, count in tagging.list_counts(db):
                        print(f"{kind}\t{count}\t{name}")
                elif args.tags_action == 'reindex':
                    for line in tagging.reindex(db, apply=args.apply):
                        print(line)
                elif args.tags_action == 'type-list':
                    discover_type_tags(db, args.type)
                    for row in db.execute(
                        'SELECT tag_key, label, source, status FROM type_tags WHERE type=? ORDER BY sort_order, label',
                        (args.type,),
                    ):
                        print(f"{args.type}\t{row['tag_key']}\t{row['label']}\t{row['source']}\t{row['status']}")
                elif args.tags_action == 'type-add':
                    label = tagging.normalize_text(args.label)
                    key = tagging.tag_key(args.key or label)
                    if not key or not label:
                        raise ValueError('tag key and label are required')
                    db.execute(
                        'INSERT INTO type_tags(type, tag_key, label, aliases, description, source, status, sort_order) '
                        "VALUES (?, ?, ?, ?, ?, 'manual', 'confirmed', 0) "
                        'ON CONFLICT(type, tag_key) DO UPDATE SET label=excluded.label, '
                        'aliases=excluded.aliases, description=excluded.description, status=excluded.status',
                        (args.type, key, label, args.aliases, args.description),
                    )
                    print(f"{args.type}\t{key}\t{label}\tmanual\tconfirmed")
        elif args.action == 'previews':
            report = previews.rebuild(
                args.db, base_url=args.base_url, force=args.force, only=args.only,
            )
            print(json.dumps(report, ensure_ascii=False))
        elif args.action == 'lost':
            with database(args.db) as db:
                if args.refresh:
                    lifecycle.sweep_missing(db, grace_hours=args.grace_hours)
                items = lifecycle.lost_documents(db)
            if args.paths:
                for item in items:
                    print(item['path'])
            elif args.as_json:
                print(json.dumps({'count': len(items), 'documents': items}, ensure_ascii=False))
            else:
                print('STATE\tDAYS\tNAME\tPATH\tALIAS')
                for item in items:
                    days = '-' if item['days_missing'] is None else str(item['days_missing'])
                    print(f"{item['state']}\t{days}\t{item['name']}\t{item['path']}\t{item['alias'] or '-'}")
        elif args.action == 'lifecycle':
            with database(args.db) as db:
                if args.lifecycle_action == 'status':
                    print(json.dumps(lifecycle.counts(db), ensure_ascii=False))
                    for line in lifecycle.status(db):
                        print(line)
                elif args.lifecycle_action == 'sweep':
                    expired = lifecycle.archive_expired(db)
                    print(json.dumps(expired, ensure_ascii=False))
                elif args.lifecycle_action == 'days':
                    print('updated' if lifecycle.set_days(db, args.document_id, args.days) else 'not found')
                elif args.lifecycle_action == 'archive':
                    print('archived' if lifecycle.archive(db, args.document_id, args.reason) else 'not found')
                elif args.lifecycle_action == 'restore':
                    print('restored' if lifecycle.restore(db, args.document_id) else 'not found')
                elif args.lifecycle_action == 'renew':
                    try:
                        renewed = lifecycle.renew(db, args.document_id, args.days)
                    except ValueError as error:
                        raise SystemExit(str(error))
                    print('renewed' if renewed else 'not found')
                elif args.lifecycle_action == 'sweep-missing':
                    report = lifecycle.sweep_missing(
                        db, grace_hours=args.grace_hours, dry_run=args.dry_run,
                    )
                    report['public_aliases'] = prune_public_aliases(db, dry_run=args.dry_run)
                    report['previews'] = lifecycle.drop_dead_previews(db, dry_run=args.dry_run)
                    report['sites'] = lifecycle.mark_missing_sites(db, dry_run=args.dry_run)
                    print(json.dumps(report, ensure_ascii=False))
        elif args.action == 'ranking':
            with database(args.db) as db:
                if args.ranking_action == 'show':
                    snap = ranking.snapshot(db)
                    for label, pool in (('project', snap['projects']), ('topic', snap['topics'])):
                        for stat in sorted(pool.values(), key=lambda item: ranking.order_key(item, 'score')):
                            pinned = '*' if stat['pinned'] else ''
                            print(
                                f"{label}\t{pinned}{stat['name']}\tdocs={stat['documents']}"
                                f"\tactive={stat['active']}\tstaged={stat['staged']}"
                                f"\tcomments={stat['comments']}\topens={stat['opens']}"
                                f"\tboost={stat['boost']}\tscore={stat['score']:.2f}"
                                f"\t{stat['key']}"
                            )
                elif args.ranking_action == 'weights':
                    path = ranking.save_default_weights()
                    print(path)
                    print(json.dumps(ranking.load_weights(), ensure_ascii=False, indent=2))
                elif args.ranking_action == 'boost':
                    ranking.set_boost(db, args.tag_key, args.value)
                    print('updated')
                elif args.ranking_action == 'pin':
                    ranking.set_pin(db, args.tag_key, True)
                    print('pinned')
                elif args.ranking_action == 'unpin':
                    ranking.set_pin(db, args.tag_key, False)
                    print('unpinned')
                elif args.ranking_action == 'reset':
                    ranking.reset_tag(db, args.tag_key)
                    print('reset')
        elif args.action == 'site-manifest':
            print(create_site_manifest(args.root, args.pages, args.output))
        elif args.action == 'site':
            print(register_site(args.db, args.name, args.root, args.title, args.manifest, args.entry))
        elif args.action == 'mermaid-check':
            raise SystemExit(mermaid_check.run(
                args.paths, max_width=args.max_width, max_height=args.max_height,
                max_columns=args.max_columns, max_rows=args.max_rows,
                allow_vertical=args.allow_vertical, render=not args.no_render))
        else:
            if args.host == '0.0.0.0':
                raise ValueError('bind to a specific LAN interface address')
            allowed = {'{}:{}'.format(args.host, args.port), 'localhost:{}'.format(args.port), '127.0.0.1:{}'.format(args.port)}
            public_url = args.public_url or os.environ.get('LIVEFILE_PUBLIC_URL', '')
            if public_url:
                parsed = urlsplit(public_url)
                if parsed.hostname:
                    allowed.add(parsed.hostname.lower())
                    allowed.add(parsed.netloc.lower())
            extra_hosts = list(args.allow_host) + os.environ.get('LIVEFILE_ALLOW_HOSTS', '').split(',')
            for value in extra_hosts:
                value = value.strip().lower()
                if value:
                    allowed.add(value)
            sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))
            if (os.environ.get('LIVEFILE_PREVIEW_WORKER') or 'on').strip().lower() not in ('off', '0', 'false', 'no'):
                # New documents and changed sources get their catalogue preview
                # without anyone running a rebuild. One daemon thread, small
                # batches, and it never touches the request path.
                worker_base = 'http://{}:{}'.format(
                    '127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host, args.port)
                threading.Thread(
                    target=previews.worker_loop,
                    kwargs={
                        'db_path': args.db,
                        'base_url': worker_base,
                        'interval': float(os.environ.get('LIVEFILE_PREVIEW_INTERVAL', '30')),
                        'batch': int(os.environ.get('LIVEFILE_PREVIEW_BATCH', '5')),
                        'log': lambda message, *rest: print(message % rest if rest else message,
                                                             file=sys.stderr, flush=True),
                    },
                    name='preview-worker', daemon=True,
                ).start()
            from waitress import serve
            serve(create_app(args.db, allowed), host=args.host, port=args.port,
                  threads=max(1, args.threads), connection_limit=100, channel_timeout=30,
                  max_request_body_size=16 * 1024 * 1024, ident='lan-reader')
    except (OSError, ValueError) as exc:
        parser.exit(1, 'error: {}\n'.format(exc))


if __name__ == '__main__':
    main()
