from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class ProviderResponse:
    text: str
    model: str
    provider_name: str
    confidence: float = 0.55
    raw_response: str = ""


class OCRProvider(ABC):
    provider_name: str

    @abstractmethod
    def enabled(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def extract_text(self, image_bytes: bytes, mime_type: str, prompt: str) -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    def repair_layout(self, raw_text: str, context: str = "") -> ProviderResponse:
        raise NotImplementedError

    @abstractmethod
    def classify_document(self, raw_text: str, context: str = "") -> ProviderResponse:
        raise NotImplementedError
