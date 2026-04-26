from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .models import AppConfig, ProviderSettings


DEFAULT_CONFIG_DIR = Path.home() / ".ocr_workstation"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"
DEFAULT_OUTPUT_ROOT = str(DEFAULT_CONFIG_DIR / "output")


def default_config() -> AppConfig:
    return AppConfig(
        watch_folders=[str(Path.home() / "Downloads" / "ocr")],
        output_root=DEFAULT_OUTPUT_ROOT,
    )


def _provider_from_payload(payload: dict[str, object] | None, fallback: ProviderSettings) -> ProviderSettings:
    payload = payload or {}
    return ProviderSettings(
        enabled=bool(payload.get("enabled", fallback.enabled)),
        api_key=str(payload.get("api_key", fallback.api_key)),
        model=str(payload.get("model", fallback.model)),
        base_url=str(payload.get("base_url", fallback.base_url)),
    )


def load_config(path: Path | None = None) -> AppConfig:
    config_path = path or DEFAULT_CONFIG_PATH
    if not config_path.exists():
        config = default_config()
        save_config(config, config_path)
        return config

    payload = json.loads(config_path.read_text(encoding="utf-8-sig"))
    base = default_config()
    return AppConfig(
        watch_folders=list(payload.get("watch_folders", base.watch_folders)),
        output_root=str(payload.get("output_root", base.output_root)),
        watch_interval_seconds=int(payload.get("watch_interval_seconds", base.watch_interval_seconds)),
        max_image_edge=int(payload.get("max_image_edge", base.max_image_edge)),
        pdf_render_scale=float(payload.get("pdf_render_scale", base.pdf_render_scale)),
        ocr_mode=str(payload.get("ocr_mode", base.ocr_mode)),
        local_ocr_enabled=bool(payload.get("local_ocr_enabled", base.local_ocr_enabled)),
        local_ocr_languages=str(payload.get("local_ocr_languages", base.local_ocr_languages)),
        tesseract_path=str(payload.get("tesseract_path", base.tesseract_path)),
        cloud_fallback_enabled=bool(payload.get("cloud_fallback_enabled", base.cloud_fallback_enabled)),
        fallback_confidence_threshold=float(payload.get("fallback_confidence_threshold", base.fallback_confidence_threshold)),
        provider_order=list(payload.get("provider_order", base.provider_order)),
        naming_template=str(payload.get("naming_template", base.naming_template)),
        image_preprocessing_grayscale=bool(payload.get("image_preprocessing_grayscale", base.image_preprocessing_grayscale)),
        image_preprocessing_autocontrast=bool(payload.get("image_preprocessing_autocontrast", base.image_preprocessing_autocontrast)),
        image_preprocessing_threshold=bool(payload.get("image_preprocessing_threshold", base.image_preprocessing_threshold)),
        openai=_provider_from_payload(payload.get("openai"), base.openai),
        gemini=_provider_from_payload(payload.get("gemini"), base.gemini),
        openrouter=_provider_from_payload(payload.get("openrouter"), base.openrouter),
    )


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    config_path = path or DEFAULT_CONFIG_PATH
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_dict = asdict(config)
    config_path.write_text(json.dumps(config_dict, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(config.output_root).mkdir(parents=True, exist_ok=True)
    return config_path
