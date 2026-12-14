"""Shared prompts for microlearning hero images (no reporter_ref or crew identifiers)."""

from __future__ import annotations

from typing import Any, Dict, Optional

_STABILITY_SUFFIX = (
    " The image should be a realistic camera-captured scene without any charts, "
    "diagrams, or text. It should depict a natural setting related to the provided content."
)


def build_learning_image_prompt(
    *,
    title: str = "",
    context: str = "",
    situation: str = "",
    tags: Optional[Dict[str, Any]] = None,
) -> str:
    tag_bits = []
    if tags:
        for k in ("tool", "area", "situation"):
            v = tags.get(k)
            if isinstance(v, str) and v.strip():
                tag_bits.append(v.strip())
    parts = [
        "Professional maritime safety training scene for ship crew.",
        "Merchant ship environment, clear lighting, no identifiable faces.",
        "Do not depict sexual, pornographic, or abusive content.",
        title.strip()[:120],
        context.strip()[:200],
        situation.strip()[:280],
        ", ".join(tag_bits)[:120],
    ]
    core = ". ".join(p for p in parts if p)
    return core[:850] if core else (
        "Professional maritime safety training on a merchant ship deck, "
        "hazard awareness, clear daylight, no faces."
    )


def finalize_stability_prompt(prompt: str) -> str:
    """Suffix aligned with reference StabilityAiGenerator.generateImage."""
    body = (prompt or "").strip()
    return f"{body}\n{_STABILITY_SUFFIX}" if body else f"Maritime safety training on ship deck.{_STABILITY_SUFFIX}"


def finalize_gemini_image_prompt(prompt: str) -> str:
    return (
        f"Generate one photorealistic training image.\n{prompt}\n"
        "Realistic camera photograph only — no charts, diagrams, logos, watermarks, or text in the image."
    )