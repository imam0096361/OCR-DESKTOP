from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fingerprint TEXT UNIQUE NOT NULL,
  source_path TEXT NOT NULL,
  original_name TEXT NOT NULL,
  file_size INTEGER NOT NULL DEFAULT 0,
  modified_ts REAL NOT NULL DEFAULT 0,
  output_folder TEXT NOT NULL,
  source_type TEXT NOT NULL,
  status TEXT NOT NULL,
  page_count INTEGER NOT NULL DEFAULT 0,
  engine_used TEXT NOT NULL DEFAULT '',
  skip_reason TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  raw_text TEXT NOT NULL DEFAULT '',
  article_text TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL,
  page_number INTEGER NOT NULL,
  status TEXT NOT NULL,
  engine_used TEXT NOT NULL DEFAULT '',
  confidence REAL NOT NULL DEFAULT 0,
  raw_text TEXT NOT NULL DEFAULT '',
  article_text TEXT NOT NULL DEFAULT '',
  image_path TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE,
  UNIQUE(document_id, page_number)
);
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER,
  source_path TEXT NOT NULL,
  status TEXT NOT NULL,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT NOT NULL DEFAULT '',
  FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS provider_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER,
  page_id INTEGER,
  provider_name TEXT NOT NULL,
  model TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  status TEXT NOT NULL,
  request_summary TEXT NOT NULL DEFAULT '',
  response_summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY(document_id) REFERENCES documents(id) ON DELETE CASCADE,
  FOREIGN KEY(page_id) REFERENCES pages(id) ON DELETE CASCADE
);
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
  original_name,
  source_path,
  raw_text,
  article_text,
  content='',
  tokenize='unicode61'
);
"""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def has_document(self, fingerprint: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT 1 FROM documents WHERE fingerprint = ?", (fingerprint,)).fetchone()
        return row is not None

    def get_document_by_fingerprint(self, fingerprint: str) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute("SELECT * FROM documents WHERE fingerprint = ?", (fingerprint,)).fetchone()

    def get_document_by_source_state(self, source_path: str, file_size: int, modified_ts: float) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM documents WHERE source_path = ? AND file_size = ? AND modified_ts = ?",
                (source_path, file_size, modified_ts),
            ).fetchone()

    def create_job(self, source_path: str, status: str = "queued", document_id: int | None = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO jobs (document_id, source_path, status) VALUES (?, ?, ?)",
                (document_id, source_path, status),
            )
            self._conn.commit()
        return int(cur.lastrowid)

    def update_job(self, job_id: int, *, status: str, attempt_count: int | None = None, last_error: str = "", finished: bool = False) -> None:
        fields = ["status = ?", "last_error = ?"]
        params: list[Any] = [status, last_error]
        if attempt_count is not None:
            fields.append("attempt_count = ?")
            params.append(attempt_count)
        if finished:
            fields.append("finished_at = CURRENT_TIMESTAMP")
        params.append(job_id)
        with self._lock:
            self._conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", params)
            self._conn.commit()

    def upsert_document(self, payload: dict[str, Any]) -> int:
        with self._lock:
            existing = self._conn.execute("SELECT * FROM documents WHERE fingerprint = ?", (payload["fingerprint"],)).fetchone()
            if existing is None:
                cur = self._conn.execute(
                    """
                    INSERT INTO documents (
                      fingerprint, source_path, original_name, file_size, modified_ts, output_folder, source_type, status,
                      page_count, engine_used, skip_reason, error, raw_text, article_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        payload["fingerprint"],
                        payload["source_path"],
                        payload["original_name"],
                        payload["file_size"],
                        payload["modified_ts"],
                        payload["output_folder"],
                        payload["source_type"],
                        payload["status"],
                        payload["page_count"],
                        payload["engine_used"],
                        payload.get("skip_reason", ""),
                        payload.get("error", ""),
                        payload.get("raw_text", ""),
                        payload.get("article_text", ""),
                    ),
                )
                document_id = int(cur.lastrowid)
            else:
                document_id = int(existing["id"])
                self._conn.execute(
                    """
                    UPDATE documents
                    SET source_path = ?, original_name = ?, file_size = ?, modified_ts = ?, output_folder = ?, source_type = ?, status = ?,
                        page_count = ?, engine_used = ?, skip_reason = ?, error = ?, raw_text = ?, article_text = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        payload["source_path"],
                        payload["original_name"],
                        payload["file_size"],
                        payload["modified_ts"],
                        payload["output_folder"],
                        payload["source_type"],
                        payload["status"],
                        payload["page_count"],
                        payload["engine_used"],
                        payload.get("skip_reason", ""),
                        payload.get("error", ""),
                        payload.get("raw_text", ""),
                        payload.get("article_text", ""),
                        document_id,
                    ),
                )
                self._conn.execute("DELETE FROM pages WHERE document_id = ?", (document_id,))
                self._delete_fts_document(document_id, existing)

            self._conn.execute(
                "INSERT INTO documents_fts(rowid, original_name, source_path, raw_text, article_text) VALUES (?, ?, ?, ?, ?)",
                (
                    document_id,
                    payload["original_name"],
                    payload["source_path"],
                    payload.get("raw_text", ""),
                    payload.get("article_text", ""),
                ),
            )
            self._conn.commit()
        return document_id

    def insert_pages(self, document_id: int, pages: list[dict[str, Any]]) -> None:
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO pages (document_id, page_number, status, engine_used, confidence, raw_text, article_text, image_path, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        document_id,
                        page["page_number"],
                        page["status"],
                        page["engine_used"],
                        page["confidence"],
                        page["raw_text"],
                        page["article_text"],
                        page.get("image_path", ""),
                        page.get("notes", ""),
                    )
                    for page in pages
                ],
            )
            self._conn.commit()

    def record_provider_run(
        self,
        *,
        document_id: int | None,
        page_id: int | None,
        provider_name: str,
        model: str,
        action: str,
        status: str,
        request_summary: str = "",
        response_summary: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO provider_runs (document_id, page_id, provider_name, model, action, status, request_summary, response_summary)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (document_id, page_id, provider_name, model, action, status, request_summary, response_summary),
            )
            self._conn.commit()

    def list_documents(self, limit: int = 200) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM documents ORDER BY updated_at DESC, id DESC LIMIT ?",
                (limit,),
            )
            return list(cur.fetchall())

    def list_pages(self, document_id: int) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM pages WHERE document_id = ? ORDER BY page_number ASC",
                (document_id,),
            )
            return list(cur.fetchall())

    def list_jobs(self, limit: int = 200) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM jobs ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            return list(cur.fetchall())

    def delete_document(self, document_id: int) -> None:
        with self._lock:
            existing = self._conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
            if existing is None:
                return
            self._conn.execute("DELETE FROM pages WHERE document_id = ?", (document_id,))
            self._conn.execute("DELETE FROM provider_runs WHERE document_id = ?", (document_id,))
            self._delete_fts_document(document_id, existing)
            self._conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            self._conn.commit()

    def clear_jobs(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM jobs")
            self._conn.execute("DELETE FROM sqlite_sequence WHERE name = 'jobs'")
            self._conn.commit()

    def reset_archive(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM pages")
            self._conn.execute("DELETE FROM provider_runs")
            self._conn.execute("DELETE FROM jobs")
            self._conn.execute("DELETE FROM documents")
            self._conn.execute("DROP TABLE IF EXISTS documents_fts")
            self._conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('documents', 'pages', 'jobs', 'provider_runs')")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def _delete_fts_document(self, document_id: int, existing: sqlite3.Row) -> None:
        try:
            self._conn.execute(
                "INSERT INTO documents_fts(documents_fts, rowid, original_name, source_path, raw_text, article_text) VALUES('delete', ?, ?, ?, ?, ?)",
                (
                    document_id,
                    existing["original_name"],
                    existing["source_path"],
                    existing["raw_text"],
                    existing["article_text"],
                ),
            )
        except sqlite3.DatabaseError:
            self._conn.execute("DROP TABLE IF EXISTS documents_fts")
            self._conn.executescript(SCHEMA)

    def search_documents(self, query: str, limit: int = 100) -> list[sqlite3.Row]:
        if not query.strip():
            return self.list_documents(limit=limit)
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT d.*
                FROM documents_fts f
                JOIN documents d ON d.id = f.rowid
                WHERE documents_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (query, limit),
            )
            return list(cur.fetchall())
