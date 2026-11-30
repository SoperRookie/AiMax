import contextlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from agent_runtime import config as agent_config
from agent_runtime.aimax_adapters import _build_image_generator, _build_video_generator
from tools.comfyui_client import (
    ComfyUIBusyError,
    ComfyUIClient,
    ComfyUIError,
    fill_placeholders,
    image_slot_count,
    load_workflow,
    prune_nodes,
)
from tools.image_generator_comfyui import ImageGeneratorComfyUI
from tools.protocols import ImageGenerator, VideoGenerator
from tools.video_generator_comfyui import VideoGeneratorComfyUI

EDIT_WORKFLOW = {
    "1": {"class_type": "LoadImage", "inputs": {"image": "{{image_1}}"}},
    "2": {"class_type": "LoadImage", "inputs": {"image": "{{image_2}}"}},
    "3": {"class_type": "ImageScale", "inputs": {"image": ["2", 0], "width": 512}},
    "4": {"class_type": "Encode", "inputs": {"prompt": "{{prompt}}, best quality", "image1": ["1", 0], "image2": ["3", 0]}},
    "5": {"class_type": "Sampler", "inputs": {"cond": ["4", 0], "seed": "{{seed}}", "width": "{{width}}", "height": "{{height}}", "steps": "{{steps}}"}},
    "6": {"class_type": "SaveImage", "inputs": {"images": ["5", 0]}},
}
OBJECT_INFO = {
    "LoadImage": {"input": {"required": {"image": []}}},
    "ImageScale": {"input": {"required": {"image": [], "width": []}}},
    "Encode": {"input": {"required": {"prompt": []}, "optional": {"image1": [], "image2": []}}},
    "Sampler": {"input": {"required": {"cond": [], "seed": []}}},
    "SaveImage": {"input": {"required": {"images": []}}, "output_node": True},
}


def _png(color="red", size=(64, 36)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeComfyUI:
    """Stands in for ComfyUIClient._request."""

    def __init__(self, output_name="out.png", output_bytes=None, history_status=None):
        self.output_name = output_name
        self.output_bytes = output_bytes if output_bytes is not None else _png()
        self.history_status = history_status or {"status_str": "success", "completed": True}
        self.submitted = None
        self.uploads = 0

    async def __call__(self, method, path, *, expect="json", **kwargs):
        if path == "/upload/image":
            self.uploads += 1
            return 200, {"name": f"upload_{self.uploads}.png", "subfolder": "", "type": "input"}
        if path.startswith("/object_info/"):
            name = path.rsplit("/", 1)[-1]
            return 200, {name: OBJECT_INFO.get(name, {})}
        if path == "/prompt":
            self.submitted = kwargs["json"]["prompt"]
            return 200, {"prompt_id": "abc"}
        if path == "/history/abc":
            outputs = {"6": {"images": [{"filename": self.output_name, "subfolder": "", "type": "output"}]}}
            return 200, {"abc": {"status": self.history_status, "outputs": outputs}}
        if path == "/view":
            return 200, self.output_bytes
        raise AssertionError(f"unexpected request {method} {path}")


class WorkflowHelpersTests(unittest.TestCase):
    def test_fill_placeholders_keeps_types_for_whole_values(self):
        filled = fill_placeholders(EDIT_WORKFLOW, {"prompt": "a cat", "seed": 7, "width": 1280, "height": 720, "steps": 4})
        self.assertEqual(filled["4"]["inputs"]["prompt"], "a cat, best quality")
        self.assertEqual(filled["5"]["inputs"]["width"], 1280)
        self.assertEqual(filled["5"]["inputs"]["seed"], 7)
        self.assertEqual(filled["1"]["inputs"]["image"], "{{image_1}}")

    def test_image_slot_count(self):
        self.assertEqual(image_slot_count(EDIT_WORKFLOW), 2)

    def test_prune_drops_optional_inputs_and_cascades_through_required_ones(self):
        pruned = prune_nodes(EDIT_WORKFLOW, {"2"}, OBJECT_INFO)
        self.assertEqual(set(pruned), {"1", "4", "5", "6"})
        self.assertNotIn("image2", pruned["4"]["inputs"])
        self.assertIn("image1", pruned["4"]["inputs"])

    def test_load_workflow_rejects_ui_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui.json"
            path.write_text(json.dumps({"nodes": [], "links": []}), encoding="utf-8")
            with self.assertRaisesRegex(ComfyUIError, "API format"):
                load_workflow(path)


class ComfyUIGeneratorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.workflow_path = self.dir / "edit.json"
        self.workflow_path.write_text(json.dumps(EDIT_WORKFLOW), encoding="utf-8")
        self.refs = []
        for index, color in enumerate(["red", "green", "blue"]):
            path = self.dir / f"ref{index}.png"
            path.write_bytes(_png(color))
            self.refs.append(str(path))

    def _image_generator(self, **kwargs):
        return ImageGeneratorComfyUI(workflow=str(self.workflow_path), params={"steps": 4}, **kwargs)

    def test_generators_satisfy_protocols(self):
        self.assertIsInstance(self._image_generator(), ImageGenerator)
        self.assertIsInstance(VideoGeneratorComfyUI(workflow=str(self.workflow_path)), VideoGenerator)

    async def test_text_only_call_prunes_all_image_nodes(self):
        fake = FakeComfyUI()
        with patch.object(ComfyUIClient, "_request", fake):
            output = await self._image_generator().generate_single_image(prompt="a cat", size="1600x900")
        self.assertEqual(output.data.size, (64, 36))
        self.assertEqual(set(fake.submitted), {"4", "5", "6"})
        self.assertEqual(fake.submitted["4"]["inputs"], {"prompt": "a cat, best quality"})
        self.assertEqual(fake.submitted["5"]["inputs"]["width"], 1600)
        self.assertEqual(fake.submitted["5"]["inputs"]["height"], 896)
        self.assertEqual(fake.uploads, 0)

    async def test_one_reference_fills_first_slot_only(self):
        fake = FakeComfyUI()
        with patch.object(ComfyUIClient, "_request", fake):
            await self._image_generator().generate_single_image(prompt="p", reference_image_paths=self.refs[:1])
        self.assertEqual(set(fake.submitted), {"1", "4", "5", "6"})
        self.assertEqual(fake.submitted["1"]["inputs"]["image"], "upload_1.png")

    async def test_surplus_references_are_stitched_into_last_slot(self):
        fake = FakeComfyUI()
        with patch.object(ComfyUIClient, "_request", fake):
            await self._image_generator().generate_single_image(prompt="p", reference_image_paths=self.refs)
        self.assertEqual(set(fake.submitted), set(EDIT_WORKFLOW))
        self.assertEqual(fake.uploads, 2)

    async def test_missing_param_is_reported(self):
        generator = ImageGeneratorComfyUI(workflow=str(self.workflow_path))
        with patch.object(ComfyUIClient, "_request", FakeComfyUI()):
            with self.assertRaisesRegex(ComfyUIError, "steps"):
                await generator.generate_single_image(prompt="p")

    async def test_required_image_without_reference_is_reported(self):
        workflow = {
            "1": {"class_type": "LoadImage", "inputs": {"image": "{{image_1}}"}},
            "2": {"class_type": "ImageScale", "inputs": {"image": ["1", 0], "width": 512}},
            "6": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
        }
        path = self.dir / "i2v.json"
        path.write_text(json.dumps(workflow), encoding="utf-8")
        generator = VideoGeneratorComfyUI(workflow=str(path))
        with patch.object(ComfyUIClient, "_request", FakeComfyUI()):
            with self.assertRaisesRegex(ComfyUIError, "reference image"):
                await generator.generate_single_video(prompt="p", reference_image_paths=[])

    async def test_execution_error_is_reported(self):
        status = {
            "status_str": "error",
            "completed": False,
            "messages": [["execution_error", {"node_id": "5", "node_type": "Sampler", "exception_message": "out of memory"}]],
        }
        with patch.object(ComfyUIClient, "_request", FakeComfyUI(history_status=status)):
            with self.assertRaisesRegex(ComfyUIError, "out of memory"):
                await self._image_generator().generate_single_image(prompt="p")

    async def test_video_generator_returns_bytes(self):
        fake = FakeComfyUI(output_name="clip.mp4", output_bytes=b"video-bytes")
        generator = VideoGeneratorComfyUI(workflow=str(self.workflow_path), params={"steps": 4})
        with patch.object(ComfyUIClient, "_request", fake):
            output = await generator.generate_single_video(prompt="pan left", reference_image_paths=self.refs[:2])
        self.assertEqual((output.fmt, output.ext, output.data), ("bytes", "mp4", b"video-bytes"))
        self.assertEqual(fake.submitted["5"]["inputs"]["width"], 832)

    async def test_job_guard_is_held_for_the_whole_job(self):
        order = []
        fake = FakeComfyUI()

        async def request(client, method, path, **kwargs):
            if path in ("/prompt", "/view"):
                order.append(path)
            return await fake(method, path, **kwargs)

        @contextlib.asynccontextmanager
        async def guard():
            order.append("enter")
            yield
            order.append("exit")

        generator = self._image_generator(job_guard=guard)
        with patch.object(ComfyUIClient, "_request", request):
            await generator.generate_single_image(prompt="p")
        self.assertEqual(order, ["enter", "/prompt", "/view", "exit"])

    async def test_a_slow_answer_while_polling_does_not_fail_the_job(self):
        fake = FakeComfyUI()
        polls = []

        async def request(client, method, path, **kwargs):
            if path.startswith("/history/"):
                polls.append(path)
                if len(polls) < 3:
                    raise ComfyUIBusyError("still loading a model")
            return await fake(method, path, **kwargs)

        generator = self._image_generator()
        generator.client.poll_interval_seconds = 0
        with patch.object(ComfyUIClient, "_request", request):
            output = await generator.generate_single_image(prompt="p")
        self.assertEqual(len(polls), 3)
        self.assertEqual(output.data.size, (64, 36))

    def test_agent_factory_builds_comfyui_generators_from_config(self):
        payload = {
            "image": {"provider": "comfyui", "workflow": str(self.workflow_path), "width": 1024, "height": 576, "params": {"steps": 4}},
            "video": {"provider": "comfyui", "base_url": "http://127.0.0.1:8000", "workflow": str(self.workflow_path)},
        }
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), \
             patch.dict("os.environ", {}, clear=True):
            image = _build_image_generator()
            video = _build_video_generator()
        self.assertIsInstance(image, ImageGeneratorComfyUI)
        self.assertEqual((image.width, image.height, image.params), (1024, 576, {"steps": 4}))
        self.assertEqual(image.client.base_url, "http://127.0.0.1:8188")
        self.assertIsInstance(video, VideoGeneratorComfyUI)
        self.assertEqual(video.client.base_url, "http://127.0.0.1:8000")


if __name__ == "__main__":
    unittest.main()
