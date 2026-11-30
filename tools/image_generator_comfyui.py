from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any, List

from PIL import Image

from interfaces.image_output import ImageOutput
from tools.comfyui_client import (
    DEFAULT_COMFYUI_BASE_URL,
    IMAGE_EXTENSIONS,
    ComfyUIClient,
    ComfyUIError,
    load_workflow,
    new_seed,
    parse_size,
    snap,
)
from utils.rate_limiter import RateLimiter

_ASPECT_SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (1024, 1024), "4:3": (1152, 864), "3:4": (864, 1152)}


class ImageGeneratorComfyUI:
    """Generate images by running a workflow on a local ComfyUI server.

    ``workflow`` is used for every call unless the call carries reference
    images and ``reference_workflow`` is set, in which case that one is used.
    See ``tools/comfyui_client.py`` for the placeholder syntax.
    """

    def __init__(
        self,
        workflow: str,
        reference_workflow: str = "",
        base_url: str = DEFAULT_COMFYUI_BASE_URL,
        api_key: str = "",
        width: int | None = None,
        height: int | None = None,
        negative_prompt: str = "",
        params: dict[str, Any] | None = None,
        timeout_seconds: float = 1800.0,
        before_job: Any = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.workflow = load_workflow(workflow)
        self.reference_workflow = load_workflow(reference_workflow) if reference_workflow else None
        self.client = ComfyUIClient(base_url=base_url, api_key=api_key, timeout_seconds=timeout_seconds, before_job=before_job)
        self.width = width
        self.height = height
        self.negative_prompt = negative_prompt
        self.params = dict(params or {})
        self.rate_limiter = rate_limiter

    async def generate_single_image(
        self,
        prompt: str,
        reference_image_paths: List[str] | None = None,
        aspect_ratio: str | None = "16:9",
        **kwargs: Any,
    ) -> ImageOutput:
        if self.rate_limiter is not None:
            await self.rate_limiter.acquire()
        references = list(reference_image_paths or [])
        workflow = self.reference_workflow if references and self.reference_workflow else self.workflow
        width, height = self._size(kwargs.get("size"), aspect_ratio)
        values = {
            **self.params,
            "prompt": prompt,
            "negative_prompt": kwargs.get("negative_prompt", self.negative_prompt),
            "seed": kwargs.get("seed", new_seed()),
            "width": width,
            "height": height,
        }
        prepared = await self.client.prepare(workflow, values, references)
        data, extension = await self.client.run(prepared, IMAGE_EXTENSIONS, kwargs.get("progress"))
        try:
            image = await asyncio.to_thread(_decode, data)
        except Exception as exc:
            raise ComfyUIError("ComfyUI returned an image that could not be decoded") from exc
        return ImageOutput(fmt="pil", ext=extension, data=image)

    def _size(self, size: Any, aspect_ratio: str | None) -> tuple[int, int]:
        if self.width and self.height:
            return snap(self.width), snap(self.height)
        requested = parse_size(size) or _ASPECT_SIZES.get(aspect_ratio or "", _ASPECT_SIZES["16:9"])
        return snap(requested[0]), snap(requested[1])


def _decode(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as opened:
        opened.load()
        return opened.copy()
