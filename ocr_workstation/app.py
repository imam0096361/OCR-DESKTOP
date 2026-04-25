from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .config import DEFAULT_CONFIG_PATH, load_config
from .database import Database
from .main_window import MainWindow
from .pipeline import OCRPipeline
from .watcher import ProcessingWorker


def main() -> int:
    config = load_config(DEFAULT_CONFIG_PATH)
    database_path = Path(config.output_root) / "ocr_workstation.sqlite3"
    db = Database(database_path)
    pipeline = OCRPipeline(config, db)

    app = QApplication(sys.argv)
    app.setApplicationName("OCR Workstation")
    worker = ProcessingWorker(pipeline, db)
    window = MainWindow(config, db, worker)
    worker.start()
    window.show()
    code = app.exec()
    db.close()
    return code
