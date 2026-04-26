from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image

from ocr_workstation.config import default_config
from ocr_workstation.database import Database
from ocr_workstation.pipeline import OCRPipeline
from ocr_workstation.providers.base import OCRProvider, ProviderResponse
from ocr_workstation.text_utils import clean_newspaper_layout_text


def build_text_pdf(path: Path, text: str) -> None:
    objects: list[bytes] = []

    def add_object(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    add_object(b"<< /Type /Catalog /Pages 2 0 R >>")
    add_object(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
    add_object(page)
    stream = f"BT /F1 18 Tf 40 120 Td ({text}) Tj ET".encode("utf-8")
    add_object(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream")
    add_object(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    header = b"%PDF-1.4\n"
    chunks = [header]
    offsets = [0]
    current = len(header)
    for index, body in enumerate(objects, start=1):
        obj = f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        offsets.append(current)
        chunks.append(obj)
        current += len(obj)
    xref_start = current
    xref = [f"xref\n0 {len(objects) + 1}\n".encode("ascii"), b"0000000000 65535 f \n"]
    for offset in offsets[1:]:
        xref.append(f"{offset:010d} 00000 n \n".encode("ascii"))
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode("ascii")
    path.write_bytes(b"".join(chunks + xref + [trailer]))


class FakeLocalOCR:
    def __init__(self, text: str, confidence: float) -> None:
        self.text = text
        self.confidence = confidence

    def available(self) -> bool:
        return True

    def extract(self, image_path: Path, *, alternate_paths=None) -> tuple[str, float]:
        _ = image_path, alternate_paths
        return self.text, self.confidence


class FakeProvider(OCRProvider):
    provider_name = "fakecloud"

    def enabled(self) -> bool:
        return True

    def extract_text(self, image_bytes: bytes, mime_type: str, prompt: str) -> ProviderResponse:
        _ = image_bytes, mime_type, prompt
        return ProviderResponse(text="Cloud OCR repaired text", model="fake-model", provider_name=self.provider_name, confidence=0.91)

    def repair_layout(self, raw_text: str, context: str = "") -> ProviderResponse:
        _ = context
        return ProviderResponse(text=raw_text, model="fake-model", provider_name=self.provider_name, confidence=0.91)

    def classify_document(self, raw_text: str, context: str = "") -> ProviderResponse:
        _ = raw_text, context
        return ProviderResponse(text="newspaper", model="fake-model", provider_name=self.provider_name, confidence=0.91)


def make_pipeline(tmp_path: Path, *, local_ocr=None, providers=None) -> tuple[OCRPipeline, Database]:
    config = default_config()
    config.output_root = str(tmp_path / "out")
    config.watch_folders = [str(tmp_path / "watch")]
    db = Database(Path(config.output_root) / "ocr_workstation.sqlite3")
    pipeline = OCRPipeline(config, db, local_ocr=local_ocr, providers=providers)
    return pipeline, db


def test_text_pdf_uses_direct_extraction(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    pdf = watch / "sample.pdf"
    build_text_pdf(pdf, "Hello OCR")

    pipeline, db = make_pipeline(tmp_path)
    result = pipeline.process_path(pdf)

    assert result.status == "processed"
    assert result.engine_used == "direct_text"
    assert "Hello OCR" in result.raw_text
    assert (result.output_folder / "article.txt").exists()
    db.close()


def test_image_uses_local_ocr(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    image_path = watch / "page.png"
    Image.new("RGB", (200, 100), "white").save(image_path)

    pipeline, db = make_pipeline(tmp_path, local_ocr=FakeLocalOCR("Local OCR text", 0.88), providers=[])
    result = pipeline.process_path(image_path)

    assert result.status == "processed"
    assert result.engine_used == "tesseract"
    assert "Local OCR text" in result.raw_text
    db.close()


def test_low_confidence_image_uses_fallback_provider(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    image_path = watch / "page.png"
    Image.new("RGB", (200, 100), "white").save(image_path)

    pipeline, db = make_pipeline(
        tmp_path,
        local_ocr=FakeLocalOCR("", 0.0),
        providers=[FakeProvider()],
    )
    result = pipeline.process_path(image_path)

    assert result.status == "processed"
    assert result.engine_used == "fakecloud"
    assert "Cloud OCR repaired text" in result.raw_text
    db.close()


def test_already_processed_file_is_skipped(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    image_path = watch / "page.png"
    Image.new("RGB", (200, 100), "white").save(image_path)

    pipeline, db = make_pipeline(tmp_path, local_ocr=FakeLocalOCR("Local OCR text", 0.88), providers=[])
    first = pipeline.process_path(image_path)
    second = pipeline.process_path(image_path)

    assert first.status == "processed"
    assert second.status == "skipped"
    assert second.skip_reason == "Fingerprint already processed"
    db.close()


def test_search_returns_indexed_documents(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    pdf = watch / "sample.pdf"
    build_text_pdf(pdf, "Bangladesh OCR Archive")

    pipeline, db = make_pipeline(tmp_path)
    result = pipeline.process_path(pdf)
    assert result.status == "processed"

    rows = db.search_documents("Bangladesh")
    assert rows
    assert rows[0]["original_name"] == "sample.pdf"
    db.close()


def test_prepare_image_downscales_large_inputs(tmp_path: Path) -> None:
    watch = tmp_path / "watch"
    watch.mkdir()
    image_path = watch / "huge.png"
    Image.new("RGB", (8000, 4000), "white").save(image_path)

    pipeline, db = make_pipeline(tmp_path, local_ocr=FakeLocalOCR("Local OCR text", 0.88), providers=[])
    pipeline.config.max_image_edge = 3000
    prepared_path, note = pipeline._prepare_image(image_path, tmp_path / "prepared.png")

    with Image.open(prepared_path) as prepared:
        assert max(prepared.size) == 3000
    assert "Resized from 8000x4000 to 3000x1500" in note
    db.close()


def test_newspaper_layout_cleaner_keeps_headline_byline_body_together() -> None:
    raw = """[PAGE 1]
Tarique on Time’s
list of 100 most
influentials

STAFF CORRESPONDENT

Bangladesh Prime
Minister Tarique
Rahman has been featured on
Time magazine’s list.

SEE PAGE 2 COL 1
"""
    cleaned = clean_newspaper_layout_text(raw)
    assert "Tarique on Time’s list of 100 most influentials" in cleaned
    assert "STAFF CORRESPONDENT" in cleaned
    assert "Bangladesh Prime Minister Tarique Rahman has been featured on Time magazine’s list." in cleaned
    assert "SEE PAGE 2 COL 1" in cleaned
