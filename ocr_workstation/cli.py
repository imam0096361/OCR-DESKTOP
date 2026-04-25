from __future__ import annotations

import argparse
from pathlib import Path

from .config import DEFAULT_CONFIG_PATH, load_config
from .database import Database
from .pipeline import OCRPipeline, SUPPORTED_SUFFIXES


def process_target(target: Path, config_path: Path | None = None) -> int:
    config = load_config(config_path or DEFAULT_CONFIG_PATH)
    db = Database(Path(config.output_root) / "ocr_workstation.sqlite3")
    pipeline = OCRPipeline(config, db)

    if target.is_dir():
        paths = sorted([path for path in target.rglob("*") if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES])
    else:
        paths = [target]

    if not paths:
        print(f"No supported files found in {target}")
        return 1

    for path in paths:
        result = pipeline.process_path(path)
        print(f"{result.status.upper()}: {path.name} -> {result.output_folder}")
        if result.error:
            print(f"  error: {result.error}")
    db.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process PDFs and images through the OCR workstation pipeline.")
    parser.add_argument("target", help="PDF/image file or folder to process")
    parser.add_argument("--config", help="Optional config.json path", default=None)
    args = parser.parse_args(argv)
    return process_target(Path(args.target).expanduser().resolve(), Path(args.config).expanduser().resolve() if args.config else None)


if __name__ == "__main__":
    raise SystemExit(main())
