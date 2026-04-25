from __future__ import annotations

import base64

import requests

from ..models import ProviderSettings
from .base import OCRProvider, ProviderResponse


class GeminiProvider(OCRProvider):
    provider_name = "gemini"

    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def enabled(self) -> bool:
        return self.settings.enabled and bool(self.settings.api_key and self.settings.model)

    def _url(self) -> str:
        return f"{self.settings.base_url.rstrip('/')}/models/{self.settings.model}:generateContent?key={self.settings.api_key}"

    def extract_text(self, image_bytes: bytes, mime_type: str, prompt: str) -> ProviderResponse:
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image_bytes).decode("ascii")}},
                    ]
                }
            ]
        }
        response = requests.post(self._url(), json=payload, timeout=120)
        response.raise_for_status()
        body = response.json()
        text = self._extract_text(body)
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))

    def repair_layout(self, raw_text: str, context: str = "") -> ProviderResponse:
        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": (
                                "Clean this OCR output into readable newspaper article text. Preserve only visible wording and do not invent facts.\n"
                                "Use article reading order: section, headline, deck/standfirst, byline, then body text in natural column order.\n"
                                "Do not label author names as captions. Use captions only for photo or illustration labels.\n"
                                "For multi-column pages, keep the left body column before the right body column when the article flows across columns.\n"
                                "Keep section labels separate from body text, move headline-like text before body text, and merge obvious line-break hyphenations.\n"
                                "Do not start with captions; place photo captions after the related body text or at the end.\n"
                                "Remove page numbers, date footers, and newspaper masthead footers such as The Star.\n"
                                f"Context: {context}\n\nOCR:\n{raw_text}"
                            )
                        }
                    ]
                }
            ]
        }
        response = requests.post(self._url(), json=payload, timeout=120)
        response.raise_for_status()
        body = response.json()
        text = self._extract_text(body)
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))

    def classify_document(self, raw_text: str, context: str = "") -> ProviderResponse:
        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": (
                                "Classify this document in a short label such as newspaper, form, resume, invoice, report, or other.\n"
                                f"Context: {context}\n\nText:\n{raw_text[:4000]}"
                            )
                        }
                    ]
                }
            ]
        }
        response = requests.post(self._url(), json=payload, timeout=120)
        response.raise_for_status()
        body = response.json()
        text = self._extract_text(body)
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))

    @staticmethod
    def _extract_text(body: dict) -> str:
        parts: list[str] = []
        for candidate in body.get("candidates", []):
            content = candidate.get("content", {})
            for part in content.get("parts", []):
                if "text" in part:
                    parts.append(part["text"])
        return "\n".join(parts).strip()
