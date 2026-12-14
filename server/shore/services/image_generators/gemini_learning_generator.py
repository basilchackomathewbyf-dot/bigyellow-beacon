"""Gemini Nano Banana — secondary image provider."""

from __future__ import annotations

from typing import List

from services import gemini_image_service


class GeminiLearningImageGenerator:
    @staticmethod
    def is_configured() -> bool:
        return gemini_image_service.gemini_image_configured()

    @property
    def model_label(self) -> str:
        from config import GEMINI_IMAGE_MODEL
        from services.gemini_client_factory import model_prefix

        return f"{model_prefix()}{GEMINI_IMAGE_MODEL}"

    def generate_png_bytes(self, prompt: str, *, image_samples: int = 1) -> List[bytes]:
        return gemini_image_service.generate_png_bytes_batch(prompt, count=image_samples)