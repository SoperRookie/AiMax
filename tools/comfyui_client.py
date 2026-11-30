"""Shared ComfyUI plumbing for the image and video generators.

A generator is driven by a workflow exported from ComfyUI with
"Export (API)". Values the pipeline supplies are written into that JSON as
``{{placeholder}}`` strings:

    {{prompt}} {{negative_prompt}} {{seed}} {{width}} {{height}}
    {{image_1}} {{image_2}} ...        reference images, in order
    anything else                       taken from the generator's ``params``

A string that is exactly one placeholder is replaced by the typed value
(so ``"{{width}}"`` becomes the integer 1280); a placeholder inside a longer
string is substituted as text.

Reference images are optional per call. A node holding an ``{{image_N}}``
slot that the call does not fill is removed, together with any node that
required it; inputs that were merely optional are dropped. When a call
brings more references than the workflow has slots, the surplus is tiled
into the last slot.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable

import aiohttp
from PIL import Image

DEFAULT_COMFYUI_BASE_URL = "http://127.0.0.1:8188"

IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "webp")
VIDEO_EXTENSIONS = ("mp4", "webm", "mov", "mkv", "gif")

_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_IMAGE_SLOT = re.compile(r"^image_(\d+)$")


class ComfyUIError(RuntimeError):
    pass


class ComfyUIBusyError(ComfyUIError):
    """The server is up but did not answer in time, as happens while it loads a large model."""


def load_workflow(path: str | Path) -> dict[str, Any]:
    workflow_path = Path(path)
    if not workflow_path.is_file():
        raise ComfyUIError(f"ComfyUI workflow file not found: {workflow_path}")
    try:
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ComfyUIError(f"ComfyUI workflow {workflow_path} is not valid JSON: {exc}") from exc
    if not _is_api_workflow(workflow):
        raise ComfyUIError(
            f"ComfyUI workflow {workflow_path} is not in API format. "
            "Export it from ComfyUI with 'Export (API)', not the regular save."
        )
    return workflow


def _is_api_workflow(workflow: Any) -> bool:
    return (
        isinstance(workflow, dict)
        and bool(workflow)
        and all(isinstance(node, dict) and "class_type" in node for node in workflow.values())
    )


def placeholders_in(value: Any) -> set[str]:
    if isinstance(value, str):
        return set(_PLACEHOLDER.findall(value))
    if isinstance(value, dict):
        return set().union(*(placeholders_in(item) for item in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(placeholders_in(item) for item in value)) if value else set()
    return set()


def image_slot_count(workflow: dict[str, Any]) -> int:
    slots = [int(match.group(1)) for name in placeholders_in(workflow) if (match := _IMAGE_SLOT.match(name))]
    return max(slots, default=0)


def fill_placeholders(value: Any, values: dict[str, Any]) -> Any:
    """Return a copy of *value* with every known placeholder substituted."""
    if isinstance(value, dict):
        return {key: fill_placeholders(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [fill_placeholders(item, values) for item in value]
    if not isinstance(value, str):
        return value
    whole = _PLACEHOLDER.fullmatch(value.strip())
    if whole and whole.group(1) in values:
        return values[whole.group(1)]
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), value)


def parse_size(size: Any) -> tuple[int, int] | None:
    if isinstance(size, str):
        match = re.fullmatch(r"\s*(\d+)\s*[xX*]\s*(\d+)\s*", size)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None


def snap(value: int, multiple: int = 16) -> int:
    return max(multiple, int(round(value / multiple)) * multiple)


def _is_link(value: Any, node_ids: Iterable[str]) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[1], int) and str(value[0]) in node_ids


def prune_nodes(workflow: dict[str, Any], removed: set[str], object_info: dict[str, Any]) -> dict[str, Any]:
    """Drop *removed* nodes and everything that cannot run without them.

    *object_info* maps class_type to ComfyUI's node description. A class that
    is missing from it is treated as requiring all of its inputs.
    """
    all_ids = set(workflow)
    removed = set(removed)
    nodes = {node_id: {**node, "inputs": dict(node.get("inputs", {}))} for node_id, node in workflow.items()}
    changed = True
    while changed:
        changed = False
        for node_id, node in nodes.items():
            if node_id in removed:
                continue
            info = object_info.get(node["class_type"]) or {}
            optional = set((info.get("input") or {}).get("optional") or {})
            for name, value in list(node["inputs"].items()):
                if not (_is_link(value, all_ids) and str(value[0]) in removed):
                    continue
                if name in optional:
                    del node["inputs"][name]
                else:
                    removed.add(node_id)
                    changed = True
                    break
    return {node_id: node for node_id, node in nodes.items() if node_id not in removed}


def stitch_images(paths: list[str], height: int = 1024) -> bytes:
    """Tile images left to right at a common height; returns PNG bytes."""
    tiles = []
    for path in paths:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
        width = max(1, round(image.width * height / image.height))
        tiles.append(image.resize((width, height), Image.LANCZOS))
    sheet = Image.new("RGB", (sum(tile.width for tile in tiles), height), "white")
    offset = 0
    for tile in tiles:
        sheet.paste(tile, (offset, 0))
        offset += tile.width
    buffer = BytesIO()
    sheet.save(buffer, format="PNG")
    return buffer.getvalue()


class ComfyUIClient:
    def __init__(
        self,
        base_url: str = DEFAULT_COMFYUI_BASE_URL,
        api_key: str = "",
        timeout_seconds: float = 1800.0,
        poll_interval_seconds: float = 2.0,
        job_guard: Any = None,
    ) -> None:
        self.base_url = (base_url or DEFAULT_COMFYUI_BASE_URL).rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        # Returns an async context manager held for the whole of each job, queueing included;
        # used to keep other GPU users out while ComfyUI works.
        self.job_guard = job_guard
        self._object_info: dict[str, Any] = {}

    # -- HTTP -----------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def _request(self, method: str, path: str, *, expect: str = "json", **kwargs: Any) -> tuple[int, Any]:
        timeout = aiohttp.ClientTimeout(total=120)
        try:
            async with aiohttp.ClientSession(timeout=timeout, headers=self._headers()) as session:
                async with session.request(method, f"{self.base_url}{path}", **kwargs) as response:
                    if expect == "bytes":
                        return response.status, await response.read()
                    text = await response.text()
                    try:
                        return response.status, json.loads(text)
                    except json.JSONDecodeError:
                        return response.status, {"message": text[:500]}
        except aiohttp.ClientConnectionError as exc:
            raise ComfyUIError(f"Cannot reach ComfyUI at {self.base_url}. Is it running? ({exc})") from exc
        except asyncio.TimeoutError as exc:
            raise ComfyUIBusyError(f"ComfyUI at {self.base_url} did not answer {method} {path} in time") from exc

    async def upload_image(self, data: bytes, extension: str = "png") -> str:
        name = f"aimax_{hashlib.sha1(data).hexdigest()[:16]}.{extension.lstrip('.').lower() or 'png'}"
        form = aiohttp.FormData()
        form.add_field("image", data, filename=name, content_type="application/octet-stream")
        form.add_field("overwrite", "true")
        status, payload = await self._request("POST", "/upload/image", data=form)
        if status >= 400 or "name" not in payload:
            raise ComfyUIError(f"ComfyUI image upload failed with HTTP {status}: {payload}")
        subfolder = payload.get("subfolder") or ""
        return f"{subfolder}/{payload['name']}" if subfolder else payload["name"]

    async def object_info(self, class_types: Iterable[str]) -> dict[str, Any]:
        for class_type in set(class_types) - set(self._object_info):
            status, payload = await self._request("GET", f"/object_info/{class_type}")
            self._object_info[class_type] = payload.get(class_type, {}) if status < 400 and isinstance(payload, dict) else {}
        return self._object_info

    # -- workflow preparation ---------------------------------------------

    async def prepare(self, workflow: dict[str, Any], values: dict[str, Any], reference_image_paths: list[str]) -> dict[str, Any]:
        """Upload references, fill placeholders and prune unused image slots."""
        values = dict(values)
        slots = image_slot_count(workflow)
        references = list(reference_image_paths or [])
        if references and slots == 0:
            logging.warning("ComfyUI workflow has no {{image_N}} slot; ignoring %d reference image(s)", len(references))
            references = []
        for index, group in enumerate(_group_references(references, slots), start=1):
            if len(group) == 1:
                path = Path(group[0])
                values[f"image_{index}"] = await self.upload_image(path.read_bytes(), path.suffix or "png")
            else:
                values[f"image_{index}"] = await self.upload_image(await asyncio.to_thread(stitch_images, group))

        unknown = {name for name in placeholders_in(workflow) if name not in values and not _IMAGE_SLOT.match(name)}
        if unknown:
            raise ComfyUIError(
                "ComfyUI workflow uses placeholders with no value: "
                + ", ".join(sorted(unknown))
                + ". Add them under 'params' in the config."
            )

        empty = {node_id for node_id, node in workflow.items() if any(name not in values for name in placeholders_in(node))}
        filled = fill_placeholders(workflow, values)
        if not empty:
            return filled
        info = await self.object_info(node["class_type"] for node in filled.values())
        pruned = prune_nodes(filled, empty, info)
        if not any((info.get(node["class_type"]) or {}).get("output_node") for node in pruned.values()):
            raise ComfyUIError(
                f"ComfyUI workflow needs {slots} reference image(s) but this call supplied {len(references)}; "
                "nothing would be left to run. Use a workflow whose image inputs are optional for this step."
            )
        return pruned

    # -- execution --------------------------------------------------------

    async def run(self, workflow: dict[str, Any], extensions: tuple[str, ...], progress: Any = None) -> tuple[bytes, str]:
        """Queue *workflow*, wait for it, and return (bytes, extension) of its output."""
        if self.job_guard is None:
            return await self._run(workflow, extensions, progress)
        async with self.job_guard():
            return await self._run(workflow, extensions, progress)

    async def _run(self, workflow: dict[str, Any], extensions: tuple[str, ...], progress: Any = None) -> tuple[bytes, str]:
        status, payload = await self._request("POST", "/prompt", json={"prompt": workflow, "client_id": f"aimax-{random.getrandbits(32):08x}"})
        if status >= 400 or "prompt_id" not in payload:
            raise ComfyUIError(f"ComfyUI rejected the workflow (HTTP {status}): {_describe_submit_error(payload)}")
        prompt_id = payload["prompt_id"]
        _emit(progress, "comfyui_queued", "ComfyUI job queued", {"prompt_id": prompt_id})

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout_seconds
        while True:
            try:
                status, history = await self._request("GET", f"/history/{prompt_id}")
            except ComfyUIBusyError:
                # A slow answer is not a failed job; only the overall deadline ends the wait.
                status, history = 0, None
            entry = history.get(prompt_id) if 0 < status < 400 and isinstance(history, dict) else None
            if entry:
                state = entry.get("status") or {}
                if state.get("status_str") == "error":
                    raise ComfyUIError(f"ComfyUI job {prompt_id} failed: {_describe_execution_error(state)}")
                if state.get("completed", True):
                    break
            if loop.time() >= deadline:
                raise ComfyUIError(f"ComfyUI job {prompt_id} did not finish within {self.timeout_seconds:g}s")
            await asyncio.sleep(self.poll_interval_seconds)

        output = _pick_output(entry.get("outputs") or {}, extensions)
        if output is None:
            raise ComfyUIError(
                f"ComfyUI job {prompt_id} finished without a {'/'.join(extensions)} output. "
                "The workflow must end in a save node."
            )
        params = {"filename": output["filename"], "subfolder": output.get("subfolder", ""), "type": output.get("type", "output")}
        status, data = await self._request("GET", "/view", expect="bytes", params=params)
        if status >= 400:
            raise ComfyUIError(f"ComfyUI output download failed with HTTP {status} for {output['filename']}")
        _emit(progress, "comfyui_completed", "ComfyUI job completed", {"prompt_id": prompt_id, "filename": output["filename"]})
        return data, output["filename"].rsplit(".", 1)[-1].lower()


def new_seed() -> int:
    return random.getrandbits(48)


def _group_references(references: list[str], slots: int) -> list[list[str]]:
    if not references or slots <= 0:
        return []
    groups = [[path] for path in references[:slots]]
    groups[-1].extend(references[slots:])
    return groups


def _pick_output(outputs: dict[str, Any], extensions: tuple[str, ...]) -> dict[str, Any] | None:
    found = None
    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        for items in node_output.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if not (isinstance(item, dict) and isinstance(item.get("filename"), str)):
                    continue
                if item["filename"].rsplit(".", 1)[-1].lower() not in extensions:
                    continue
                if item.get("type", "output") == "output":
                    return item
                found = found or item
    return found


def _describe_submit_error(payload: Any) -> str:
    if not isinstance(payload, dict):
        return str(payload)
    parts = []
    error = payload.get("error")
    if isinstance(error, dict):
        parts.append(str(error.get("message") or error))
    elif error:
        parts.append(str(error))
    for node_id, node_error in (payload.get("node_errors") or {}).items():
        details = "; ".join(
            f"{item.get('message', '')} {item.get('details', '')}".strip()
            for item in node_error.get("errors", [])
            if isinstance(item, dict)
        )
        parts.append(f"node {node_id} ({node_error.get('class_type', '?')}): {details}")
    return " | ".join(parts) or str(payload)


def _describe_execution_error(state: dict[str, Any]) -> str:
    for message in state.get("messages") or []:
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error" and isinstance(message[1], dict):
            detail = message[1]
            return f"node {detail.get('node_id')} ({detail.get('node_type')}): {detail.get('exception_message', '').strip()}"
    return str(state)


def _emit(progress: Any, stage: str, message: str, metadata: dict[str, Any]) -> None:
    if progress is not None:
        progress(stage, message, metadata)
