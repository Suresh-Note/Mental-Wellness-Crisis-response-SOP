"""Local SQLite archive of verified report bundles, scoped to an output folder."""

from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3


DATABASE = "runs.sqlite3"
DOCUMENTS = ("sop_manual.md", "evidence_report.md", "references.md")
SUMMARY = "review_summary.json"


def database_path(output: Path) -> Path:
    """Keep the project archive beside outputs/, and custom exports self-contained."""
    directory = output.resolve()
    if directory.name == "outputs":
        return directory.parent / DATABASE
    return directory / DATABASE


def read_bundle(directory):
    return {name: (directory / name).read_bytes() for name in (*DOCUMENTS, SUMMARY)}


def verify_bundle(files):
    summary = json.loads(files[SUMMARY])
    if not isinstance(summary, dict) or summary.get("report_schema_version") != 1:
        raise ValueError("Unsupported or missing report schema version")
    hashes = summary.get("report_sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(DOCUMENTS):
        raise ValueError("Review summary must contain checksums for all three reports")
    for name in DOCUMENTS:
        if hashlib.sha256(files[name]).hexdigest() != hashes[name]:
            raise ValueError(f"Checksum mismatch for {name}")
    return summary


@contextmanager
def database(output):
    path = database_path(output)
    try:
        with closing(sqlite3.connect(path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS runs (
                        run_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                        case_name TEXT NOT NULL, provider TEXT NOT NULL, status TEXT NOT NULL
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS reports (
                        run_id TEXT REFERENCES runs(run_id), name TEXT NOT NULL,
                        content BLOB NOT NULL, PRIMARY KEY (run_id, name)
                    )
                """)
                yield connection
    except sqlite3.Error as error:
        raise OSError(f"Could not access {path}: {error}") from error


def archive_bundle(connection, run_id, files):
    summary = verify_bundle(files)
    if summary.get("run_id") != run_id:
        raise ValueError("Run ID does not match the report folder")
    fields = ("created_at", "case", "provider", "status")
    if not all(isinstance(summary.get(field), str) for field in fields):
        raise ValueError("Incomplete run metadata")
    inserted = connection.execute(
        "INSERT INTO runs VALUES (?, ?, ?, ?, ?) ON CONFLICT(run_id) DO NOTHING",
        (run_id, *(summary[field] for field in fields)),
    )
    if inserted.rowcount:
        connection.executemany(
            "INSERT INTO reports (run_id, name, content) VALUES (?, ?, ?)",
            ((run_id, name, content) for name, content in files.items()),
        )
    else:
        archived = dict(connection.execute(
            "SELECT name, content FROM reports WHERE run_id = ?", (run_id,)
        ))
        if archived != files:
            raise ValueError("Run ID already belongs to a different archived report bundle")


def saved_runs(output: Path):
    if not output.is_dir() and not database_path(output).is_file():
        return []
    with database(output) as connection:
        known = {row["run_id"] for row in connection.execute("SELECT run_id FROM runs")}
        for path in output.glob("*/review_summary.json"):
            directory = path.parent
            if directory.name in known or directory.suffix == ".partial" or directory.is_symlink():
                continue
            try:
                archive_bundle(connection, directory.name, read_bundle(directory))
            except (ValueError, OSError):
                continue
        return connection.execute("""
            SELECT run_id, created_at, case_name AS "case", provider, status
            FROM runs ORDER BY created_at DESC, run_id DESC
        """).fetchall()


def load_saved_run(directory: Path):
    with database(directory.parent) as connection:
        files = dict(connection.execute(
            "SELECT name, content FROM reports WHERE run_id = ?", (directory.name,)
        ))
    summary = verify_bundle(files)
    if directory.exists() and read_bundle(directory) != files:
        raise ValueError("Exported files differ from the archived run")
    return summary, files
