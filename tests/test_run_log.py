import logging
import tempfile
import unittest

from agent_runtime.aimax_adapters import _suppress_pipeline_output
from agent_runtime.session_index import pin_process_session
from agent_runtime.run_log import close_run_log, log_event, run_log_active, setup_run_log


class RunLogTests(unittest.TestCase):
    def setUp(self):
        self.root_level = logging.getLogger().level
        self.addCleanup(lambda: logging.getLogger().setLevel(self.root_level))
        self.addCleanup(close_run_log)

    def _text(self, path):
        for handler in logging.getLogger().handlers:
            handler.flush()
        return path.read_text(encoding="utf-8")

    def test_events_and_logging_are_written_to_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = setup_run_log(tmp)
            pin_process_session("session-1")
            self.addCleanup(pin_process_session, None)
            self.assertEqual(path.parent.as_posix(), f"{tmp.replace(chr(92), '/')}/.aimax/logs")
            self.assertEqual(setup_run_log(tmp), path)

            log_event({"type": "tool_start", "tool": {"name": "aimax_render_video", "arguments": {"session_id": "s"}}})
            log_event({"type": "tool_progress", "tool": {"name": "aimax_render_video"}, "progress": {"stage": "video_clip_start", "message": "Generating video clip for shot 3"}})
            log_event({"type": "tool_result", "tool_result": {"name": "aimax_render_video", "ok": False, "content": "Render failed: 中文 400"}})
            log_event({"type": "token", "delta": "not logged"})
            logging.getLogger("pipelines").warning("a pipeline warning")

            text = self._text(path)
            close_run_log()
            self.assertIn("session-1", text)
            self.assertIn("tool aimax_render_video started", text)
            self.assertIn("[video_clip_start] Generating video clip for shot 3", text)
            self.assertIn("tool aimax_render_video failed: Render failed: 中文 400", text)
            self.assertIn("a pipeline warning", text)
            self.assertNotIn("not logged", text)

    def test_pipeline_warnings_reach_the_log_while_output_is_suppressed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = setup_run_log(tmp)
            with _suppress_pipeline_output():
                print("discarded")
                logging.warning("choosing references from descriptions only")
            text = self._text(path)
            close_run_log()
            self.assertIn("choosing references from descriptions only", text)
            self.assertNotIn("discarded", text)

    def test_without_the_log_nothing_is_written_and_warnings_stay_off_stderr(self):
        self.assertFalse(run_log_active())
        log_event({"type": "error", "message": "ignored"})
        with _suppress_pipeline_output():
            self.assertEqual(logging.root.manager.disable, logging.WARNING)
        self.assertNotEqual(logging.root.manager.disable, logging.WARNING)


if __name__ == "__main__":
    unittest.main()
