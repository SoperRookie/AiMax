import asyncio
import base64
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from langchain_core.messages import HumanMessage, SystemMessage

from agent_runtime import config as agent_config
from agent_runtime.aimax_adapters import _build_chat_model
from agent_runtime.cli_chat_model import CliChatModel, CliChatModelError, CliCommand, preset_command, render_prompt

PNG = b"\x89PNG fake image bytes"
IMAGE_MESSAGE = HumanMessage(content=[
    {"type": "text", "text": "pick one"},
    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(PNG).decode()}},
    {"type": "image_url", "image_url": {"url": base64.b64encode(PNG).decode()}},
    {"type": "image_url", "image_url": {"url": "https://example.com/remote.png"}},
])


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
                if args[:1] == ["look"]:
                    seen = sorted(name for name in os.listdir(".") if name.startswith("image_"))
                    print("IMAGES:" + ",".join(f"{name}={os.path.getsize(name)}" for name in seen))
                    print("ARGS:" + " ".join(args))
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
        prompt, images = render_prompt([SystemMessage(content="be brief"), HumanMessage(content="你好")])
        self.assertEqual(prompt, "## Instructions\n\nbe brief\n\n## Request\n\n你好")
        self.assertEqual(images, [])
        prompt, images = render_prompt([IMAGE_MESSAGE])
        self.assertEqual(images, [(PNG, "jpg"), (PNG, "png")])
        self.assertIn("[image file: image_1.jpg]\n[image file: image_2.png]\n[an image was attached here; it cannot be shown to you]", prompt)
        self.assertNotIn(base64.b64encode(PNG).decode(), prompt)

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

    def test_images_are_saved_next_to_the_cli_and_named_in_the_prompt(self):
        reply = self.model("look").invoke([IMAGE_MESSAGE]).content
        self.assertIn(f"IMAGES:image_1.jpg={len(PNG)},image_2.png={len(PNG)}", reply)
        self.assertIn("files in the current directory: image_1.jpg, image_2.png", reply)
        self.assertIn("IMAGES:image_1.jpg", asyncio.run(self.model("look").ainvoke([IMAGE_MESSAGE])).content)
        # A text-only call gets no image note.
        self.assertNotIn("Attached images", self.model().invoke("text only").content)

    def test_a_preset_can_switch_arguments_or_add_a_flag_for_images(self):
        base = (sys.executable, str(self.script))
        switching = CliChatModel(command=CliCommand(arguments=(*base,), image_arguments=(*base, "look", "--tools", "Read")))
        self.assertIn("ARGS:look --tools Read", switching.invoke([IMAGE_MESSAGE]).content)
        self.assertNotIn("ARGS:", switching.invoke("text only").content)
        flagged = CliChatModel(command=CliCommand(arguments=(*base, "look", "-"), image_flag="--image"))
        self.assertIn("ARGS:look --image image_1.jpg --image image_2.png -", flagged.invoke([IMAGE_MESSAGE]).content)

    def test_presets_resolve_installed_tools_and_reject_missing_ones(self):
        with patch("agent_runtime.cli_chat_model.shutil.which", lambda name: f"/bin/{name}" if name == "cursor-agent" else None):
            self.assertEqual(preset_command("Cursor", "gpt")[:3], ("/bin/cursor-agent", "--model", "gpt"))
            with self.assertRaisesRegex(CliChatModelError, "Codex is not installed"):
                preset_command("codex")
        with self.assertRaisesRegex(CliChatModelError, "Unknown llm.cli"):
            preset_command("emacs")
        with patch("agent_runtime.cli_chat_model.shutil.which", lambda name: f"/bin/{name}"):
            claude = preset_command("claude", "haiku")
            self.assertEqual(claude[:3], ("/bin/claude", "--model", "haiku"))
            self.assertEqual(claude.arguments[-2:], ("--tools", ""))
            self.assertEqual(claude.image_arguments[-4:], ("--tools", "Read", "--allowedTools", "Read"))
            self.assertEqual(preset_command("codex").image_flag, "--image")

    def test_a_cli_brain_replaces_the_api_model_everywhere(self):
        from agent_runtime.cli_agent_llm import CliAgentLLM
        from agent_runtime.llm import OpenAICompatibleLLM, default_agent_llm

        payload = {"llm": {"command": ["my-cli", "--print"], "api_key": "k", "model": "m", "base_url": "http://127.0.0.1:1/v1"}}
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": payload), patch.dict(os.environ, {}, clear=True):
            model = _build_chat_model()
            self.assertIsInstance(model, CliChatModel)
            self.assertEqual(tuple(model.command), ("my-cli", "--print"))
            agent = default_agent_llm()
            self.assertIsInstance(agent, CliAgentLLM)
            self.assertEqual(tuple(agent.command), ("my-cli", "--print"))
            with patch("agent_runtime.cli_chat_model.shutil.which", lambda name: f"/bin/{name}"), patch.dict(os.environ, {"AIMAX_LLM_CLI": "claude"}):
                self.assertEqual(_build_chat_model().command[0], "/bin/claude")
        with patch.object(agent_config, "load_agent_config", lambda workspace_root=".": {"llm": {"api_key": "k"}}), patch.dict(os.environ, {}, clear=True):
            self.assertNotIsInstance(_build_chat_model(), CliChatModel)
            self.assertIsInstance(default_agent_llm(), OpenAICompatibleLLM)


if __name__ == "__main__":
    unittest.main()
