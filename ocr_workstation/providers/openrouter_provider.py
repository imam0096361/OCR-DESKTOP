from __future__ import annotations

import base64

import requests

from ..models import ProviderSettings
from .base import OCRProvider, ProviderResponse


class OpenRouterProvider(OCRProvider):
    provider_name = "openrouter"

    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def enabled(self) -> bool:
        return self.settings.enabled and bool(self.settings.api_key and self.settings.model)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
        }

    def extract_text(self, image_bytes: bytes, mime_type: str, prompt: str) -> ProviderResponse:
        data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        payload = {
            "model": self.settings.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        }
        response = requests.post(
            f"{self.settings.base_url.rstrip('/')}/chat/completions",
            headers=self._headers(),
            json=payload,
            timeout=120,
        )
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))

    def repair_layout(self, raw_text: str, context: str = "") -> ProviderResponse:
        payload = {
            "model": self.settings.model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Clean this OCR output into readable newspaper article text. Preserve only visible wording and do not invent facts.\n"
                        "Use article reading order: section, headline, deck/standfirst, byline, then body text in natural column order.\n"
                        "Do not label author names as captions. Use captions only for photo or illustration labels.\n"
                        "For multi-column pages, keep the left body column before the right body column when the article flows across columns.\n"
                        "Keep section labels separate from body text, move headline-like text before body text, and merge obvious line-break hyphenations.\n"
                        "Do not start with captions; place photo captions after the related body text or at the end.\n"
                        "Remove page numbers, date footers, and newspaper masthead footers such as The Star.\n"
                        f"Context: {context}\n\nOCR:\n{raw_text}"
                    ),
                }
            ],
        }
        response = requests.post(
            f"{self.settings.base_url.rstrip('/')}/chat/completions",
            headers=self._headers(),
            json=payload,
            timeout=120,
        )
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))

    def classify_document(self, raw_text: str, context: str = "") -> ProviderResponse:
        payload = {
            "model": self.settings.model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Classify this document in a short label such as newspaper, form, resume, invoice, report, or other.\n"
                        f"Context: {context}\n\nText:\n{raw_text[:4000]}"
                    ),
                }
            ],
        }
        response = requests.post(
            f"{self.settings.base_url.rstrip('/')}/chat/completions",
            headers=self._headers(),
            json=payload,
            timeout=120,
        )
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        return ProviderResponse(text=text, model=self.settings.model, provider_name=self.provider_name, raw_response=str(body))
