"""Optional second pass that sharpens every generated image.

Wraps any image generator that accepts reference images: the first result is
fed back as the only reference with a prompt asking for the same picture in
finer detail. It roughly doubles the time spent per image.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any, List

from interfaces.image_output import ImageOutput

ENHANCE_PROMPT = (
    "Reproduce the reference image exactly: same composition, characters, poses, colours and lighting. "
    "Only raise its quality: crisper edges, finer textures in fur, fabric and foliage, cleaner faces and hands, "
    "no blur, noise or compression artifacts. Do not add, remove or move anything."
)


class EnhancedImageGenerator:
    def __init__(self, generator: Any) -> None:
        self.generator = generator

    async def generate_single_image(self, prompt: str, reference_image_paths: List[str] | None = None, **kwargs: Any) -> ImageOutput:
        first = await self.generator.generate_single_image(prompt=prompt, reference_image_paths=reference_image_paths or [], **kwargs)
        with tempfile.TemporaryDirectory(prefix="aimax-enhance-", ignore_cleanup_errors=True) as directory:
            draft = Path(directory) / f"draft.{first.ext or 'png'}"
            await asyncio.to_thread(first.save, str(draft))
            try:
                return await self.generator.generate_single_image(prompt=ENHANCE_PROMPT, reference_image_paths=[str(draft)], **kwargs)
            except Exception:
                # A failed polish must not cost the image we already have.
                logging.warning("Image enhancement failed; keeping the first result", exc_info=True)
                return first
