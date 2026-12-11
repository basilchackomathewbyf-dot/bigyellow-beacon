"""
Stability.ai image generation via stability_sdk (gRPC), with REST v2beta fallback.
Reference: StabilityAiGenerator.generateImage — PNG bytes via Pillow.
"""

from __future__ import annotations

import base64
import logging
from io import BytesIO
from typing import List, Optional

import httpx
from PIL import Image

from config import (
    COMFY_API_KEY,
    STABILITY_AI_API_KEY,
    STABILITY_AI_HEIGHT,
    STABILITY_AI_HOST,
    STABILITY_AI_MODEL_ID,
    STABILITY_AI_REST_HOST,
    STABILITY_AI_WIDTH,
)
from services.learning_image_prompt import finalize_stability_prompt

logger = logging.getLogger("shore.stability_image")

_STABILITY_CLIENT = None
_SDK_AVAILABLE: Optional[bool] = None

_NEGATIVE_REST = (
    "text, watermark, logo, signature, blurry, low quality, blood, gore, "
    "charts, diagrams, identifiable faces, crew names, company names"
)


def stability_sdk_available() -> bool:
    global _SDK_AVAILABLE
    if _SDK_AVAILABLE is None:
        try:
            import stability_sdk  # noqa: F401
        except ImportError:
            _SDK_AVAILABLE = False
        else:
            _SDK_AVAILABLE = True
    return _SDK_AVAILABLE


class StabilityImageError(RuntimeError):
    """Stability (or Comfy compatibility) rejected or could not complete image generation."""


def stability_api_key() -> str:
    return (COMFY_API_KEY or STABILITY_AI_API_KEY or "").strip()


def stability_configured() -> bool:
    return bool(stability_api_key())


def _uses_comfy(key: str) -> bool:
    return key.startswith("comfyui-") or bool(COMFY_API_KEY and key == COMFY_API_KEY.strip())


def _rest_base(key: str) -> str:
    host = (STABILITY_AI_REST_HOST or "https://api.stability.ai").rstrip("/")
    if _uses_comfy(key) and "comfy.org" not in host:
        return "https://stability.comfy.org"
    return host


class StabilityAiGenerator:
    """gRPC StabilityInference client (reference implementation)."""

    def __init__(self):
        if not stability_api_key():
            raise RuntimeError("STABILITY_AI_API_KEY is not set")
        self._api = self._client()

    @staticmethod
    def _client():
        global _STABILITY_CLIENT
        if _STABILITY_CLIENT is None:
            from stability_sdk import client as stability_client

            _STABILITY_CLIENT = stability_client.StabilityInference(
                host=STABILITY_AI_HOST,
                key=stability_api_key(),
                verbose=False,
            )
        return _STABILITY_CLIENT

    @staticmethod
    def is_configured() -> bool:
        return stability_configured()

    @property
    def model_label(self) -> str:
        return f"stability/{STABILITY_AI_MODEL_ID}"

    def generate_png_bytes(
        self,
        prompt: str,
        *,
        image_samples: int = 1,
        width: int | None = None,
        height: int | None = None,
    ) -> List[bytes]:
        import stability_sdk.interfaces.gooseai.generation.generation_pb2 as generation

        final_prompt = finalize_stability_prompt(prompt)
        samples = max(1, min(image_samples, 4))
        w = width or STABILITY_AI_WIDTH
        h = height or STABILITY_AI_HEIGHT

        answers = self._api.generate(
            prompt=final_prompt,
            samples=samples,
            width=w,
            height=h,
        )

        image_bytes_list: List[bytes] = []
        filtered = False
        for resp in answers:
            for artifact in resp.artifacts:
                if artifact.finish_reason == generation.FILTER:
                    filtered = True
                    continue
                if artifact.type == generation.ARTIFACT_IMAGE and artifact.binary:
                    img = Image.open(BytesIO(artifact.binary))
                    buf = BytesIO()
                    img.save(buf, format="PNG")
                    image_bytes_list.append(buf.getvalue())
        if filtered and not image_bytes_list:
            raise ValueError(
                "Your request activated the API's safety filters and could not be processed. "
                "Please modify the prompt and try again."
            )
        return image_bytes_list


# SDXL 1.0 accepts only these pixel sizes.
_SDXL_SIZES = {
    (1024, 1024),
    (1152, 896),
    (1216, 832),
    (1344, 768),
    (1536, 640),
    (640, 1536),
    (768, 1344),
    (832, 1216),
    (896, 1152),
}


def _sdxl_size(width: int | None, height: int | None) -> tuple[int, int]:
    w = width or STABILITY_AI_WIDTH or 1024
    h = height or STABILITY_AI_HEIGHT or 1024
    if (w, h) in _SDXL_SIZES:
        return w, h
    if w > h * 1.15:
        return 1344, 768
    if h > w * 1.15:
        return 768, 1344
    return 1024, 1024


def _engine_id(model_id: str | None) -> str:
    mid = (model_id or STABILITY_AI_MODEL_ID or "stable-diffusion-xl-1024-v1-0").strip()
    if mid.startswith("stable-diffusion-"):
        return mid
    return "stable-diffusion-xl-1024-v1-0"


def _as_png(raw: bytes) -> bytes:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    img = Image.open(BytesIO(raw))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _error_message(res: httpx.Response) -> str:
    detail = ""
    try:
        body = res.json()
    except Exception:
        body = None
    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and errors:
            detail = "; ".join(str(e) for e in errors)
        else:
            detail = str(body.get("message") or body.get("name") or "")
    if not detail:
        detail = (res.text or "")[:300]
    hint = ""
    low = detail.lower()
    if res.status_code == 410 or "retired" in low or "endpoint_sunset" in low or "name resolver" in low:
        hint = (
            " Stability image routes on api.stability.ai were retired on 2026-12-10. "
            "Create a Comfy API key and set COMFY_API_KEY=comfyui-... "
            "(or STABILITY_AI_API_KEY=comfyui-... and STABILITY_AI_REST_HOST=https://stability.comfy.org)."
        )
    return f"Stability image request failed ({res.status_code}): {detail}.{hint}"


def _core_url(base: str) -> str:
    return f"{base.rstrip('/')}/v2beta/stable-image/generate/core"


def _generate_via_core(base: str, key: str, prompt: str, count: int) -> List[bytes]:
    final_prompt = finalize_stability_prompt(prompt)
    headers = {"Accept": "image/*", "Authorization": f"Bearer {key}"}
    out: List[bytes] = []
    fields_base = {
        "prompt": final_prompt,
        "output_format": "png",
        "negative_prompt": _NEGATIVE_REST,
        "style_preset": "photographic",
        "aspect_ratio": "16:9",
    }
    last: httpx.Response | None = None
    with httpx.Client(timeout=120.0) as http:
        for i in range(max(1, min(count, 3))):
            params = {**fields_base, "seed": str(34567 + i * 17)}
            files = {k: (None, v) for k, v in params.items()}
            res = http.post(_core_url(base), headers=headers, files=files)
            last = res
            if res.status_code == 200 and res.content:
                out.append(_as_png(res.content))
                continue
            logger.error("Stability core image %s failed: %s", i, _error_message(res))
            if res.status_code in (400, 401, 402, 403, 410):
                break
    if out:
        return out
    if last is not None:
        raise StabilityImageError(_error_message(last))
    raise StabilityImageError("Stability image request returned no images.")


def _generate_via_sdxl(
    base: str,
    key: str,
    prompt: str,
    count: int,
    *,
    width: int | None,
    height: int | None,
    model_id: str | None,
) -> List[bytes]:
    final_prompt = finalize_stability_prompt(prompt)
    w, h = _sdxl_size(width, height)
    engine = _engine_id(model_id)
    url = f"{base.rstrip('/')}/v1/generation/{engine}/text-to-image"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    }
    body = {
        "text_prompts": [{"text": final_prompt[:1800], "weight": 1}],
        "cfg_scale": 7,
        "height": h,
        "width": w,
        "samples": max(1, min(count, 3)),
        "steps": 30,
    }
    with httpx.Client(timeout=120.0) as http:
        res = http.post(url, headers=headers, json=body)
    if res.status_code != 200:
        raise StabilityImageError(_error_message(res))
    artifacts = (res.json() or {}).get("artifacts") or []
    out: List[bytes] = []
    filtered = False
    for art in artifacts:
        reason = str(art.get("finishReason") or art.get("finish_reason") or "")
        if reason.upper() == "CONTENT_FILTERED":
            filtered = True
            continue
        b64 = art.get("base64")
        if not b64:
            continue
        out.append(_as_png(base64.b64decode(b64)))
    if filtered and not out:
        raise ValueError(
            "Your request activated the API's safety filters and could not be processed. "
            "Please modify the prompt and try again."
        )
    if not out:
        raise StabilityImageError("Stability SDXL returned no images.")
    return out


def _generate_via_rest(
    prompt: str,
    count: int,
    *,
    width: int | None = None,
    height: int | None = None,
    model_id: str | None = None,
) -> List[bytes]:
    key = stability_api_key()
    if not key:
        return []
    base = _rest_base(key)
    # Comfy compatibility host serves the current Stable Image Core route.
    # Classic sk- keys still call SDXL v1 on api.stability.ai (v2beta there is retired).
    if _uses_comfy(key) or "comfy.org" in base:
        return _generate_via_core(base, key, prompt, count)
    return _generate_via_sdxl(base, key, prompt, count, width=width, height=height, model_id=model_id)


def generate_learning_png_bytes(
    prompt: str,
    count: int,
    *,
    width: int | None = None,
    height: int | None = None,
    samples: int | None = None,
    model_id: str | None = None,
) -> List[bytes]:
    """REST image generation. gRPC SDK is used only when stability_sdk imports."""
    n = max(1, min(samples if samples is not None else count, 3))
    if not stability_api_key():
        return []
    if stability_sdk_available() and not _uses_comfy(stability_api_key()):
        try:
            gen = StabilityAiGenerator()
            blobs = gen.generate_png_bytes(
                prompt,
                image_samples=n,
                width=width,
                height=height,
            )
            if blobs:
                return blobs[:n]
        except Exception as ex:
            logger.warning("Stability SDK failed, using REST: %s: %s", type(ex).__name__, ex)

    return _generate_via_rest(prompt, n, width=width, height=height, model_id=model_id)[:n]