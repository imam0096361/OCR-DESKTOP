# OCR Workstation

Local-first Windows desktop OCR workstation for high-volume PDFs and images.

## What It Does
- Watches one or more folders for new PDFs and images
- Skips files that were already processed
- Creates one output folder per document using `YYYY-MM-DD__p###__slug`
- Produces both `raw.txt` and cleaned `article.txt`
- Stores document/page/job/provider metadata in SQLite with FTS search
- Supports local OCR first, with optional cloud fallback via OpenAI, Gemini, or OpenRouter

## Current Local OCR Strategy
- Text PDFs: direct extraction with `pypdf`
- Scanned PDFs: render pages with `pypdfium2`, then OCR
- Images: OCR directly
- Local OCR engine: external `tesseract.exe` if installed
- Cloud fallback: only when local OCR is unavailable or low confidence

## Install
```powershell
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
```

If you want local OCR for scanned PDFs/images, install Tesseract and set the path in the app settings if it is not already on `PATH`.

## Run The Desktop App
```powershell
.venv\Scripts\python main.py
```

## Run Headless Processing
```powershell
.venv\Scripts\python extract_newspaper_pdf_text.py "$HOME\Downloads\ocr"
```

## App Data
Default config path:
- `%USERPROFILE%\.ocr_workstation\config.json`

Default output root:
- `%USERPROFILE%\.ocr_workstation\output`

Database:
- `%USERPROFILE%\.ocr_workstation\output\ocr_workstation.sqlite3`

## Main UI Areas
- `Inbox / Queue`
- `Processed Files`
- `Search`
- `Settings`

## Notes
- `Reprocess Selected Page` currently reruns the full document for consistency, then refreshes page data.
- Provider keys and models are configured in the Settings tab.
