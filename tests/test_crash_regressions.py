"""Regression tests for small crash bugs in helper stringification paths."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from agent_runtime.context_compactor import ContextCompactor
from interfaces import CharacterInScene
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


if __name__ == "__main__":
    unittest.main()
