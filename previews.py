"""Generated first-page previews for the document catalogue.

Previews are a cache, not a document copy: the original file stays the only
source of truth.  Each preview is keyed by document id and validated against
the source mtime and size.  Regenerate with ``lf previews rebuild``.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

CHROME = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
PDFTOPPM = shutil.which("pdftoppm")
FFMPEG = shutil.which("ffmpeg")
SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")
DEFAULT_MERMAID_ROOT = Path.home() / ".local" / "share" / "livefile" / "mermaid"

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".ico"}
VIDEOS = {".mp4", ".webm"}
PDF = {".pdf"}
OFFICE = {".pptx", ".ppt"}
BROWSER_EXTS = {
    ".html", ".htm", ".md", ".markdown", ".txt", ".json", ".jsonl", ".csv",
    ".tsv", ".yaml", ".yml", ".xml", ".py", ".sh", ".toml", ".ini", ".log",
} | IMAGES


def preview_dir(db_path) -> Path:
    path = Path(db_path).expanduser().parent / "previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


def image_for(db_path, document_id: str) -> Path:
    return preview_dir(db_path) / f"{document_id}.png"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stamp(source: Path) -> tuple[int, int]:
    stat = source.stat()
    return stat.st_mtime_ns, stat.st_size


def _valid_cache(source: str | None, row) -> bool:
    """True when a preview row is ready and still matches its source file."""
    if row["status"] != "ready" or not row["image_path"] or not source:
        return False
    try:
        mtime_ns, size = _stamp(Path(source))
    except OSError:
        return False
    if mtime_ns != row["source_mtime_ns"] or size != row["source_size"]:
        return False
    return Path(row["image_path"]).is_file()


def available_map(db) -> dict[str, bool]:
    """Return document ids whose preview exists and matches the source."""
    paths = {row["id"]: row["path"] for row in db.execute("SELECT id, path FROM documents")}
    ready: dict[str, bool] = {}
    for row in db.execute(
        "SELECT document_id, image_path, source_mtime_ns, source_size, status FROM previews"
    ):
        if _valid_cache(paths.get(row["document_id"]), row):
            ready[row["document_id"]] = True
    return ready


def missing(db_path, limit: int | None = None, skip_unreadable: bool = False,
            retry_after: float | None = None) -> list[str]:
    """Document ids without a valid preview, ordered by name then id.

    A preview is missing when it was never generated, is not ``ready``, its
    image file is gone, or the source mtime/size no longer matches.  ``limit``
    caps the number of ids returned for incremental publishing.

    ``skip_unreadable`` drops documents whose source file no longer exists, and
    ``retry_after`` (seconds) drops documents whose last attempt failed that
    recently.  The background worker uses both so a permanently broken document
    cannot block the queue.
    """
    if limit is not None and limit <= 0:
        return []
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    try:
        rows = db.execute(
            "SELECT d.id AS id, d.path AS path, d.name AS name, "
            "p.image_path AS image_path, p.source_mtime_ns AS source_mtime_ns, "
            "p.source_size AS source_size, p.status AS status, p.updated_at AS updated_at "
            "FROM documents d LEFT JOIN previews p ON p.document_id = d.id "
            "ORDER BY d.name, d.id"
        ).fetchall()
    finally:
        db.close()
    cutoff = None
    if retry_after is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=float(retry_after))
    result: list[str] = []
    for row in rows:
        if _valid_cache(row["path"], row):
            continue
        if skip_unreadable and not os.path.exists(row["path"]):
            continue
        if cutoff is not None and row["status"] == "error" and row["updated_at"]:
            try:
                attempted = datetime.fromisoformat(str(row["updated_at"]))
            except ValueError:
                attempted = None
            if attempted is not None:
                if attempted.tzinfo is None:
                    attempted = attempted.replace(tzinfo=timezone.utc)
                if attempted > cutoff:
                    continue
        result.append(row["id"])
        if limit is not None and len(result) >= limit:
            break
    return result


# Environment keys the preview tools legitimately need. Everything else in
# ``os.environ`` (credentials, tokens, ...) is withheld so a
# captured page or a converter process cannot read it.
_PREVIEW_ENV_KEYS = (
    "PATH", "HOME", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP",
)


def _base_env() -> dict[str, str]:
    """Return a minimal environment for preview subprocesses."""
    env = {key: os.environ[key] for key in _PREVIEW_ENV_KEYS if key in os.environ}
    env.setdefault("PATH", os.defpath)
    env.setdefault("HOME", "/tmp")
    return env


def _run(command: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, capture_output=True, text=True, timeout=timeout, env=_base_env(),
    )


def _chrome_shot(url: str, output: Path) -> None:
    if not CHROME:
        raise RuntimeError("google-chrome is not installed")
    profile = tempfile.mkdtemp(prefix="lf-preview-chrome-")
    try:
        result = _run([
            CHROME, "--headless=new", "--no-sandbox", "--disable-gpu",
            "--disable-dev-shm-usage", "--hide-scrollbars", "--no-first-run",
            "--disable-extensions", "--force-device-scale-factor=1",
            f"--user-data-dir={profile}", "--window-size=640,400",
            "--virtual-time-budget=4000", "--run-all-compositor-stages-before-draw",
            f"--screenshot={output}", url,
        ], timeout=60)
        if not output.is_file() or output.stat().st_size == 0:
            detail = (result.stderr or result.stdout or "").strip()[-300:]
            raise RuntimeError(f"chrome produced no screenshot: {detail}")
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def _pdf_shot(source: Path, output: Path) -> None:
    if not PDFTOPPM:
        raise RuntimeError("pdftoppm is not installed")
    with tempfile.TemporaryDirectory(prefix="lf-preview-pdf-") as tmp:
        prefix = Path(tmp) / "page"
        result = _run([PDFTOPPM, "-f", "1", "-l", "1", "-singlefile",
                       "-scale-to", "640", "-png", str(source), str(prefix)])
        generated = Path(str(prefix) + ".png")
        if not generated.is_file() or generated.stat().st_size == 0:
            detail = (result.stderr or result.stdout or "").strip()[-300:]
            raise RuntimeError(f"pdftoppm produced no image: {detail}")
        shutil.move(str(generated), str(output))


def _video_shot(source: Path, output: Path) -> None:
    if not FFMPEG:
        raise RuntimeError("ffmpeg is not installed")
    for seek in ("1", "0"):
        result = _run([FFMPEG, "-y", "-loglevel", "error", "-ss", seek,
                       "-i", str(source), "-frames:v", "1",
                       "-vf", "scale=640:-2", str(output)])
        if output.is_file() and output.stat().st_size > 0:
            return
    detail = (result.stderr or result.stdout or "").strip()[-300:]
    raise RuntimeError(f"ffmpeg produced no frame: {detail}")


def _office_shot(source: Path, output: Path) -> None:
    if not SOFFICE:
        raise RuntimeError("libreoffice is not installed")
    with tempfile.TemporaryDirectory(prefix="lf-preview-office-") as tmp:
        profile = Path(tmp) / "lo"
        result = _run([SOFFICE, "--headless", "--norestore",
                       f"-env:UserInstallation=file://{profile}",
                       "--convert-to", "pdf", "--outdir", tmp, str(source)], timeout=120)
        pdf = Path(tmp) / (source.stem + ".pdf")
        if not pdf.is_file():
            detail = (result.stderr or result.stdout or "").strip()[-300:]
            raise RuntimeError(f"libreoffice produced no pdf: {detail}")
        _pdf_shot(pdf, output)


def preview_account() -> tuple[str, str]:
    """The dedicated local account used to screenshot rendered pages.

    The public edition requires a login for every page, so browser previews
    need an account of their own. Set LIVEFILE_PREVIEW_USER and
    LIVEFILE_PREVIEW_PASSWORD (a regular account is enough); without them,
    browser-rendered previews are skipped and other preview kinds still work.
    """
    return ((os.environ.get("LIVEFILE_PREVIEW_USER") or "").strip(),
            os.environ.get("LIVEFILE_PREVIEW_PASSWORD") or "")


def _redact(text, secret: str) -> str:
    text = str(text)
    return text.replace(secret, "***") if secret else text


def _preview_identity() -> tuple[str, str]:
    """User/password for the screenshot request, from the environment only.

    The password is never placed on a command line, stored in the database
    or written to a log.
    """
    user, password = preview_account()
    if not user or not password:
        raise RuntimeError(
            "browser previews need a preview account: set "
            "LIVEFILE_PREVIEW_USER and LIVEFILE_PREVIEW_PASSWORD"
        )
    return user, password


def _version_key(path: Path) -> tuple[int, ...]:
    parts = path.parent.parent.name.lstrip("v").split(".")
    return tuple(int(part) if part.isdigit() else 0 for part in parts)


def _node_binary() -> str:
    configured = (os.environ.get("LIVEFILE_NODE") or "").strip()
    if configured and Path(configured).is_file():
        return configured
    nvm = sorted(
        Path.home().glob(".nvm/versions/node/*/bin/node"),
        key=_version_key, reverse=True,
    )
    for candidate in nvm:
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("node")
    if found:
        return found
    raise RuntimeError("Node.js is not available; set LIVEFILE_NODE to capture previews")


def _mermaid_roots() -> list[Path]:
    """Directories that may hold the Mermaid install and its Puppeteer."""
    roots: list[Path] = []
    mmdc = (os.environ.get("LIVEFILE_MMDC") or "").strip()
    if mmdc:
        roots.append(Path(mmdc).expanduser().resolve().parent)
    config = (os.environ.get("LIVEFILE_MMDC_CONFIG") or "").strip()
    if config:
        roots.append(Path(config).expanduser().resolve().parent)
    roots.append(DEFAULT_MERMAID_ROOT)
    return roots


def _puppeteer_modules() -> Path | None:
    for root in _mermaid_roots():
        modules = root / "node_modules"
        if (modules / "puppeteer").is_dir() or (modules / "puppeteer-core").is_dir():
            return root
    return None


def _capture_script() -> Path:
    return Path(__file__).with_name("preview_capture.js")


def _chrome_executable(root: Path) -> str | None:
    config = (os.environ.get("LIVEFILE_MMDC_CONFIG") or "").strip()
    path = Path(config).expanduser() if config else root / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    executable = data.get("executablePath") if isinstance(data, dict) else None
    if isinstance(executable, str) and executable:
        return executable
    return CHROME


def _puppeteer_shot(url: str, output: Path) -> None:
    """Screenshot through the Chrome bundled with the Mermaid/Puppeteer install.

    The preview account credentials are passed in the child environment so
    they never appear in argv, exceptions or logs.
    """
    user, secret = _preview_identity()
    root = _puppeteer_modules()
    if root is None:
        raise RuntimeError(
            "Puppeteer is not available under the livefile Mermaid install; "
            "previews cannot be captured without it"
        )
    node = _node_binary()
    script = _capture_script()
    if not script.is_file():
        raise RuntimeError(f"preview capture script is missing: {script.name}")
    env = {
        **_base_env(),
        "LIVEFILE_PREVIEW_NODE_MODULES": str(root),
        "LIVEFILE_PREVIEW_CAPTURE_USER": user,
        "LIVEFILE_PREVIEW_CAPTURE_SECRET": secret,
    }
    chrome = _chrome_executable(root)
    if chrome:
        env["LIVEFILE_PREVIEW_CHROME"] = chrome
    try:
        result = subprocess.run(
            [node, str(script), url, str(output)],
            capture_output=True, text=True, timeout=120, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"puppeteer screenshot failed: {_redact(exc, secret)}") from None
    if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        raw = (result.stderr or result.stdout or "").strip()
        detail = _redact(raw, secret)[-300:]
        raise RuntimeError(f"puppeteer produced no screenshot: {detail}")


def _browser_shot(url: str, output: Path) -> None:
    # Every page requires a login in the public edition, so the plain
    # unauthenticated Chrome shot would only ever capture the login page.
    _puppeteer_shot(url, output)


def _generate(db_path, base_url: str, document) -> str:
    source = Path(document["path"])
    suffix = source.suffix.lower()
    output = image_for(db_path, document["id"])
    with tempfile.TemporaryDirectory(prefix="lf-preview-") as tmp:
        target = Path(tmp) / "preview.png"
        if suffix in PDF:
            _pdf_shot(source, target)
        elif suffix in OFFICE:
            _office_shot(source, target)
        elif suffix in VIDEOS:
            _video_shot(source, target)
        elif suffix in BROWSER_EXTS:
            url = f"{base_url.rstrip('/')}/render/{document['id']}/{quote(document['name'])}"
            _browser_shot(url, target)
        else:
            return "unsupported"
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError("preview generator produced an empty file")
        os.replace(str(target), str(output))
    return "ready"


def build_one(db, db_path, base_url: str, document, force: bool = False) -> tuple[str, str]:
    source = Path(document["path"])
    try:
        mtime_ns, size = _stamp(source)
    except OSError as exc:
        _record(db, document["id"], 0, 0, None, "error", str(exc))
        return "error", str(exc)
    prior = db.execute("SELECT * FROM previews WHERE document_id=?", (document["id"],)).fetchone()
    if (not force and prior and prior["status"] == "ready"
            and prior["source_mtime_ns"] == mtime_ns and prior["source_size"] == size
            and prior["image_path"] and Path(prior["image_path"]).is_file()):
        return "skip", str(prior["image_path"])
    try:
        status = _generate(db_path, base_url, document)
        if status == "unsupported":
            _record(db, document["id"], mtime_ns, size, None, "unsupported", "no preview for this format")
            return "unsupported", source.suffix
        _record(db, document["id"], mtime_ns, size, str(image_for(db_path, document["id"])), "ready", None)
        return "ready", str(image_for(db_path, document["id"]))
    except Exception as exc:  # noqa: BLE001 - report per document, keep the batch going
        _record(db, document["id"], mtime_ns, size, None, "error", str(exc)[:500])
        return "error", str(exc)[:300]


def _record(db, document_id, mtime_ns, size, image_path, status, error) -> None:
    db.execute(
        "INSERT INTO previews(document_id,source_mtime_ns,source_size,image_path,status,error,updated_at) "
        "VALUES(?,?,?,?,?,?,?) ON CONFLICT(document_id) DO UPDATE SET "
        "source_mtime_ns=excluded.source_mtime_ns,source_size=excluded.source_size,"
        "image_path=excluded.image_path,status=excluded.status,error=excluded.error,"
        "updated_at=excluded.updated_at",
        (document_id, int(mtime_ns), int(size), image_path, status, error, _now()),
    )
    db.commit()


def rebuild(db_path, base_url: str = "http://127.0.0.1:5191", force: bool = False,
            only: str | None = None) -> dict:
    preview_dir(db_path)
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    try:
        query = "SELECT id, path, name FROM documents"
        params: tuple = ()
        if only:
            query += " WHERE id=?"
            params = (only,)
        query += " ORDER BY name"
        documents = db.execute(query, params).fetchall()
        report = {"ready": 0, "skip": 0, "error": 0, "unsupported": 0}
        for document in documents:
            action, detail = build_one(db, db_path, base_url, document, force=force)
            report[action] = report.get(action, 0) + 1
            print(f"{action}\t{document['name']}\t{detail}", flush=True)
        return report
    finally:
        db.close()


def _document(db, document_id):
    return db.execute(
        "SELECT id, path, name FROM documents WHERE id=?", (document_id,)
    ).fetchone()


def build_many(db_path, base_url: str, document_ids, force: bool = False) -> dict:
    """Build previews for ``document_ids`` without aborting on one failure.

    Each id is looked up and passed to :func:`build_one`.  Unknown ids and
    generation errors are counted and listed under ``failed``; the rest of the
    batch still runs.
    """
    report = {"ready": 0, "skip": 0, "error": 0, "unsupported": 0, "failed": []}
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    try:
        for document_id in document_ids:
            try:
                document = _document(db, document_id)
                if document is None:
                    action, detail = "error", f"document not found: {document_id}"
                else:
                    action, detail = build_one(
                        db, db_path, base_url, document, force=force)
            except Exception as exc:  # noqa: BLE001 - one failure must not stop the batch
                action, detail = "error", str(exc)[:300]
            report[action] = report.get(action, 0) + 1
            if action == "error":
                report["failed"].append({"id": document_id, "error": detail})
        return report
    finally:
        db.close()


def build_for_document(db_path, base_url: str, document_id: str,
                       force: bool = False) -> tuple[str, str]:
    """Build one document's preview and report errors as a tuple.

    This is the entry point for callers such as publish that must not fail
    because a screenshot did not work.
    """
    try:
        db = sqlite3.connect(str(db_path), timeout=30)
        db.row_factory = sqlite3.Row
        try:
            document = _document(db, document_id)
            if document is None:
                return "error", f"document not found: {document_id}"
            return build_one(db, db_path, base_url, document, force=force)
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001 - publish must not crash on a preview failure
        return "error", str(exc)[:300]


# --- background worker --------------------------------------------------------
def worker_cycle(db_path, base_url, batch=5, retry_after=1800.0):
    """Build up to ``batch`` missing or stale previews and return the report.

    Documents whose source is gone are skipped, and a document that just failed
    waits ``retry_after`` seconds before it is tried again.
    """
    ids = missing(db_path, limit=batch, skip_unreadable=True, retry_after=retry_after)
    if not ids:
        return {'ready': 0, 'skip': 0, 'error': 0, 'unsupported': 0, 'failed': []}
    return build_many(db_path, base_url, ids)


def worker_loop(db_path, base_url, interval=30.0, batch=5, stop=None, log=None):
    """Keep filling missing previews until ``stop`` is set.

    New documents and changed sources are picked up by the same cache check the
    portal uses, so nothing has to be published twice. The loop sleeps between
    cycles and never raises into the server.
    """
    import threading
    stop = stop or threading.Event()
    while not stop.is_set():
        try:
            report = worker_cycle(db_path, base_url, batch=batch)
            if log and (report.get('ready') or report.get('error')):
                log('preview worker: ready=%s error=%s', report.get('ready'), report.get('error'))
        except Exception as error:  # noqa: BLE001 - the worker must never kill the server
            if log:
                log('preview worker failed: %s', error)
        stop.wait(interval)
