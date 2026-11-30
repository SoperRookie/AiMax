import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main_webjob
from agent_runtime.models import ToolResult
from agent_runtime.session_index import SessionIndex


class FakeAdapters:
    plan_ok = True
    render_ok = True

    def __init__(self, workspace, sessions):
        self.sessions = sessions

    async def aimax_narrative_planning(self, args, runtime):
        self.__class__.planned = dict(args)
        runtime.emit_progress("Writing the story", stage="develop_story")
        runtime.emit_progress("Extracting characters", stage="extract_characters")
        runtime.emit_progress("Designing storyboard", stage="design_storyboard")
        runtime.emit_progress("Planning done", stage="completed")
        if not self.plan_ok:
            return ToolResult("plan", False, "LLM timed out", {"session_id": args["session_id"]})
        return ToolResult("plan", True, "", {"session_id": args["session_id"]})

    async def aimax_render_video(self, args, runtime):
        runtime.emit_progress("Portraits", stage="character_portraits_start")
        if not self.render_ok:
            return ToolResult("render", False, "ComfyUI is not running", {})
        return ToolResult("render", True, "", {"final_video_path": f".working_dir/{args['session_id']}/idea2video/final_video.mp4"})


class WebJobTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        previous = Path.cwd()
        os.chdir(self.workspace)
        self.addCleanup(os.chdir, previous)
        FakeAdapters.plan_ok = FakeAdapters.render_ok = True

    def run_job(self, request):
        events = []
        with patch("agent_runtime.aimax_adapters.AiMaxAdapters", FakeAdapters):
            result = asyncio.run(main_webjob.run(request, events.append))
        return result, events

    def test_planning_phase_follows_the_timeline_and_never_goes_back(self):
        phase = 0
        seen = []
        for stage in ["starting", "develop_story", "extract_characters", "write_script", "design_storyboard", "decompose_shots", "completed"]:
            phase = main_webjob.planning_phase(stage, phase)
            seen.append(phase)
        self.assertEqual(seen, [0, 0, 1, 1, 2, 2, 2])

    def test_new_project_plans_then_renders(self):
        result, events = self.run_job({"idea": "a fox in snow", "style": "cinematic", "project_name": "Fox"})
        session_id = events[0]["session_id"]
        self.assertEqual(events[0]["type"], "session")
        self.assertEqual(SessionIndex(self.workspace).get(session_id)["project_name"], "Fox")
        self.assertEqual(FakeAdapters.planned["idea"], "a fox in snow")
        self.assertEqual([event["phase"] for event in events[1:]], [0, 1, 2, 2, 3])
        self.assertEqual(result, {"ok": True, "session_id": session_id, "final_video": f".working_dir/{session_id}/idea2video/final_video.mp4"})

    def test_existing_project_is_resumed(self):
        session_id = SessionIndex(self.workspace).create(project_name="Old")["session_id"]
        result, events = self.run_job({"idea": "again", "session_id": session_id})
        self.assertEqual(events[0], {"type": "session", "session_id": session_id})
        self.assertTrue(result["ok"])

    def test_planning_failure_skips_render(self):
        FakeAdapters.plan_ok = False
        result, events = self.run_job({"idea": "x"})
        self.assertEqual((result["ok"], result["error"]), (False, "LLM timed out"))
        self.assertNotIn(3, [event.get("phase") for event in events])

    def test_render_failure_is_reported(self):
        FakeAdapters.render_ok = False
        result, _ = self.run_job({"idea": "x"})
        self.assertEqual((result["ok"], result["error"]), (False, "ComfyUI is not running"))


if __name__ == "__main__":
    unittest.main()
