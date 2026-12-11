"""Factory for microlearning hero image providers."""

from __future__ import annotations

from typing import Type

from config import DEFAULT_IMAGE_GENERATOR, LEARNING_IMAGE_GEMINI_ENABLED

from services.image_generators.gemini_learning_generator import GeminiLearningImageGenerator
from services.image_generators.stability_ai_generator import StabilityAiGenerator


class ImageGeneratorFactory:
    generators: dict[str, Type] = {
        "stability": StabilityAiGenerator,
        "gemini": GeminiLearningImageGenerator,
    }

    def __init__(self, default_provider: str | None = None):
        self.default_provider = (default_provider or DEFAULT_IMAGE_GENERATOR or "stability").lower()

    def get_generator(self, provider: str | None = None):
        name = (provider or self.default_provider).lower()
        cls = self.generators.get(name)
        if not cls:
            raise ValueError(f"Unknown image generator: {name}")
        return cls()

    @staticmethod
    def provider_order(primary: str | None = None) -> list[str]:
        primary = (primary or DEFAULT_IMAGE_GENERATOR or "stability").lower()
        if primary == "gemini":
            order = ["gemini"] if LEARNING_IMAGE_GEMINI_ENABLED else []
            order.append("stability")
            return order
        order = ["stability"]
        if LEARNING_IMAGE_GEMINI_ENABLED:
            order.append("gemini")
        return order