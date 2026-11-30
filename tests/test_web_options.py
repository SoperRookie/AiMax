import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import main_webjob
from agent_runtime import config as agent_config
from agent_runtime.aimax_adapters import _build_image_generator
from interfaces.image_output import ImageOutput
from tools.image_enhancer import ENHANCE_PROMPT, EnhancedImageGenerator
from utils.voiceover import collect_shots, dialogue_lines


class FakeImageGenerator:
    def __init__(self, fail_second=False):
        self.calls = []
        self.fail_second = fail_second

    async def generate_single_image(self, prompt, reference_image_paths=None, **kwargs):
        self.calls.append((prompt, [Path(path).is_file() for path in reference_image_paths or []], kwargs))
        if self.fail_second and len(self.calls) == 2:
            raise RuntimeError("backend busy")
        return ImageOutput(fmt="pil", ext="png", data=Image.new("RGB", (8, 8), "red" if len(self.calls) == 1 else "blue"))


class DurationTests(unittest.TestCase):
    def test_duration_splits_into_shots_of_at_most_five_seconds(self):
        self.assertEqual(main_webjob.plan_duration(5, 16), (1, 81))
        self.assertEqual(main_webjob.plan_duration(8, 16), (2, 65))
        self.assertEqual(main_webjob.plan_duration(60, 16), (12, 81))
        for seconds in range(5, 61):
            shots, frames = main_webjob.plan_duration(seconds, 16)
            self.assertEqual(frames % 4, 1)
            self.assertLessEqual((frames - 1) / 16, main_webjob.SECONDS_PER_SHOT)
            self.assertAlmostEqual(shots * (frames - 1) / 16, seconds, delta=shots * 0.25)

    def test_options_become_environment_overrides_and_a_requirement(self):
        payload = {"video": {"provider": "comfyui", "workflow": "w.json", "params": {"fps": 24, "frames": 49}}}
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), patch.dict(os.environ, {}, clear=True):
            requirement = main_webjob.apply_options({"duration_seconds": 10, "enhance_images": True})
            self.assertIn("exactly 2 shot(s)", requirement)
            self.assertIn("exactly 120 shot(s) in total, each about 5 seconds long, spread over 15 scene(s)", main_webjob.apply_options({"duration_seconds": 600}))
            self.assertIn("exactly 120 shot(s)", main_webjob.apply_options({"duration_seconds": 9999}))
            main_webjob.apply_options({"duration_seconds": 10})
            self.assertEqual(os.environ["AIMAX_IMAGE_ENHANCE"], "1")
            self.assertEqual(json.loads(os.environ["AIMAX_VIDEO_PARAMS"]), {"frames": 121})
            # The override reaches the generator's params, leaving the other values alone.
            self.assertEqual(agent_config.comfyui_options("video")["params"], {"fps": 24, "frames": 121})
            self.assertEqual(main_webjob.apply_options({}), "")

    def test_bad_params_override_is_reported(self):
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": {}), patch.dict(os.environ, {"AIMAX_VIDEO_PARAMS": "{oops"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "AIMAX_VIDEO_PARAMS must be a JSON object"):
                agent_config.comfyui_options("video")


class EnhancerTests(unittest.TestCase):
    def test_second_pass_uses_the_first_image_as_reference(self):
        inner = FakeImageGenerator()
        output = asyncio.run(EnhancedImageGenerator(inner).generate_single_image(prompt="a cat", reference_image_paths=[], size="1600x900"))
        self.assertEqual(output.data.getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(inner.calls[0][0], "a cat")
        self.assertEqual(inner.calls[1], (ENHANCE_PROMPT, [True], {"size": "1600x900"}))

    def test_failed_second_pass_keeps_the_first_image(self):
        inner = FakeImageGenerator(fail_second=True)
        with self.assertLogs(level="WARNING"):
            output = asyncio.run(EnhancedImageGenerator(inner).generate_single_image(prompt="a cat"))
        self.assertEqual(output.data.getpixel((0, 0)), (255, 0, 0))

    def test_factory_wraps_only_when_enabled(self):
        inner = FakeImageGenerator()
        with patch("agent_runtime.aimax_adapters._build_plain_image_generator", return_value=inner):
            with patch.dict(os.environ, {}, clear=True):
                self.assertIs(_build_image_generator(), inner)
            with patch.dict(os.environ, {"AIMAX_IMAGE_ENHANCE": "1"}):
                self.assertIsInstance(_build_image_generator(), EnhancedImageGenerator)


class VoiceoverTests(unittest.TestCase):
    def test_dialogue_lines_keep_only_spoken_text(self):
        audio = (
            '[Sound Effect] Soft thump. [Speaker] Hǔgē (whispering): "The vines grow where the moonbeam touches the moss." '
            "[Ambient Sound] Gentle rustling. [Speaker] 胖橘: “快跟上！\n相信我！”"
        )
        self.assertEqual(dialogue_lines(audio), ["The vines grow where the moonbeam touches the moss.", "快跟上！ 相信我！"])
        self.assertEqual(dialogue_lines("[Sound Effect] wind. [Ambient Sound] birds."), [])
        self.assertEqual(dialogue_lines(""), [])

    def test_shots_are_collected_in_playback_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for scene, shot, line in [(1, 0, "three"), (0, 10, "two"), (0, 2, "one"), (0, 3, None)]:
                folder = root / f"scene_{scene}" / "shots" / str(shot)
                folder.mkdir(parents=True)
                (folder / "shot_description.json").write_text(json.dumps({"audio_desc": f'[Speaker] A: "{line}"'}), encoding="utf-8")
                if line:  # shot 3 was never rendered
                    (folder / "video.mp4").write_bytes(b"v")
            self.assertEqual([shot["lines"] for shot in collect_shots(root)], [["one"], ["two"], ["three"]])


if __name__ == "__main__":
    unittest.main()
