from __future__ import annotations

from typing import Any, List

from interfaces.video_output import VideoOutput
from tools.comfyui_client import (
    DEFAULT_COMFYUI_BASE_URL,
    VIDEO_EXTENSIONS,
    ComfyUIClient,
    load_workflow,
    new_seed,
    snap,
)
from utils.rate_limiter import RateLimiter


class VideoGeneratorComfyUI:
    """Generate video clips by running a workflow on a local ComfyUI server.

    The pipeline passes the first frame as ``{{image_1}}`` and, when the shot
    has one, the last frame as ``{{image_2}}``. Frame count, fps and similar
    model-specific settings belong in ``params``. See
    ``tools/comfyui_client.py`` for the placeholder syntax.
    """

    def __init__(
        self,
        workflow: str,
        base_url: str = DEFAULT_COMFYUI_BASE_URL,
        api_key: str = "",
        width: int = 832,
        height: int = 480,
        negative_prompt: str = "",
        params: dict[str, Any] | None = None,
        timeout_seconds: float = 3600.0,
        before_job: Any = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self.workflow = load_workflow(workflow)
        self.client = ComfyUIClient(base_url=base_url, api_key=api_key, timeout_seconds=timeout_seconds, before_job=before_job)
        self.width = width
        self.height = height
        self.negative_prompt = negative_prompt
        self.params = dict(params or {})
        self.rate_limiter = rate_limiter

    async def generate_single_video(
        self,
        prompt: str = "",
        reference_image_paths: List[str] | None = None,
        **kwargs: Any,
    ) -> VideoOutput:
        if self.rate_limiter is not None:
            await self.rate_limiter.acquire()
        values = {
            **self.params,
            "prompt": prompt,
            "negative_prompt": kwargs.get("negative_prompt", self.negative_prompt),
            "seed": kwargs.get("seed", new_seed()),
            "width": snap(self.width),
            "height": snap(self.height),
        }
        prepared = await self.client.prepare(self.workflow, values, list(reference_image_paths or []))
        data, extension = await self.client.run(prepared, VIDEO_EXTENSIONS, kwargs.get("progress"))
        return VideoOutput(fmt="bytes", ext=extension, data=data)
