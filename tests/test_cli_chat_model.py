import asyncio
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from agent_runtime import config as agent_config
from agent_runtime.aimax_adapters import _build_chat_model
from agent_runtime.cli_chat_model import CliChatModel, CliChatModelError, preset_command, render_prompt

IMAGE_MESSAGE = HumanMessage(content=[{"type": "text", "text": "pick one"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}])


class FakeVision:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return AIMessage(content="from vision")

    async def ainvoke(self, messages):
        return self.invoke(messages)


class CliChatModelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # A stand-in CLI: reports how it received the prompt and where it ran.
        self.script = Path(temporary.name) / "fake_cli.py"
        self.script.write_text(
            textwrap.dedent(
                """
                import os, sys
                sys.stdout.reconfigure(encoding="utf-8")
                args = sys.argv[1:]
                if args[:1] == ["fail"]:
                    sys.stderr.write("not logged in"); sys.exit(3)
                if args[:1] == ["file"]:
                    print("FILE:" + open(args[1], encoding="utf-8").read())
                elif args[:1] == ["arg"]:
                    print("ARG:" + args[1])
                else:
                    print("STDIN:" + sys.stdin.buffer.read().decode("utf-8"))
                print("CWD_HAS_GIT:" + str(os.path.exists(".git")))
                """
            ),
            encoding="utf-8",
        )

    def model(self, *arguments, **kwargs):
        return CliChatModel(command=[sys.executable, str(self.script), *arguments], **kwargs)

    def test_render_prompt_labels_roles_and_flags_images(self):
        prompt, has_image = render_prompt([SystemMessage(content="be brief"), HumanMessage(content="你好")])
        self.assertEqual(prompt, "## Instructions\n\nbe brief\n\n## Request\n\n你好")
        self.assertFalse(has_image)
        prompt, has_image = render_prompt([IMAGE_MESSAGE])
        self.assertTrue(has_image)
        self.assertNotIn("AAAA", prompt)

    def test_prompt_goes_to_stdin_by_default_and_runs_outside_the_repo(self):
        text = '写一个故事 100% "quoted" & more'
        reply = self.model().invoke([("system", "sys"), ("human", text)]).content
        self.assertIn(f"STDIN:## Instructions\n\nsys\n\n## Request\n\n{text}", reply)
        self.assertIn("CWD_HAS_GIT:False", reply)

    def test_prompt_file_and_inline_placeholders(self):
        self.assertIn("FILE:## Request\n\nhello", self.model("file", "{prompt_file}").invoke("hello").content)
        self.assertIn("ARG:## Request\n\nhello", self.model("arg", "{prompt}").invoke("hello").content)

    def test_async_call_matches_sync(self):
        reply = asyncio.run(self.model().ainvoke("异步")).content
        self.assertIn("STDIN:## Request\n\n异步", reply)

    def test_failure_reports_stderr(self):
        with self.assertRaisesRegex(CliChatModelError, "exited with code 3: not logged in"):
            self.model("fail").invoke("x")
        with self.assertRaisesRegex(CliChatModelError, "exited with code 3: not logged in"):
            asyncio.run(self.model("fail").ainvoke("x"))

    def test_images_go_to_the_vision_fallback(self):
        vision = FakeVision()
        model = self.model(vision_fallback=vision)
        self.assertEqual(model.invoke([IMAGE_MESSAGE]).content, "from vision")
        self.assertEqual(asyncio.run(model.ainvoke([IMAGE_MESSAGE])).content, "from vision")
        self.assertEqual(vision.calls, 2)
        self.assertIn("STDIN:", model.invoke("text only").content)
        self.assertIn("cannot be shown", self.model().invoke([IMAGE_MESSAGE]).content)

    def test_presets_resolve_installed_tools_and_reject_missing_ones(self):
        with patch("agent_runtime.cli_chat_model.shutil.which", lambda name: f"/bin/{name}" if name == "cursor-agent" else None):
            self.assertEqual(preset_command("Cursor", "gpt")[:3], ["/bin/cursor-agent", "--model", "gpt"])
            with self.assertRaisesRegex(CliChatModelError, "Codex is not installed"):
                preset_command("codex")
        with self.assertRaisesRegex(CliChatModelError, "Unknown llm.cli"):
            preset_command("emacs")

    def test_agent_factory_prefers_cli_and_keeps_api_model_for_vision(self):
        payload = {"llm": {"command": ["my-cli", "--print"], "api_key": "k", "model": "m", "base_url": "http://127.0.0.1:1/v1"}}
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), patch.dict(os.environ, {}, clear=True):
            model = _build_chat_model()
            self.assertIsInstance(model, CliChatModel)
            self.assertEqual(model.command, ["my-cli", "--print"])
            self.assertIsNotNone(model.vision_fallback)
            with patch("agent_runtime.cli_chat_model.shutil.which", lambda name: f"/bin/{name}"), patch.dict(os.environ, {"AIMAX_LLM_CLI": "claude"}):
                self.assertEqual(_build_chat_model().command[0], "/bin/claude")
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": {"llm": {"api_key": "k"}}), patch.dict(os.environ, {}, clear=True):
            self.assertNotIsInstance(_build_chat_model(), CliChatModel)


if __name__ == "__main__":
    unittest.main()
