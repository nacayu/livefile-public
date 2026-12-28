"""Document-extension registry for the public edition.

The public edition ships no built-in extensions: the registry stays as a
hook for downstream forks, and `for_document` returns no extension context.
"""
from __future__ import annotations


def for_document(path: str):
    return None


def register(app, db_path) -> None:
    return None
