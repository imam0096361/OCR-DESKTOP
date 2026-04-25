from __future__ import annotations

from pathlib import Path

from ocr_workstation.database import Database


def test_database_job_lifecycle(tmp_path: Path) -> None:
    db = Database(tmp_path / "ocr.sqlite3")
    job_id = db.create_job("C:/fake/file.pdf")
    db.update_job(job_id, status="done", attempt_count=1, finished=True)
    jobs = db.list_jobs()
    assert jobs[0]["status"] == "done"
    assert jobs[0]["attempt_count"] == 1
    db.close()
