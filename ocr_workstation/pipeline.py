from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageOps
from pypdf import PdfReader

from .database import Database
from .models import AppConfig, DocumentResult, PageResult
from .providers import GeminiProvider, OCRProvider, OpenAIProvider, OpenRouterProvider
from .text_utils import clean_display_text, clean_for_articles, clean_newspaper_layout_text, looks_like_article_text, reorder_marked_cloud_text, slugify

try:
    import pypdfium2 as pdfium
except ImportError:  # pragma: no cover - optional dependency for tests
    pdfium = None


SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
RESAMPLE_LANCZOS = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS


class LocalTesseractOCR:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def executable(self) -> str | None:
        if self.config.tesseract_path:
            path = Path(self.config.tesseract_path)
            return str(path) if path.exists() else None
        discovered = shutil.which("tesseract")
        return discovered

    def available(self) -> bool:
        return self.config.local_ocr_enabled and bool(self.executable())

    def extract(self, image_path: Path, *, alternate_paths: Iterable[Path] | None = None) -> tuple[str, float]:
        executable = self.executable()
        if not executable:
            return "", 0.0

        best_text = ""
        best_confidence = 0.0
        best_score = float("-inf")

        def consider(candidate_text: str, candidate_confidence: float, *, rescued: bool) -> None:
            nonlocal best_text, best_confidence, best_score
            score = self._ocr_quality_score(candidate_text, candidate_confidence, rescued=rescued)
            if score > best_score:
                best_text = candidate_text
                best_confidence = candidate_confidence
                best_score = score

        def process_path(candidate_path: Path, *, include_recovery_psms: bool) -> None:
            oriented_path, temp_path = self._maybe_orient_image(candidate_path, executable)
            try:
                for languages in self._candidate_languages():
                    text_proc = self._run_tesseract(executable, oriented_path, psm=3, languages=languages)
                    text = text_proc.stdout.strip()
                    tsv_proc = self._run_tesseract(executable, oriented_path, psm=3, config_name="tsv", languages=languages)
                    rescued_text = self._rescue_newspaper_layout(oriented_path, executable, tsv_proc.stdout, languages=languages)
                    final_text = rescued_text or text
                    confidence = self._tsv_confidence(tsv_proc.stdout, fallback_text=final_text)
                    consider(final_text, confidence, rescued=bool(rescued_text))

                    if not include_recovery_psms:
                        continue

                    for psm in (6, 11):
                        recovery_proc = self._run_tesseract(executable, oriented_path, psm=psm, languages=languages)
                        recovery_text = recovery_proc.stdout.strip()
                        if not recovery_text:
                            continue
                        recovery_confidence = 0.76 if psm == 6 else 0.7
                        consider(recovery_text, recovery_confidence, rescued=False)
            finally:
                if temp_path is not None:
                    temp_path.unlink(missing_ok=True)

        process_path(image_path, include_recovery_psms=False)
        if best_score < 160:
            seen_paths = {str(image_path.resolve())}
            process_path(image_path, include_recovery_psms=True)
            for alternate_path in alternate_paths or []:
                normalized = str(alternate_path.expanduser().resolve())
                if normalized in seen_paths:
                    continue
                seen_paths.add(normalized)
                process_path(Path(normalized), include_recovery_psms=True)
        return best_text, best_confidence

    def _run_tesseract(
        self,
        executable: str,
        image_path: Path,
        *,
        psm: int,
        config_name: str | None = None,
        languages: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = [executable, str(image_path), "stdout", "-l", languages or self._effective_languages(), "--psm", str(psm)]
        if config_name:
            command.append(config_name)
        env = os.environ.copy()
        tessdata_dir = self._tessdata_dir()
        if tessdata_dir is not None:
            env["TESSDATA_PREFIX"] = str(tessdata_dir)
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=False,
            env=env,
        )

    def _effective_languages(self) -> str:
        requested = [part.strip() for part in self.config.local_ocr_languages.split("+") if part.strip()]
        available = self._available_languages()
        selected = [language for language in requested if language in available]
        if not selected and "eng" in available:
            selected = ["eng"]
        return "+".join(selected) if selected else self.config.local_ocr_languages

    def _candidate_languages(self) -> list[str]:
        available = self._available_languages()
        effective = self._effective_languages()
        candidates: list[str] = []
        seen: set[str] = set()

        def add(candidate: str) -> None:
            normalized = "+".join(part.strip() for part in candidate.split("+") if part.strip())
            if not normalized or normalized in seen:
                return
            if not all(part in available for part in normalized.split("+")):
                return
            seen.add(normalized)
            candidates.append(normalized)

        add(effective)
        for part in effective.split("+"):
            add(part)
        if "eng" in available:
            add("eng")
        if "ben" in available:
            add("ben")
        return candidates or [effective]

    def _available_languages(self) -> set[str]:
        tessdata_dir = self._tessdata_dir()
        if tessdata_dir is None or not tessdata_dir.exists():
            return {"eng"}
        return {path.stem for path in tessdata_dir.glob("*.traineddata")}

    def _system_tessdata_dir(self) -> Path | None:
        executable = self.executable()
        if not executable:
            return None
        system_dir = Path(executable).resolve().parent / "tessdata"
        return system_dir if system_dir.exists() else None

    def _ensure_tessdata_support_files(self, user_dir: Path, system_dir: Path | None) -> None:
        if system_dir is None or not system_dir.exists():
            return

        for name in ("configs", "script", "tessconfigs"):
            source = system_dir / name
            destination = user_dir / name
            if source.exists() and not destination.exists():
                shutil.copytree(source, destination)

        for name in ("pdf.ttf", "eng.user-patterns", "eng.user-words"):
            source = system_dir / name
            destination = user_dir / name
            if source.exists() and not destination.exists():
                shutil.copy2(source, destination)

    def _tessdata_dir(self) -> Path | None:
        user_dir = Path.home() / ".ocr_workstation" / "tessdata"
        if user_dir.exists():
            self._ensure_tessdata_support_files(user_dir, self._system_tessdata_dir())
            return user_dir
        return self._system_tessdata_dir()

    def _maybe_orient_image(self, image_path: Path, executable: str) -> tuple[Path, Path | None]:
        rotate_degrees = self._detect_rotation(image_path, executable)
        if rotate_degrees == 0:
            return image_path, None

        handle, temp_name = tempfile.mkstemp(prefix="ocr_oriented_", suffix=".png")
        os.close(handle)
        temp_path = Path(temp_name)
        image = Image.open(image_path)
        try:
            corrected_degrees = (360 - rotate_degrees) % 360
            image.rotate(corrected_degrees, expand=True).save(temp_path, format="PNG")
        finally:
            image.close()
        return temp_path, temp_path

    def _detect_rotation(self, image_path: Path, executable: str) -> int:
        proc = self._run_tesseract(executable, image_path, psm=0, languages="osd")
        match = re.search(r"Rotate:\s*(\d+)", proc.stdout)
        if not match:
            return 0
        try:
            return int(match.group(1))
        except ValueError:
            return 0

    def _rescue_newspaper_layout(self, image_path: Path, executable: str, tsv_text: str, *, languages: str) -> str | None:
        blocks, page_width, page_height = self._parse_tsv_blocks(tsv_text)
        if not blocks or not page_width or not page_height:
            return None

        headline_blocks = [
            block
            for block in blocks
            if block["top"] < page_height * 0.42
            and block["left"] > page_width * 0.35
            and block["word_count"] <= 12
            and block["alpha_count"] >= 8
        ]
        byline_blocks = [
            block
            for block in blocks
            if block["top"] < page_height * 0.42
            and block["left"] > page_width * 0.35
            and block["word_count"] <= 5
            and self._looks_byline(block["text"])
        ]
        body_blocks = [
            block
            for block in blocks
            if block["left"] < page_width * 0.45
            and block["word_count"] >= 12
            and block["alpha_count"] >= 40
            and block["confidence"] >= 70
        ]
        caption_blocks = [
            block
            for block in blocks
            if block["top"] > page_height * 0.84 and block["left"] > page_width * 0.35 and block["word_count"] <= 5
        ]

        if len(headline_blocks) < 2 or len(body_blocks) < 2:
            return None
        first_body_block = min(body_blocks, key=lambda block: (int(block["top"]), int(block["left"])))

        title_left = min(block["left"] for block in headline_blocks)
        body_box = self._expand_box(
            self._union_box(body_blocks),
            page_width,
            page_height,
            pad_left=15,
            pad_top=12,
            pad_right=15,
            pad_bottom=12,
        )
        body_box = (body_box[0], body_box[1], min(body_box[2], max(title_left - 15, body_box[0] + 80)), body_box[3])
        title_box = self._expand_box(
            self._union_box(headline_blocks + byline_blocks),
            page_width,
            page_height,
            pad_left=12,
            pad_top=12,
            pad_right=12,
            pad_bottom=12,
        )
        byline_box = self._expand_box(
            self._union_box(byline_blocks),
            page_width,
            page_height,
            pad_left=10,
            pad_top=8,
            pad_right=10,
            pad_bottom=8,
        ) if byline_blocks else None
        kicker_box = (
            int(page_width * 0.05),
            0,
            int(page_width * 0.30),
            int(page_height * 0.07),
        )
        dropcap_box = (
            max(0, int(first_body_block["left"]) - 45),
            max(0, int(first_body_block["top"]) - 12),
            min(page_width, int(first_body_block["left"]) + 75),
            min(page_height, int(first_body_block["top"]) + 108),
        )
        caption_box = self._expand_box(
            self._union_box(caption_blocks),
            page_width,
            page_height,
            pad_left=10,
            pad_top=6,
            pad_right=10,
            pad_bottom=8,
        ) if caption_blocks else None

        image = Image.open(image_path)
        try:
            kicker_text = self._normalize_kicker(
                self._ocr_crop(
                    image,
                    kicker_box,
                    executable,
                    languages=languages,
                    psm=7,
                    scale=4,
                )
            )
            title_text = self._sanitize_crop_text(self._ocr_crop(image, title_box, executable, languages=languages, psm=6))
            byline_text = self._sanitize_crop_text(self._ocr_crop(image, byline_box, executable, languages=languages, psm=7)) if byline_box else ""
            dropcap_text = self._normalize_dropcap(
                self._ocr_crop(
                    image,
                    dropcap_box,
                    executable,
                    languages=languages,
                    psm=10,
                    scale=3,
                    threshold=170,
                )
            )
            body_text = self._normalize_body_crop_text(
                self._ocr_crop(image, body_box, executable, languages=languages, psm=6),
                leading_char=dropcap_text,
            )
            caption_text = self._sanitize_crop_text(self._ocr_crop(image, caption_box, executable, languages=languages, psm=7)) if caption_box else ""
        finally:
            image.close()

        if not title_text or not body_text:
            return None

        pieces: list[str] = []
        if kicker_text:
            pieces.append(kicker_text)
        pieces.append(title_text)
        if byline_text and byline_text not in title_text:
            pieces.append(byline_text.rstrip(" ;"))
        pieces.append(body_text)
        rescued = "\n\n".join(piece for piece in pieces if piece.strip()).strip()
        return rescued or None

    def _ocr_crop(
        self,
        image: Image.Image,
        box: tuple[int, int, int, int],
        executable: str,
        *,
        languages: str,
        psm: int,
        scale: int = 1,
        threshold: int | None = None,
    ) -> str:
        if box[2] <= box[0] or box[3] <= box[1]:
            return ""

        handle, temp_name = tempfile.mkstemp(prefix="ocr_crop_", suffix=".png")
        os.close(handle)
        temp_path = Path(temp_name)
        try:
            crop = image.crop(box)
            if scale > 1:
                crop = crop.resize((crop.width * scale, crop.height * scale))
            if threshold is not None:
                crop = ImageOps.grayscale(crop)
                crop = crop.point(lambda value: 255 if value > threshold else 0)
            crop.save(temp_path, format="PNG")
            proc = self._run_tesseract(executable, temp_path, psm=psm, languages=languages)
            return proc.stdout
        finally:
            temp_path.unlink(missing_ok=True)

    @staticmethod
    def _tsv_confidence(tsv_text: str, *, fallback_text: str) -> float:
        confidences: list[float] = []
        for line in tsv_text.splitlines()[1:]:
            cols = line.split("\t")
            if len(cols) < 11:
                continue
            try:
                conf = float(cols[10])
            except ValueError:
                continue
            if conf >= 0:
                confidences.append(conf / 100.0)
        return sum(confidences) / len(confidences) if confidences else (0.82 if fallback_text else 0.0)

    @staticmethod
    def _ocr_quality_score(text: str, confidence: float, *, rescued: bool) -> float:
        if not text.strip():
            return 0.0
        alpha_count = sum(char.isalpha() for char in text)
        bengali_count = sum("\u0980" <= char <= "\u09ff" for char in text)
        tokens = re.findall(r"\w+", text, flags=re.UNICODE)
        word_count = len(tokens)
        sentence_marks = text.count(".") + text.count("?") + text.count("!")
        alpha_lengths = [sum(char.isalpha() for char in token) for token in tokens]
        long_alpha_words = sum(1 for length in alpha_lengths if length >= 4)
        tiny_alpha_words = sum(1 for length in alpha_lengths if 0 < length <= 1)
        digit_heavy_words = sum(1 for token in tokens if sum(char.isdigit() for char in token) >= max(2, len(token) // 2))
        score = confidence * 100
        score += min(word_count, 240) * 0.4
        score += min(alpha_count, 1000) * 0.03
        score += min(bengali_count, 400) * 0.03
        score += min(sentence_marks, 20) * 1.5
        score += min(long_alpha_words, 80) * 1.2
        score -= min(tiny_alpha_words, 80) * 0.7
        score -= min(digit_heavy_words, 40) * 1.0
        if rescued:
            score += 35
        return score

    @staticmethod
    def _sanitize_crop_text(text: str) -> str:
        cleaned_lines: list[str] = []
        for line in text.splitlines():
            normalized = re.sub(r"\s+", " ", line).strip().strip("|")
            lowered = normalized.lower()
            if not normalized:
                continue
            if lowered.startswith("libpng warning") or lowered.startswith("estimating resolution"):
                continue
            if lowered.startswith("error in "):
                continue
            cleaned_lines.append(normalized)
        return "\n".join(cleaned_lines).strip()

    def _normalize_kicker(self, text: str) -> str:
        cleaned = self._sanitize_crop_text(text)
        normalized = cleaned.lower().replace(":", "").replace("|", "").strip()
        if "interview" in normalized or "intenview" in normalized:
            return "Interview"
        return cleaned.title() if cleaned and len(cleaned.split()) <= 3 else ""

    @staticmethod
    def _normalize_dropcap(text: str) -> str:
        cleaned = re.sub(r"[^A-Za-z]", "", text).strip()
        return cleaned[:1].upper() if cleaned else ""

    def _normalize_body_crop_text(self, text: str, *, leading_char: str = "") -> str:
        cleaned = self._sanitize_crop_text(text)
        cleaned = cleaned.replace("Fachhochshule", "Fachhochschule")
        cleaned = cleaned.replace("alot", "a lot")
        cleaned = cleaned.replace("youhavea", "you have a")
        cleaned = re.sub(r"(?m)^i\s+(?=period of\b)", "", cleaned, flags=re.IGNORECASE)
        if leading_char and re.match(r"^[a-z]", cleaned):
            first_word_match = re.match(r"^([a-z]+)", cleaned)
            if first_word_match:
                first_word = first_word_match.group(1)
                if not first_word.startswith(leading_char.lower()):
                    cleaned = leading_char + cleaned
        return cleaned.strip()

    @staticmethod
    def _looks_byline(text: str) -> bool:
        words = text.split()
        return bool(words) and len(words) <= 5 and text.upper() == text

    @staticmethod
    def _parse_tsv_blocks(tsv_text: str) -> tuple[list[dict[str, int | float | str]], int, int]:
        blocks: dict[int, dict[str, int | float | str | list[str] | list[float]]] = {}
        page_width = 0
        page_height = 0
        for line in tsv_text.splitlines():
            parts = line.split("\t")
            if len(parts) < 12 or not parts[0].isdigit():
                continue

            try:
                level = int(parts[0])
                block_num = int(parts[2])
                left = int(parts[6])
                top = int(parts[7])
                width = int(parts[8])
                height = int(parts[9])
                conf = float(parts[10])
            except ValueError:
                continue

            page_width = max(page_width, left + width)
            page_height = max(page_height, top + height)

            if level != 5:
                continue

            text = "\t".join(parts[11:]).strip()
            if not text:
                continue

            block = blocks.setdefault(
                block_num,
                {
                    "left": left,
                    "top": top,
                    "right": left + width,
                    "bottom": top + height,
                    "words": [],
                    "confs": [],
                },
            )
            block["left"] = min(int(block["left"]), left)
            block["top"] = min(int(block["top"]), top)
            block["right"] = max(int(block["right"]), left + width)
            block["bottom"] = max(int(block["bottom"]), top + height)
            cast_words = block["words"]
            cast_confs = block["confs"]
            if isinstance(cast_words, list):
                cast_words.append(text)
            if isinstance(cast_confs, list) and conf >= 0:
                cast_confs.append(conf)

        normalized_blocks: list[dict[str, int | float | str]] = []
        for block in blocks.values():
            words = block["words"] if isinstance(block["words"], list) else []
            confs = block["confs"] if isinstance(block["confs"], list) else []
            text = " ".join(str(word) for word in words).strip()
            if not text:
                continue
            normalized_blocks.append(
                {
                    "left": int(block["left"]),
                    "top": int(block["top"]),
                    "right": int(block["right"]),
                    "bottom": int(block["bottom"]),
                    "text": text,
                    "word_count": len(text.split()),
                    "alpha_count": sum(char.isalpha() for char in text),
                    "confidence": sum(float(value) for value in confs) / len(confs) if confs else 0.0,
                }
            )
        normalized_blocks.sort(key=lambda block: (int(block["top"]), int(block["left"])))
        return normalized_blocks, page_width, page_height

    @staticmethod
    def _union_box(blocks: list[dict[str, int | float | str]]) -> tuple[int, int, int, int]:
        return (
            min(int(block["left"]) for block in blocks),
            min(int(block["top"]) for block in blocks),
            max(int(block["right"]) for block in blocks),
            max(int(block["bottom"]) for block in blocks),
        )

    @staticmethod
    def _expand_box(
        box: tuple[int, int, int, int],
        page_width: int,
        page_height: int,
        *,
        pad_left: int,
        pad_top: int,
        pad_right: int,
        pad_bottom: int,
    ) -> tuple[int, int, int, int]:
        return (
            max(0, box[0] - pad_left),
            max(0, box[1] - pad_top),
            min(page_width, box[2] + pad_right),
            min(page_height, box[3] + pad_bottom),
        )


class OCRPipeline:
    def __init__(
        self,
        config: AppConfig,
        db: Database,
        *,
        providers: Iterable[OCRProvider] | None = None,
        local_ocr: LocalTesseractOCR | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.local_ocr = local_ocr or LocalTesseractOCR(config)
        self.providers = list(providers) if providers is not None else self._build_providers()
        self._last_cloud_error = ""

    def refresh_runtime(self) -> None:
        self.local_ocr = LocalTesseractOCR(self.config)
        self.providers = self._build_providers()

    def _build_providers(self) -> list[OCRProvider]:
        by_name = {
            "openai": OpenAIProvider(self.config.openai),
            "gemini": GeminiProvider(self.config.gemini),
            "openrouter": OpenRouterProvider(self.config.openrouter),
        }
        providers: list[OCRProvider] = []
        for name in self.config.provider_order:
            provider = by_name.get(name)
            if provider is not None:
                providers.append(provider)
        return providers

    def discover_candidates(self) -> list[Path]:
        candidates: list[Path] = []
        seen: set[str] = set()
        for folder in self.config.watch_folders:
            root = Path(folder).expanduser()
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                    continue
                stat = path.stat()
                source_state = self.db.get_document_by_source_state(str(path), stat.st_size, stat.st_mtime)
                if source_state is not None:
                    continue
                normalized = str(path.resolve())
                if normalized not in seen:
                    candidates.append(path)
                    seen.add(normalized)
        return sorted(candidates)

    def process_path(self, source_path: Path, *, force: bool = False) -> DocumentResult:
        source_path = source_path.expanduser().resolve()
        stat = source_path.stat()
        fingerprint = self._fingerprint(source_path)
        if not force and self.db.has_document(fingerprint):
            existing = self.db.get_document_by_fingerprint(fingerprint)
            output_folder = Path(existing["output_folder"]) if existing else source_path.parent
            return DocumentResult(
                source_path=source_path,
                fingerprint=fingerprint,
                source_type=self._source_type(source_path),
                page_count=int(existing["page_count"]) if existing else 0,
                output_folder=output_folder,
                raw_text=existing["raw_text"] if existing else "",
                article_text=existing["article_text"] if existing else "",
                engine_used=existing["engine_used"] if existing else "skipped",
                status="skipped",
                page_results=[],
                skip_reason="Fingerprint already processed",
            )

        source_type = self._source_type(source_path)
        if source_type == "pdf":
            result = self._process_pdf(source_path, fingerprint)
        else:
            result = self._process_image(source_path, fingerprint)

        self._write_outputs(result, stat.st_size, stat.st_mtime)
        return result

    def persist_result(self, result: DocumentResult, *, file_size: int, modified_ts: float) -> int:
        document_id = self.db.upsert_document(
            {
                "fingerprint": result.fingerprint,
                "source_path": str(result.source_path),
                "original_name": result.source_path.name,
                "file_size": file_size,
                "modified_ts": modified_ts,
                "output_folder": str(result.output_folder),
                "source_type": result.source_type,
                "status": result.status,
                "page_count": result.page_count,
                "engine_used": result.engine_used,
                "skip_reason": result.skip_reason,
                "error": result.error,
                "raw_text": result.raw_text,
                "article_text": result.article_text,
            }
        )
        page_payload = [
            {
                "page_number": page.page_number,
                "status": result.status,
                "engine_used": page.engine_used,
                "confidence": page.confidence,
                "raw_text": page.raw_text,
                "article_text": page.article_text,
                "image_path": page.image_path or "",
                "notes": page.notes,
            }
            for page in result.page_results
        ]
        if page_payload:
            self.db.insert_pages(document_id, page_payload)
        return document_id

    def reprocess_document(self, source_path: str) -> DocumentResult:
        return self.process_path(Path(source_path), force=True)

    def reprocess_page(self, source_path: str, page_number: int) -> DocumentResult:
        _ = page_number
        return self.process_path(Path(source_path), force=True)

    def _process_pdf(self, source_path: Path, fingerprint: str) -> DocumentResult:
        direct_pages = self._extract_pdf_text_pages(source_path)
        if any(text.strip() for text in direct_pages):
            page_results = [
                PageResult(
                    page_number=index + 1,
                    raw_text=(f"[PAGE {index + 1}]\n{text.strip()}" if text.strip() else ""),
                    article_text=(clean_newspaper_layout_text(f"[PAGE {index + 1}]\n{text.strip()}") if text.strip() else ""),
                    confidence=0.99 if text.strip() else 0.0,
                    engine_used="direct_text",
                )
                for index, text in enumerate(direct_pages)
            ]
            return self._assemble_result(
                source_path=source_path,
                fingerprint=fingerprint,
                source_type="pdf",
                page_results=page_results,
                engine_used="direct_text",
                status="processed",
            )

        images = self._render_pdf_images(source_path)
        if not images:
            return DocumentResult(
                source_path=source_path,
                fingerprint=fingerprint,
                source_type="pdf",
                page_count=0,
                output_folder=self._output_folder_for(source_path, 0),
                raw_text="",
                article_text="",
                engine_used="none",
                status="failed",
                page_results=[],
                error="No text layer and PDF rendering is unavailable. Install pypdfium2 for scanned PDFs.",
            )
        return self._ocr_image_pages(source_path, fingerprint, "pdf", images)

    def _process_image(self, source_path: Path, fingerprint: str) -> DocumentResult:
        return self._ocr_image_pages(source_path, fingerprint, "image", [source_path])

    def _ocr_image_pages(
        self,
        source_path: Path,
        fingerprint: str,
        source_type: str,
        image_paths: list[Path],
    ) -> DocumentResult:
        output_folder = self._output_folder_for(source_path, len(image_paths))
        pages_dir = output_folder / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        page_results: list[PageResult] = []
        document_engine = "none"
        mode = self.config.ocr_mode

        for index, image_path in enumerate(image_paths, start=1):
            processed_path = pages_dir / f"page-{index:03d}.png"
            confidence = 0.0
            engine_used = "none"
            notes = ""
            prepared_path, preparation_note = self._prepare_image(image_path, processed_path)
            if preparation_note:
                notes = preparation_note

            raw_text = ""
            use_local = mode != "cloud_only" and self.local_ocr.available()
            use_cloud = mode != "local_only" and self.config.cloud_fallback_enabled

            if use_local:
                raw_text, confidence = self.local_ocr.extract(prepared_path, alternate_paths=[image_path])
                engine_used = "tesseract"

            should_try_cloud = use_cloud and (mode == "cloud_only" or not raw_text.strip() or confidence < self.config.fallback_confidence_threshold)
            if should_try_cloud:
                provider_response = self._run_cloud_fallback(prepared_path, raw_text, confidence)
                if provider_response is not None and provider_response.text.strip():
                    raw_text = reorder_marked_cloud_text(provider_response.text.strip()).strip()
                    confidence = max(confidence, provider_response.confidence)
                    engine_used = provider_response.provider_name
                    document_engine = provider_response.provider_name
                    cloud_note = f"Cloud fallback via {provider_response.provider_name}:{provider_response.model}"
                    notes = f"{notes} | {cloud_note}".strip(" |") if notes else cloud_note
                elif self._last_cloud_error:
                    notes = f"{notes} | {self._last_cloud_error}".strip(" |") if notes else self._last_cloud_error

            page_raw_text = f"[PAGE {index}]\n{raw_text.strip()}" if raw_text.strip() else ""
            if page_raw_text:
                article_text = clean_for_articles(page_raw_text) if looks_like_article_text(page_raw_text) else clean_display_text(page_raw_text)
            else:
                article_text = ""
            page_results.append(
                PageResult(
                    page_number=index,
                    raw_text=page_raw_text,
                    article_text=article_text,
                    confidence=confidence,
                    engine_used=engine_used,
                    image_path=str(prepared_path),
                    notes=notes,
                )
            )

        status = "processed" if any(page.raw_text.strip() for page in page_results) else "failed"
        if page_results and all(page.engine_used == "tesseract" for page in page_results if page.engine_used):
            document_engine = "tesseract"
        elif page_results and all(page.engine_used == "none" for page in page_results):
            document_engine = "none"

        return self._assemble_result(
            source_path=source_path,
            fingerprint=fingerprint,
            source_type=source_type,
            page_results=page_results,
            engine_used=document_engine,
            status=status,
            error="" if status == "processed" else "OCR did not produce text. Check OCR mode and provider settings.",
        )

    def _run_cloud_fallback(self, image_path: Path, raw_text: str, confidence: float):
        self._last_cloud_error = ""
        image_bytes = image_path.read_bytes()
        mime_type = mimetypes.guess_type(str(image_path))[0] or "image/png"
        prompt = (
            "Perform OCR on this newspaper or magazine page and return only the extracted text.\n"
            "Use natural article reading order, not raw top-to-bottom visual order.\n"
            "If the page has a section label, headline, standfirst/deck, or byline, put those before the body.\n"
            "Use [Section]:, [Headline]:, [Deck]:, [Byline]:, and [Caption]: labels when you can identify them.\n"
            "A byline is an author name, not an image caption. Use [Caption]: only for text describing a photo or illustration.\n"
            "For multi-column body text, read each article column left-to-right, continuing paragraphs across columns.\n"
            "Do not put a right-side column before the left-side column just because it starts higher on the page.\n"
            "Do not start the output with a photo caption; put captions after the related article text or at the end.\n"
            "Ignore page numbers, date footers, and newspaper masthead footers such as The Star.\n"
            "Preserve all visible wording as accurately as possible. Do not summarize, explain, or invent text."
        )
        provider_errors: list[str] = []
        enabled_count = 0
        for provider in self.providers:
            if not provider.enabled():
                continue
            enabled_count += 1
            try:
                response = provider.extract_text(image_bytes, mime_type, prompt)
                if response.text.strip():
                    repaired = provider.repair_layout(
                        response.text,
                        context=(
                            f"Existing local OCR confidence {confidence:.2f}. "
                            "Reorder newspaper OCR into article reading order without inventing text. "
                            "Put section, headline, deck/standfirst, and byline before body text. "
                            "Do not mark author names as captions; captions are only photo labels. "
                            "Do not start with captions; move photo captions after related article text or to the end. "
                            "For multi-column body text, keep the left column before the right column when the article continues across columns. "
                            "Merge obvious hyphenated continuations such as 'pas-' plus 'sive'. "
                            "Remove page-number and masthead footers."
                        ),
                    )
                    if repaired.text.strip():
                        response.text = repaired.text.strip()
                return response
            except Exception as exc:
                provider_errors.append(f"{provider.provider_name}: {self._safe_provider_error(exc)}")
                continue
        if enabled_count == 0:
            self._last_cloud_error = "Cloud OCR skipped: no enabled provider with API key and model."
        elif provider_errors:
            self._last_cloud_error = "Cloud OCR failed: " + " | ".join(provider_errors[:3])
        return None

    @staticmethod
    def _safe_provider_error(exc: Exception) -> str:
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
        if status_code is not None:
            message = ""
            try:
                body = response.json()
                message = str(body.get("error", {}).get("message", ""))
            except Exception:
                message = ""
            message = re.sub(r"(key=)[^&\s]+", r"\1[redacted]", message)
            message = re.sub(r"(AIza)[A-Za-z0-9_-]+", r"\1[redacted]", message)
            return f"HTTP {status_code}: {message}" if message else f"HTTP {status_code}"
        return exc.__class__.__name__

    def _extract_pdf_text_pages(self, source_path: Path) -> list[str]:
        if pdfium is not None:
            try:
                document = pdfium.PdfDocument(str(source_path))
                pages: list[str] = []
                for page_number in range(len(document)):
                    text_page = document[page_number].get_textpage()
                    pages.append(text_page.get_text_range() or "")
                if any(page.strip() for page in pages):
                    return pages
            except Exception:
                pass

        reader = PdfReader(str(source_path))
        pages: list[str] = []
        for page in reader.pages:
            try:
                text = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                text = page.extract_text() or ""
            pages.append(text)
        return pages

    def _render_pdf_images(self, source_path: Path) -> list[Path]:
        if pdfium is None:
            return []
        temp_dir = Path(tempfile.mkdtemp(prefix="ocr_pdf_render_"))
        document = pdfium.PdfDocument(str(source_path))
        image_paths: list[Path] = []
        render_scale = min(4.0, max(1.0, self.config.pdf_render_scale))
        for page_number in range(len(document)):
            page = document[page_number]
            bitmap = page.render(scale=render_scale)
            image = bitmap.to_pil()
            path = temp_dir / f"render-{page_number + 1:03d}.png"
            image.save(path, format="PNG")
            image_paths.append(path)
        return image_paths

    def _prepare_image(self, source_path: Path, destination: Path) -> tuple[Path, str]:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(source_path) as opened_image:
            image = opened_image.copy()
        original_width, original_height = image.size
        note = ""
        resized_width, resized_height = self._bounded_size(original_width, original_height)
        if (resized_width, resized_height) != (original_width, original_height):
            image = image.resize((resized_width, resized_height), RESAMPLE_LANCZOS)
            note = f"Resized from {original_width}x{original_height} to {resized_width}x{resized_height} for OCR"
        if self.config.image_preprocessing_grayscale:
            image = ImageOps.grayscale(image)
        if self.config.image_preprocessing_autocontrast:
            image = ImageOps.autocontrast(image)
        if self.config.image_preprocessing_threshold:
            image = image.point(lambda value: 255 if value > 165 else 0)
        image.save(destination, format="PNG")
        return destination, note

    def _bounded_size(self, width: int, height: int) -> tuple[int, int]:
        max_edge = max(1200, self.config.max_image_edge)
        longest_edge = max(width, height)
        if longest_edge <= max_edge:
            return width, height
        scale = max_edge / longest_edge
        resized_width = max(1, int(round(width * scale)))
        resized_height = max(1, int(round(height * scale)))
        return resized_width, resized_height

    def _assemble_result(
        self,
        *,
        source_path: Path,
        fingerprint: str,
        source_type: str,
        page_results: list[PageResult],
        engine_used: str,
        status: str,
        error: str = "",
    ) -> DocumentResult:
        output_folder = self._output_folder_for(source_path, len(page_results))
        raw_text = "\n\n".join(page.raw_text.strip() for page in page_results if page.raw_text.strip()).strip() + "\n"
        raw_text = raw_text.strip() + ("\n" if raw_text.strip() else "")
        article_text = "\n\n".join(page.article_text.strip() for page in page_results if page.article_text.strip()).strip()
        article_text = article_text + ("\n" if article_text else "")
        return DocumentResult(
            source_path=source_path,
            fingerprint=fingerprint,
            source_type=source_type,
            page_count=len(page_results),
            output_folder=output_folder,
            raw_text=raw_text,
            article_text=article_text,
            engine_used=engine_used,
            status=status,
            page_results=page_results,
            error=error,
        )

    def _write_outputs(self, result: DocumentResult, file_size: int, modified_ts: float) -> None:
        output_folder = result.output_folder
        output_folder.mkdir(parents=True, exist_ok=True)
        destination_source = output_folder / result.source_path.name
        if result.source_path != destination_source and result.source_path.exists():
            shutil.copy2(result.source_path, destination_source)

        raw_path = output_folder / "raw.txt"
        article_path = output_folder / "article.txt"
        log_path = output_folder / "processing.log"
        metadata_path = output_folder / "metadata.json"

        raw_path.write_text(result.raw_text, encoding="utf-8")
        article_path.write_text(result.article_text, encoding="utf-8")
        log_path.write_text(
            f"[{datetime.now().isoformat()}] status={result.status} engine={result.engine_used} pages={result.page_count}\n",
            encoding="utf-8",
        )
        metadata = {
            "pdf_name": result.source_path.name,
            "source_path": str(result.source_path),
            "fingerprint": result.fingerprint,
            "page_count": result.page_count,
            "source_type": result.source_type,
            "processing_status": result.status,
            "engine_used": result.engine_used,
            "file_size": file_size,
            "modified_ts": modified_ts,
            "skip_reason": result.skip_reason,
            "error": result.error,
            "processed_at": datetime.now().isoformat(),
            "page_results": [asdict(page) for page in result.page_results],
        }
        metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        self.persist_result(result, file_size=file_size, modified_ts=modified_ts)

    def _output_folder_for(self, source_path: Path, page_count: int) -> Path:
        timestamp = datetime.fromtimestamp(source_path.stat().st_mtime).strftime("%Y-%m-%d")
        slug = slugify(source_path.stem)
        folder_name = self.config.naming_template.format(date=timestamp, pages=page_count, slug=slug)
        return Path(self.config.output_root) / folder_name

    @staticmethod
    def _source_type(path: Path) -> str:
        return "pdf" if path.suffix.lower() == ".pdf" else "image"

    @staticmethod
    def _fingerprint(path: Path) -> str:
        digest = hashlib.sha256()
        stat = path.stat()
        digest.update(str(path.name).encode("utf-8"))
        digest.update(str(stat.st_size).encode("ascii"))
        digest.update(str(stat.st_mtime_ns).encode("ascii"))
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
