import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from agent_runtime import config as agent_config
from agent_runtime.aimax_adapters import _add_voice_track, _build_image_generator, _comfyui_generator
from agent_runtime.generation_settings import (
    SECONDS_PER_SHOT,
    SETTINGS_FILE,
    length_requirement,
    load_generation_settings,
    plan_duration,
    video_params,
    with_length_requirement,
)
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


class SettingsTests(unittest.TestCase):
    def test_load_sanitises_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / SETTINGS_FILE
            self.assertEqual(load_generation_settings(tmp), {"mode": "", "duration_seconds": 0.0, "enhance_images": False, "voice": False})
            path.write_text(json.dumps({"mode": "script2video", "duration_seconds": 95, "enhance_images": True, "voice": "yes"}), encoding="utf-8")
            self.assertEqual(load_generation_settings(tmp), {"mode": "script2video", "duration_seconds": 95.0, "enhance_images": True, "voice": False})
            path.write_text(json.dumps({"mode": "rm -rf", "duration_seconds": 99999}), encoding="utf-8")
            self.assertEqual(load_generation_settings(tmp)["mode"], "")
            self.assertEqual(load_generation_settings(tmp)["duration_seconds"], 600.0)
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_generation_settings(tmp)["duration_seconds"], 0.0)

    def test_duration_splits_into_shots_of_at_most_five_seconds(self):
        self.assertEqual(plan_duration(5, 16), (1, 81))
        self.assertEqual(plan_duration(8, 16), (2, 65))
        self.assertEqual(plan_duration(600, 16), (120, 81))
        for seconds in range(5, 601, 5):
            shots, frames = plan_duration(seconds, 16)
            self.assertEqual(frames % 4, 1)
            self.assertLessEqual((frames - 1) / 16, SECONDS_PER_SHOT)
            self.assertAlmostEqual(shots * (frames - 1) / 16, seconds, delta=shots * 0.25)

    def test_length_requirement_names_shots_and_scenes_once(self):
        self.assertEqual(length_requirement(0), "")
        self.assertIn("exactly 120 shot(s) in total, each about 5 seconds long, spread over 15 scene(s)", length_requirement(600))
        merged = with_length_requirement("For kids.", {"duration_seconds": 10})
        self.assertTrue(merged.startswith("For kids. The finished video must run about 10 seconds: exactly 2 shot(s)"))
        self.assertEqual(with_length_requirement(merged, {"duration_seconds": 10}), merged)
        self.assertEqual(with_length_requirement("For kids.", {"duration_seconds": 0}), "For kids.")

    def test_video_params_follow_the_configured_fps(self):
        self.assertEqual(video_params({"duration_seconds": 0}, 16), {})
        self.assertEqual(video_params({"duration_seconds": 10}, 24), {"frames": 121})

    def test_comfyui_video_generator_gets_the_frame_count(self):
        payload = {"video": {"provider": "comfyui", "workflow": "w.json", "params": {"fps": 24, "frames": 49, "steps": 4}}}
        created = {}

        class Recorder:
            def __init__(self, **kwargs):
                created.update(kwargs)

        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), patch.dict(os.environ, {}, clear=True):
            _comfyui_generator(Recorder, "video", {"duration_seconds": 10})
            self.assertEqual(created["params"], {"fps": 24, "frames": 121, "steps": 4})
            _comfyui_generator(Recorder, "video", {"duration_seconds": 0})
            self.assertEqual(created["params"], {"fps": 24, "frames": 49, "steps": 4})
            with patch.dict(os.environ, {"AIMAX_VIDEO_PARAMS": '{"steps": 8}'}):
                _comfyui_generator(Recorder, "video")
                self.assertEqual(created["params"], {"fps": 24, "frames": 49, "steps": 8})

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
        with patch("agent_runtime.aimax_adapters._build_plain_image_generator", return_value=inner), patch.dict(os.environ, {}, clear=True):
            self.assertIs(_build_image_generator(), inner)
            self.assertIsInstance(_build_image_generator(enhance=True), EnhancedImageGenerator)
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

    def test_novel_shots_are_collected_by_event_then_scene(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for event, scene, shot, line in [(10, 0, 0, "four"), (2, 1, 0, "three"), (2, 0, 1, "two"), (2, 0, 0, "one")]:
                folder = root / "videos" / f"event_{event}" / f"scene_{scene}" / "shots" / str(shot)
                folder.mkdir(parents=True)
                (folder / "shot_description.json").write_text(json.dumps({"audio_desc": f'[Speaker] A: "{line}"'}), encoding="utf-8")
                (folder / "video.mp4").write_bytes(b"v")
            self.assertEqual([shot["lines"] for shot in collect_shots(root)], [["one"], ["two"], ["three"], ["four"]])

    def test_voice_track_is_optional_and_never_fails_the_render(self):
        self.assertEqual(asyncio.run(_add_voice_track({"voice": False}, "x/final_video.mp4", None, "s")), {})
        with patch("utils.voiceover.add_voiceover", return_value={"lines": 3}) as speak:
            self.assertEqual(asyncio.run(_add_voice_track({"voice": True}, Path("x") / "final_video.mp4", None, "s")), {"voice_lines": 3})
            speak.assert_called_once_with(Path("x"))
        with patch("utils.voiceover.add_voiceover", side_effect=RuntimeError("no voices installed")):
            result = asyncio.run(_add_voice_track({"voice": True}, "x/final_video.mp4", None, "s"))
        self.assertEqual(result["voice_lines"], 0)
        self.assertIn("no voices installed", result["voice_error"])


if __name__ == "__main__":
    unittest.main()
