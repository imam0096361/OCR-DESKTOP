from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class ProviderSettings:
    enabled: bool = False
    api_key: str = ""
    model: str = ""
    base_url: str = ""


@dataclass(slots=True)
class AppConfig:
    watch_folders: list[str]
    output_root: str
    watch_interval_seconds: int = 15
    max_image_edge: int = 4200
    pdf_render_scale: float = 2.0
    ocr_mode: str = "local_then_cloud"
    local_ocr_enabled: bool = True
    local_ocr_languages: str = "eng+ben"
    tesseract_path: str = ""
    cloud_fallback_enabled: bool = True
    fallback_confidence_threshold: float = 0.72
    provider_order: list[str] = field(default_factory=lambda: ["openai", "gemini", "openrouter"])
    naming_template: str = "{date}__p{pages:03d}__{slug}"
    image_preprocessing_grayscale: bool = True
    image_preprocessing_autocontrast: bool = True
    image_preprocessing_threshold: bool = False
    openai: ProviderSettings = field(default_factory=lambda: ProviderSettings(model="gpt-5-mini", base_url="https://api.openai.com/v1"))
    gemini: ProviderSettings = field(default_factory=lambda: ProviderSettings(model="gemini-2.5-flash", base_url="https://generativelanguage.googleapis.com/v1beta"))
    openrouter: ProviderSettings = field(default_factory=lambda: ProviderSettings(model="openai/gpt-4.1-mini", base_url="https://openrouter.ai/api/v1"))


@dataclass(slots=True)
class PageResult:
    page_number: int
    raw_text: str
    article_text: str
    confidence: float
    engine_used: str
    image_path: str | None = None
    notes: str = ""


@dataclass(slots=True)
class DocumentResult:
    source_path: Path
    fingerprint: str
    source_type: str
    page_count: int
    output_folder: Path
    raw_text: str
    article_text: str
    engine_used: str
    status: str
    page_results: list[PageResult]
    skip_reason: str = ""
    error: str = ""
    extra: dict[str, Any] = field(default_factory=dict)
