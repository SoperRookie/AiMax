"""Regression tests for small crash bugs in helper stringification paths."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from agent_runtime.context_compactor import ContextCompactor
from agent_runtime.llm import AssistantMessage
from agent_runtime.loop import AgentLoop
from agent_runtime.models import ToolCall, ToolResult
from agent_runtime.prompts import PromptBuilder
from agent_runtime.session_index import SessionIndex
from agent_runtime.tool_executor import ToolExecutor
from agent_runtime.tools import ToolArgumentSchema, ToolRegistry, ToolSpec
from agents.reference_image_selector import ReferenceImageSelector
from interfaces import CharacterInScene, ImageOutput
from interfaces.shot_description import ShotBriefDescription
from pipelines.script2video_pipeline import Script2VideoPipeline, _portrait_references


class TestContextCompactorToolCallPreview(unittest.TestCase):
    def test_fallback_summary_handles_tool_call_messages(self):
        compactor = ContextCompactor(None, token_threshold=200, buffer_tokens=0, preserve_last_n=2, summary_max_chars=2000)
        messages = [
            {"role": "user", "content": "list the files"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "list_files", "arguments": "{}"}}]},
        ]
        summary = compactor._fallback_summary(messages, [], "", "test")
        self.assertIn("[tool calls]", summary)
        self.assertIn("list_files", summary)


class TestShotBriefDescriptionStr(unittest.TestCase):
    def test_str_uses_existing_fields(self):
        shot = ShotBriefDescription(
            idx=0,
            is_last=False,
            cam_idx=1,
            visual_desc="<Alice> waves at the camera.",
            audio_desc="[Speaker] Alice (Happy): Hello!",
        )
        text = str(shot)
        self.assertIn("Shot 0", text)
        self.assertIn("Camera Index: 1", text)
        self.assertIn("<Alice> waves at the camera.", text)
        self.assertIn("[Speaker] Alice (Happy): Hello!", text)



class _PortraitGenerator:
    """Draws the front view; re-angling it to the side or back always fails."""

    def __init__(self):
        self.fronts = []

    async def generate_front_portrait(self, character, style):
        self.fronts.append(character.identifier_in_scene)
        return SimpleNamespace(save=lambda path: Path(path).write_text("front", encoding="utf-8"))

    async def generate_side_portrait(self, character, front_image_path):
        raise RuntimeError("finish_reason=IMAGE_OTHER")

    async def generate_back_portrait(self, character, front_image_path):
        raise RuntimeError("finish_reason=IMAGE_OTHER")


class TestScriptPortraitsDoNotAbortTheRender(unittest.IsolatedAsyncioTestCase):
    """A script-only render used to crash on portraits the idea workflow already survived."""

    def _characters(self):
        return [
            CharacterInScene(idx=0, identifier_in_scene="A/B: Hero", is_visible=True, static_features="adult", dynamic_features="coat"),
            CharacterInScene(idx=1, identifier_in_scene="Caller", is_visible=False, static_features="", dynamic_features=None),
        ]

    async def test_failed_views_fall_back_and_unseen_characters_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = Script2VideoPipeline(chat_model=MagicMock(), image_generator=MagicMock(), video_generator=MagicMock(), working_dir=tmp)
            pipeline.character_portraits_generator = _PortraitGenerator()
            with self.assertLogs(level="WARNING"):
                registry = await pipeline.generate_character_portraits(self._characters(), None, "noir")

            self.assertEqual(pipeline.character_portraits_generator.fronts, ["A/B: Hero"])
            self.assertEqual(list(registry), ["A/B: Hero"])
            views = registry["A/B: Hero"]
            for view in ("front", "side", "back"):
                self.assertEqual(Path(views[view]["path"]).read_text(encoding="utf-8"), "front")
            # The name is not usable as a folder name as it stands.
            self.assertEqual(Path(views["front"]["path"]).parent.parent, Path(tmp) / "character_portraits")

    def test_a_character_without_portraits_adds_no_references(self):
        registry = {"Hero": {"front": {"path": "hero.png", "description": "front view"}}}
        self.assertEqual(_portrait_references(self._characters()[1:], registry), [])
        hero = CharacterInScene(idx=0, identifier_in_scene="Hero", is_visible=True, static_features="adult", dynamic_features=None)
        self.assertEqual(_portrait_references([hero, self._characters()[1]], registry), [("hero.png", "front view")])


NO_VISION_ERROR = "Error code: 400 - {'error': {'message': 'Multimodal data provided, but model does not support multimodal requests.'}}"


def _text_only_model(calls, answer):
    """A chat model that refuses any request carrying an image, as a text-only model does."""
    def respond(messages):
        has_images = any(isinstance(block, dict) and block.get("type") == "image_url" for block in messages[-1].content)
        calls.append(has_images)
        if has_images:
            raise RuntimeError(NO_VISION_ERROR)
        return AIMessage(content=json.dumps(answer(messages)))
    return RunnableLambda(respond)


class TestTextOnlyModelCanStillRender(unittest.IsolatedAsyncioTestCase):
    """A chat model that takes no images used to fail the render at the first keyframe."""

    def _pairs(self, tmp, count):
        pairs = []
        for index in range(count):
            path = Path(tmp) / f"ref_{index}.png"
            Image.new("RGB", (4, 4)).save(path)
            pairs.append((str(path), f"reference {index}"))
        return pairs

    async def test_references_are_chosen_from_descriptions(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            selector = ReferenceImageSelector(chat_model=_text_only_model(calls, lambda messages: {"ref_image_indices": [1], "text_prompt": "use Image 0"}))
            pairs = self._pairs(tmp, 3)
            with self.assertLogs(level="WARNING"):
                first = await selector.select_reference_images_and_generate_prompt(pairs, "the frame")
            self.assertEqual(first["reference_image_path_and_text_pairs"], [pairs[1]])
            self.assertEqual(first["text_prompt"], "use Image 0")
            self.assertEqual(calls, [True, False])
            # Once known, images are not sent again.
            await selector.select_reference_images_and_generate_prompt(pairs, "the next frame")
            self.assertEqual(calls, [True, False, False])

    async def test_a_long_reference_list_keeps_its_indices_straight(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            # Each answer picks the last image it was shown, so a mix-up between
            # the full list and the narrowed one picks the wrong file.
            def answer(messages):
                shown = sum(1 for block in messages[-1].content if block["text"].startswith("Image "))
                return {"ref_image_indices": [shown - 1], "text_prompt": "p"}
            selector = ReferenceImageSelector(chat_model=_text_only_model(calls, answer))
            pairs = self._pairs(tmp, 9)
            with self.assertLogs(level="WARNING"):
                result = await selector.select_reference_images_and_generate_prompt(pairs, "the frame")
            self.assertEqual(result["reference_image_path_and_text_pairs"], [pairs[8]])
            result = await selector.select_reference_images_and_generate_prompt(pairs, "the next frame")
            self.assertEqual(result["reference_image_path_and_text_pairs"], [pairs[8]])

    async def test_other_model_errors_still_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            def respond(messages):
                raise RuntimeError("Error code: 500 - upstream unavailable")
            selector = ReferenceImageSelector(chat_model=RunnableLambda(respond))
            with self.assertRaises(Exception):
                await selector.select_reference_images_and_generate_prompt(self._pairs(tmp, 2), "the frame")
            self.assertTrue(selector.sees_images)

    async def test_first_candidate_is_kept_when_candidates_cannot_be_compared(self):
        class Generator:
            def __init__(self):
                self.count = 0

            async def generate_single_image(self, **kwargs):
                self.count += 1
                return ImageOutput(fmt="pil", ext="png", data=Image.new("RGB", (16, 9), (self.count, 0, 0)))

        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            pipeline = Script2VideoPipeline(chat_model=_text_only_model(calls, lambda messages: {}), image_generator=Generator(), video_generator=MagicMock(), working_dir=tmp, num_image_candidates=2)
            directory = Path(tmp) / "candidates"
            with self.assertLogs(level="WARNING"):
                await pipeline.generate_and_select_best_image(
                    prompt="p", reference_image_paths=[], reference_image_path_and_text_pairs=[],
                    target_description="target", candidates_save_dir=str(directory),
                )
            record = json.loads((directory / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(record["status"], "selected")
            self.assertEqual(record["selection_method"], "first_valid_no_vision")
            # Asked once: a model that takes no images is not asked again.
            self.assertEqual(calls, [True])


class _TextOnlyAgentLLM:
    """An agent LLM that refuses any request carrying an image."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.saw_images = []

    async def complete(self, messages, tools):
        has_images = any(
            isinstance(message.get("content"), list) and any(block.get("type") == "image_url" for block in message["content"])
            for message in messages
        )
        self.saw_images.append(has_images)
        if has_images:
            raise RuntimeError(NO_VISION_ERROR)
        return self.responses.pop(0)


class TestTextOnlyModelCanStillViewImages(unittest.IsolatedAsyncioTestCase):
    """view_image used to fail the whole turn when the model takes no images."""

    async def test_the_turn_continues_without_the_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)

            def view(args):
                return ToolResult("view_image", True, "image loaded", {"path": "frame.png"}, model_content=[{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,ZmFrZQ=="}}])

            registry = ToolRegistry([ToolSpec("view_image", "View image", view, schema={"path": ToolArgumentSchema(str, True)})])
            look = AssistantMessage(tool_calls=[ToolCall(name="view_image", arguments={"path": "frame.png"})])
            llm = _TextOnlyAgentLLM([look, AssistantMessage(text="I cannot see images."), look, AssistantMessage(text="Still cannot.")])
            loop = AgentLoop(index, PromptBuilder(f"{tmp}/prompts", index, registry), registry, ToolExecutor(registry, index), llm)

            events = [event async for event in loop.stream_events("look at the frame")]
            self.assertFalse([event for event in events if event["type"] == "error"])
            self.assertEqual(events[-2]["assistant"], "I cannot see images.")
            self.assertEqual(llm.saw_images, [False, True, False])

            # Once known, images are not sent again.
            events = [event async for event in loop.stream_events("look again")]
            self.assertFalse([event for event in events if event["type"] == "error"])
            self.assertEqual(llm.saw_images[3:], [False, False])


if __name__ == "__main__":
    unittest.main()
