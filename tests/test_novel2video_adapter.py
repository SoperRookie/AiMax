import contextlib
import io
import json
import logging
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from interfaces import CharacterInEvent, CharacterInNovel, CharacterInScene, Event, Scene
from interfaces.environment import EnvironmentInScene
from agent_runtime.session_index import SessionIndex
from agent_runtime.tools import ToolRuntimeContext
from agent_runtime.aimax_adapters import AiMaxAdapters, _run_planning_step
from agents.global_information_planner import GlobalInformationPlanner, MergeCharactersAcrossScenesInEventResponse
from pipelines.novel2movie_pipeline import Novel2MoviePipeline


class FakeCompressor:
    def split(self, novel_text):
        return [novel_text]

    async def compress_single_novel_chunk(self, semaphore, index, novel_chunk):
        return index, f"compressed {novel_chunk}"

    def aggregate(self, chunks):
        return "\n".join(chunks)


class FakeEventExtractor:
    def extract_next_event(self, novel_text, extracted_events):
        return Event(index=len(extracted_events), is_last=True, description="Hero leaves home", process_chain=["Hero opens the door"])


class FakeKnowledgeBase:
    def similarity_search(self, process, k=10):
        return [SimpleNamespace(page_content="Hero opens the old wooden door.")]


class FakeReranker:
    async def __call__(self, documents, query, top_n):
        return [(documents[0], 0.95)]


class FakeSceneExtractor:
    def __init__(self):
        self.requirements = []

    async def get_next_scene(self, relevant_chunks, event, previous_scenes, user_requirement="", style=""):
        self.requirements.append((user_requirement, style))
        return Scene(
            idx=len(previous_scenes),
            is_last=True,
            environment=EnvironmentInScene(slugline="INT. HOUSE - DAY", description="A quiet room."),
            characters=[CharacterInScene(idx=0, identifier_in_scene="Hero", is_visible=True, static_features="adult", dynamic_features="coat")],
            script="<Hero> opens the door.",
        )


class FakeGlobalPlanner:
    async def merge_characters_across_scenes_in_event(self, event_idx, scenes):
        return [CharacterInEvent(index=0, identifier_in_event="Hero", active_scenes={0: "Hero"}, static_features="adult")]

    def merge_characters_to_existing_characters_in_novel(self, event_idx, existing_characters_in_novel, characters_in_event):
        return [CharacterInNovel(index=0, identifier_in_novel="Hero", active_events={event_idx: "Hero"}, static_features="adult")]


class FakeNovelPipeline:
    def __init__(self, working_dir: Path):
        self.working_dir = working_dir

    async def plan_text_artifacts(self, novel_text, user_requirement="", style="", progress=None, quiet=False):
        if progress:
            for stage in ["save_novel", "compress_novel", "extract_events", "retrieve_chunks", "extract_scenes", "merge_characters", "completed"]:
                progress(stage, stage, {})
        novel = self.working_dir / "novel"
        novel.mkdir(parents=True, exist_ok=True)
        (novel / "novel.txt").write_text(novel_text, encoding="utf-8")
        (novel / "novel_compressed.txt").write_text("compressed", encoding="utf-8")
        events = self.working_dir / "events"
        events.mkdir(parents=True, exist_ok=True)
        (events / "event_0.json").write_text(json.dumps(Event(index=0, is_last=True, description="d", process_chain=["p"]).model_dump()), encoding="utf-8")
        chunks = self.working_dir / "relevant_chunks" / "event_0"
        chunks.mkdir(parents=True, exist_ok=True)
        (chunks / "chunk_0-score_0.95.txt").write_text("chunk", encoding="utf-8")
        scenes = self.working_dir / "scenes" / "event_0"
        scenes.mkdir(parents=True, exist_ok=True)
        scene = Scene(idx=0, is_last=True, environment=EnvironmentInScene(slugline="INT. ROOM - DAY", description="room"), characters=[CharacterInScene(idx=0, identifier_in_scene="Hero", is_visible=True, static_features="adult", dynamic_features="coat")], script="<Hero> walks.")
        (scenes / "scene_0.json").write_text(json.dumps(scene.model_dump()), encoding="utf-8")
        event_level = self.working_dir / "global_information" / "characters" / "event_level"
        event_level.mkdir(parents=True, exist_ok=True)
        event_char = CharacterInEvent(index=0, identifier_in_event="Hero", active_scenes={0: "Hero"}, static_features="adult")
        (event_level / "event_0_characters.json").write_text(json.dumps([event_char.model_dump()]), encoding="utf-8")
        novel_level = self.working_dir / "global_information" / "characters" / "novel_level"
        novel_level.mkdir(parents=True, exist_ok=True)
        novel_char = CharacterInNovel(index=0, identifier_in_novel="Hero", active_events={0: "Hero"}, static_features="adult")
        (novel_level / "novel_characters_after_event_0.json").write_text(json.dumps([novel_char.model_dump()]), encoding="utf-8")
        return {}


class FakeMergeChain:
    async def ainvoke(self, messages):
        return MergeCharactersAcrossScenesInEventResponse(
            characters=[CharacterInEvent(index=0, identifier_in_event="Hero", active_scenes={0: "Hero"}, static_features="adult")]
        )


class FakeMergeChatModel:
    def __or__(self, parser):
        return FakeMergeChain()


class GlobalInformationPlannerCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_merge_event_characters_uses_scene_character_idx(self):
        planner = GlobalInformationPlanner.__new__(GlobalInformationPlanner)
        planner.chat_model = FakeMergeChatModel()
        scene = Scene(
            idx=0,
            is_last=True,
            environment=EnvironmentInScene(slugline="INT. ROOM - DAY", description="room"),
            characters=[CharacterInScene(idx=0, identifier_in_scene="Hero", is_visible=True, static_features="adult", dynamic_features="coat")],
            script="<Hero> walks.",
        )
        characters = await planner.merge_characters_across_scenes_in_event(event_idx=0, scenes=[scene])
        self.assertEqual(characters[0].identifier_in_event, "Hero")


class PlanningStepOutputSuppressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_planning_step_suppresses_stdout_stderr_and_warnings(self):
        async def noisy_step():
            print("NOISE_STDOUT")
            logging.warning("NOISE_WARNING")
            return "ok"

        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = await _run_planning_step("message", "stage", noisy_step(), runtime=None)
        self.assertEqual(result, "ok")
        self.assertNotIn("NOISE_STDOUT", stdout.getvalue())
        self.assertNotIn("NOISE_WARNING", stderr.getvalue())


class Novel2MoviePlanningTests(unittest.IsolatedAsyncioTestCase):
    async def test_plan_text_artifacts_writes_structured_text_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = Novel2MoviePipeline(
                novel_compressor=FakeCompressor(),
                event_extractor=FakeEventExtractor(),
                embeddings=SimpleNamespace(model="fake-embedding"),
                rerank_model=FakeReranker(),
                scene_extractor=FakeSceneExtractor(),
                global_information_planner=FakeGlobalPlanner(),
                image_generator=object(),
                rewriter=object(),
                script2video_pipeline=object(),
                working_dir=tmp,
            )
            events = []
            with patch("pipelines.novel2movie_pipeline.CacheBackedEmbeddings.from_bytes_store", return_value=object()), \
                 patch("pipelines.novel2movie_pipeline.FAISS.from_texts", return_value=FakeKnowledgeBase()):
                result = await pipeline.plan_text_artifacts("Hero opens a door.", progress=lambda stage, message, metadata=None: events.append(stage), quiet=True)
            self.assertEqual(events, ["save_novel", "compress_novel", "extract_events", "retrieve_chunks", "extract_scenes", "merge_characters", "completed"])
            root = Path(tmp)
            self.assertTrue((root / "novel" / "novel_compressed.txt").exists())
            self.assertTrue((root / "events" / "event_0.json").exists())
            self.assertTrue((root / "relevant_chunks" / "event_0" / "chunk_0-score_0.95.txt").exists())
            self.assertTrue((root / "scenes" / "event_0" / "scene_0.json").exists())
            self.assertTrue((root / "global_information" / "characters" / "novel_level" / "novel_characters_after_event_0.json").exists())
            self.assertFalse((root / "character_portraits").exists())
            self.assertFalse((root / "videos").exists())
            self.assertEqual(len(result["events"]), 1)


class FakeNovelRenderPipeline:
    def __init__(self, working_dir: Path):
        self.working_dir = Path(working_dir)

    async def render_video_artifacts(self, style, user_requirement="", progress=None, quiet=False, target_shots=0):
        self.target_shots = target_shots
        if progress:
            progress("novel_portraits_start", "portraits", {})
            progress("novel_scene_render_start", "scene", {"event_idx": 0, "scene_idx": 0})
            progress("novel_render_completed", "done", {"scene_count": 1})
        scene_dir = self.working_dir / "videos" / "event_0" / "scene_0"
        scene_dir.mkdir(parents=True, exist_ok=True)
        (scene_dir / "final_video.mp4").write_text("video", encoding="utf-8")
        (self.working_dir / "final_video.mp4").write_text("film", encoding="utf-8")
        return {
            "final_video_path": str(self.working_dir / "final_video.mp4"),
            "character_portraits_dir": str(self.working_dir / "character_portraits"),
            "scene_videos_dir": str(self.working_dir / "videos"),
            "scene_video_dirs": [str(scene_dir)],
            "scene_count": 1,
        }


def write_minimal_novel_artifacts(root: Path):
    novel = root / "novel2video"
    (novel / "novel").mkdir(parents=True, exist_ok=True)
    (novel / "novel" / "novel.txt").write_text("novel", encoding="utf-8")
    (novel / "novel" / "novel_compressed.txt").write_text("compressed", encoding="utf-8")
    events = novel / "events"
    events.mkdir(parents=True, exist_ok=True)
    (events / "event_0.json").write_text(json.dumps(Event(index=0, is_last=True, description="d", process_chain=["p"]).model_dump()), encoding="utf-8")
    chunks = novel / "relevant_chunks" / "event_0"
    chunks.mkdir(parents=True, exist_ok=True)
    (chunks / "chunk_0-score_0.95.txt").write_text("chunk", encoding="utf-8")
    scenes = novel / "scenes" / "event_0"
    scenes.mkdir(parents=True, exist_ok=True)
    scene = Scene(idx=0, is_last=True, environment=EnvironmentInScene(slugline="INT. ROOM - DAY", description="room"), characters=[CharacterInScene(idx=0, identifier_in_scene="Hero", is_visible=True, static_features="adult", dynamic_features="coat")], script="<Hero> walks.")
    (scenes / "scene_0.json").write_text(json.dumps(scene.model_dump()), encoding="utf-8")
    event_level = novel / "global_information" / "characters" / "event_level"
    event_level.mkdir(parents=True, exist_ok=True)
    event_char = CharacterInEvent(index=0, identifier_in_event="Hero", active_scenes={0: "Hero"}, static_features="adult")
    (event_level / "event_0_characters.json").write_text(json.dumps([event_char.model_dump()]), encoding="utf-8")
    novel_level = novel / "global_information" / "characters" / "novel_level"
    novel_level.mkdir(parents=True, exist_ok=True)
    novel_char = CharacterInNovel(index=0, identifier_in_novel="Hero", active_events={0: "Hero"}, static_features="adult")
    (novel_level / "novel_characters_after_event_0.json").write_text(json.dumps([novel_char.model_dump()]), encoding="utf-8")


class NovelAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_novel_initializes_named_empty_active_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            empty = index.create(project_name="Novel draft")
            adapter = AiMaxAdapters(Path(tmp), index)
            with patch("agent_runtime.aimax_adapters._build_novel_pipeline", side_effect=lambda working_dir: FakeNovelPipeline(Path(working_dir))):
                result = await adapter.aimax_novel_planning({"novel_text": "Hero opens a door."})
            self.assertTrue(result.ok)
            payload = json.loads(result.content)
            self.assertEqual(payload["session_id"], empty["session_id"])
            self.assertEqual(index.active()["project_name"], "Novel draft")
            self.assertEqual(len(index.load()["sessions"]), 1)

    async def test_missing_rag_config_returns_tool_error_and_marks_session_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            adapter = AiMaxAdapters(Path(tmp), index)
            with patch.dict("os.environ", {"AIMAX_LLM_API_KEY": "llm-key", "AIMAX_LLM_BASE_URL": "https://llm.test/v1"}, clear=True), \
                 patch("agent_runtime.aimax_adapters._build_embedding_model", side_effect=RuntimeError("embedding config missing")):
                result = await adapter.aimax_novel_planning({"novel_text": "Hero opens a door."})
            self.assertFalse(result.ok)
            self.assertIn("embedding", result.content.lower())
            self.assertEqual(index.active()["stage"], "error")

    async def test_success_writes_novel2video_artifacts_and_marks_novel_planned(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            adapter = AiMaxAdapters(Path(tmp), index)
            progress_events = []
            runtime = ToolRuntimeContext("aimax_novel_planning", "aimax_novel_planning", turn_id="turn-test", progress_callback=progress_events.append)
            with patch("agent_runtime.aimax_adapters._build_novel_pipeline", side_effect=lambda working_dir: FakeNovelPipeline(Path(working_dir))):
                result = await adapter.aimax_novel_planning({"novel_text": "Hero opens a door.", "style": "noir"}, runtime)
            self.assertTrue(result.ok)
            payload = json.loads(result.content)
            root = Path(tmp) / payload["working_dir"]
            self.assertTrue((root / "novel2video" / "novel" / "novel_compressed.txt").exists())
            self.assertTrue((root / "novel2video" / "events" / "event_0.json").exists())
            self.assertIn("novel2video/scenes/event_*/scene_*.json", payload["generated"])
            self.assertFalse(payload["ready_for_scene_render"])
            self.assertEqual(index.active()["stage"], "novel_planned")
            stages = [event["progress"]["stage"] for event in progress_events if event.get("type") == "tool_progress"]
            self.assertIn("novel_plan_text_artifacts", stages)
            self.assertIn("merge_characters", stages)

    async def test_render_video_routes_novel2video_with_mock_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            record = index.create(idea="novel", user_requirement="scene render", style="noir")
            root = Path(tmp) / record["working_dir"]
            write_minimal_novel_artifacts(root)
            adapter = AiMaxAdapters(Path(tmp), index)
            progress_events = []
            runtime = ToolRuntimeContext("aimax_render_video", "aimax_render_video", turn_id="turn-test", progress_callback=progress_events.append)
            with patch.dict("os.environ", {"AIMAX_IMAGE_NUM_CANDIDATES": "3"}), \
                 patch("agent_runtime.aimax_adapters._build_chat_model", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._build_image_generator", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._build_video_generator", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._build_novel_render_pipeline", side_effect=lambda working_dir, chat_model, image_generator, video_generator, num_image_candidates=2: FakeNovelRenderPipeline(Path(working_dir))) as factory:
                result = await adapter.aimax_render_video({}, runtime)
            self.assertTrue(result.ok)
            self.assertEqual(factory.call_args.kwargs["num_image_candidates"], 3)
            payload = json.loads(result.content)
            self.assertEqual(payload["render_mode"], "novel2video")
            self.assertTrue(payload["scene_render_completed"])
            self.assertEqual(Path(payload["final_video_path"]), Path(record["working_dir"]) / "novel2video" / "final_video.mp4")
            self.assertEqual(payload["scene_count"], 1)
            self.assertEqual(index.get(record["session_id"])["stage"], "rendered")
            self.assertTrue(index.artifact_checklist(record["session_id"])["novel2video/final_video.mp4"])
            self.assertTrue((root / "novel2video" / "videos" / "event_0" / "scene_0" / "final_video.mp4").exists())
            stages = [event["progress"]["stage"] for event in progress_events if event.get("type") == "tool_progress"]
            self.assertIn("novel_scene_render_start", stages)
            self.assertIn("novel_render_completed", stages)


class FakeScenePipeline:
    """Stands in for Script2VideoPipeline: records each scene's call and leaves a scene film behind."""

    def __init__(self):
        self.working_dir = ""
        self.calls = []

    async def __call__(self, script, user_requirement, style, characters, character_portraits_registry, quiet=False, progress=None):
        self.calls.append({"dir": self.working_dir, "user_requirement": user_requirement, "portraits": character_portraits_registry})
        path = Path(self.working_dir) / "final_video.mp4"
        path.write_text("scene", encoding="utf-8")
        return str(path)


class FakePortraitGenerator:
    async def generate_single_image(self, prompt, size, reference_image_paths=None):
        return SimpleNamespace(save=lambda path: Path(path).write_text("png", encoding="utf-8"))


async def _identity(prompt):
    return prompt


class Novel2MovieCompletenessTests(unittest.IsolatedAsyncioTestCase):
    """The novel workflow used to drop the user's requirement and stop at per-scene videos."""

    def _pipeline(self, working_dir, **overrides):
        parts = dict(
            novel_compressor=FakeCompressor(),
            event_extractor=FakeEventExtractor(),
            embeddings=SimpleNamespace(model="fake-embedding"),
            rerank_model=FakeReranker(),
            scene_extractor=FakeSceneExtractor(),
            global_information_planner=FakeGlobalPlanner(),
            image_generator=FakePortraitGenerator(),
            rewriter=_identity,
            script2video_pipeline=FakeScenePipeline(),
            working_dir=str(working_dir),
        )
        parts.update(overrides)
        return Novel2MoviePipeline(**parts)

    async def test_planning_hands_requirement_and_style_to_scene_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipeline = self._pipeline(tmp)
            with patch("pipelines.novel2movie_pipeline.CacheBackedEmbeddings.from_bytes_store", return_value=object()), \
                 patch("pipelines.novel2movie_pipeline.FAISS.from_texts", return_value=FakeKnowledgeBase()):
                await pipeline.plan_text_artifacts("Hero opens a door.", user_requirement="keep it for children", style="watercolour", quiet=True)
            self.assertEqual(pipeline.scene_extractor.requirements, [("keep it for children", "watercolour")])

    def test_scene_prompt_carries_the_requirements_only_when_given(self):
        from agents.scene_extractor import adaptation_requirements

        self.assertEqual(adaptation_requirements("", " "), "")
        section = adaptation_requirements("keep it for children", "watercolour")
        self.assertIn("User requirement: keep it for children", section)
        self.assertIn("Visual style: watercolour", section)

    def test_shot_budget_is_shared_between_scenes(self):
        from pipelines.novel2movie_pipeline import _shots_per_scene

        self.assertEqual(_shots_per_scene(0, 3), [0, 0, 0])
        self.assertEqual(_shots_per_scene(7, 3), [3, 2, 2])
        self.assertEqual(_shots_per_scene(2, 3), [1, 1, 1])  # a scene cannot have no shots

    async def test_render_joins_scenes_into_one_final_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_minimal_novel_artifacts(Path(tmp))
            novel_dir = Path(tmp) / "novel2video"
            pipeline = self._pipeline(novel_dir)
            joined = []

            def fake_concat(video_paths, output_path):
                joined.append(list(video_paths))
                Path(output_path).write_text("film", encoding="utf-8")

            stages = []
            with patch("pipelines.novel2movie_pipeline.concatenate_video_files", side_effect=fake_concat):
                result = await pipeline.render_video_artifacts(style="noir", user_requirement="slow pace", target_shots=4, quiet=True, progress=lambda stage, message, metadata=None: stages.append(stage))

            scene_film = novel_dir / "videos" / "event_0" / "scene_0" / "final_video.mp4"
            self.assertEqual(joined, [[str(scene_film)]])
            self.assertEqual(Path(result["final_video_path"]), novel_dir / "final_video.mp4")
            self.assertTrue((novel_dir / "final_video.mp4").exists())
            self.assertIn("concat_done", stages)
            call = pipeline.script2video_pipeline.calls[0]
            self.assertIn("slow pace", call["user_requirement"])
            self.assertIn("exactly 4 shot(s)", call["user_requirement"])
            self.assertTrue(Path(call["portraits"]["Hero"]["portrait"]["path"]).exists())

    async def test_render_survives_a_character_reference_that_points_nowhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_minimal_novel_artifacts(Path(tmp))
            novel_dir = Path(tmp) / "novel2video"
            event_level = novel_dir / "global_information" / "characters" / "event_level" / "event_0_characters.json"
            ghost = CharacterInEvent(index=0, identifier_in_event="Hero", active_scenes={0: "Nobody", 9: "Hero"}, static_features="adult")
            event_level.write_text(json.dumps([ghost.model_dump()]), encoding="utf-8")
            pipeline = self._pipeline(novel_dir)
            with patch("pipelines.novel2movie_pipeline.concatenate_video_files", side_effect=lambda paths, output: Path(output).write_text("film", encoding="utf-8")):
                result = await pipeline.render_video_artifacts(style="noir", quiet=True)
            self.assertEqual(result["scene_count"], 1)
            # No scene portrait could be drawn for Hero, so the scene is rendered without one.
            self.assertEqual(pipeline.script2video_pipeline.calls[0]["portraits"], {})


class NovelRenderSettingsTests(unittest.IsolatedAsyncioTestCase):
    async def test_render_applies_length_and_voice_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            index = SessionIndex(tmp)
            record = index.create(idea="novel", style="noir")
            root = Path(tmp) / record["working_dir"]
            write_minimal_novel_artifacts(root)
            (root / ".generation_settings.json").write_text(json.dumps({"mode": "novel2video", "duration_seconds": 30, "voice": True}), encoding="utf-8")
            pipelines = []

            def factory(working_dir, chat_model, image_generator, video_generator, num_image_candidates=2):
                pipelines.append(FakeNovelRenderPipeline(Path(working_dir)))
                return pipelines[-1]

            with patch("agent_runtime.aimax_adapters._build_chat_model", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._build_image_generator", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._build_video_generator", return_value=object()), \
                 patch("agent_runtime.aimax_adapters._gpu_turns", return_value=None), \
                 patch("agent_runtime.aimax_adapters._build_novel_render_pipeline", side_effect=factory), \
                 patch("utils.voiceover.add_voiceover", return_value={"lines": 2}) as speak:
                result = await AiMaxAdapters(Path(tmp), index).aimax_render_video({})
            self.assertTrue(result.ok, result.content)
            self.assertEqual(pipelines[0].target_shots, 6)  # 30 seconds at 5 seconds a shot
            speak.assert_called_once_with(root / "novel2video")
            self.assertEqual(json.loads(result.content)["voice_lines"], 2)


if __name__ == "__main__":
    unittest.main()
