"""Shared test setup for the public edition.

Every test client is signed in as the administrator: the public edition has
no anonymous mode and no trusted networks, so tests log in through the real
/login form once per client. The account-gate behaviour itself (anonymous
visitors, self-registration, regular vs admin) is covered separately by
tests/test_public_accounts.py, which builds its own clients.
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ADMIN_USER = 'admin'
ADMIN_PASSWORD = 'secret'


@pytest.fixture(autouse=True)
def _reset_write_buckets():
    # Write rate limits live in a process-global bucket keyed by actor; the
    # whole suite shares the 'admin' actor, so buckets must not leak between
    # tests (in production one process serves real traffic, where the shared
    # bucket is the point).
    import server

    server._WRITE_BUCKETS.clear()
    yield
    server._WRITE_BUCKETS.clear()


@pytest.fixture(autouse=True)
def _test_security(tmp_path, monkeypatch):
    import server

    monkeypatch.setattr(server, 'SECURITY_FILE', tmp_path / 'security.json')
    data = server.load_security()
    server.set_admin_password(data, ADMIN_USER, ADMIN_PASSWORD)
    data['session_secret'] = 'test-secret'
    server.save_security(data)
    yield


@pytest.fixture(autouse=True)
def _auto_login(monkeypatch):
    from flask import Flask

    original = Flask.test_client

    def logged_in_client(self, *args, **kwargs):
        client = original(self, *args, **kwargs)
        page = client.get('/login')
        match = re.search(r'name="csrf" value="([^"]+)"', page.get_data(as_text=True))
        if match:
            client.post('/login', data={
                'user': ADMIN_USER, 'password': ADMIN_PASSWORD, 'csrf': match.group(1)})
        return client

    monkeypatch.setattr(Flask, 'test_client', logged_in_client)
    yield
