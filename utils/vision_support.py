"""Telling apart "this model cannot look at images" from every other model error.

A text-only model answers a request that carries images with an error instead
of an answer. The render steps that look at images recognise it here and carry
on from the text descriptions of those images instead of failing the render.
"""

from __future__ import annotations

_NO_VISION_MARKERS = (
    "multimodal",
    "does not support image",
    "doesn't support image",
    "do not support image",
    "image input",
    "images are not supported",
    "image_url is not supported",
    "vision is not supported",
    "does not support vision",
)


def is_no_vision_error(error: BaseException) -> bool:
    """Whether the model service refused a request because the model takes no images."""
    message = str(error).lower()
    return any(marker in message for marker in _NO_VISION_MARKERS)
