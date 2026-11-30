import asyncio
import base64
import json
import unittest
from unittest.mock import patch

from agent_runtime import cli_agent_llm
from agent_runtime.cli_agent_llm import CliAgentLLM, parse_reply, render_conversation

TOOLS = [{"type": "function", "function": {"name": "plan", "description": "Plan the video.", "parameters": {"type": "object", "properties": {"idea": {"type": "string"}}}}}]
PNG = b"\x89PNG bytes"


class RenderConversationTests(unittest.TestCase):
    def test_conversation_tools_and_reply_rules_go_into_one_prompt(self):
        messages = [
            {"role": "system", "content": "You are AiMax."},
            {"role": "user", "content": "Make a fox film."},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "plan", "arguments": '{"idea": "fox"}'}}]},
            {"role": "tool", "tool_call_id": "t1", "name": "plan", "content": '{"ok": true}'},
            {"role": "user", "content": [{"type": "text", "text": "Look at this frame."}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG).decode()}}]},
        ]
        prompt, images = render_conversation(messages, TOOLS)
        self.assertEqual(images, [(PNG, "png")])
        self.assertTrue(prompt.startswith("## Instructions\n\nYou are AiMax.\n\n## Tools you can call\n\n"))
        self.assertIn('"name": "plan"', prompt)
        self.assertIn('[user]\nMake a fox film.\n\n[assistant]\n(called tools: [{"name": "plan", "arguments": {"idea": "fox"}}])\n\n[result of tool plan]\n{"ok": true}\n\n[user]\nLook at this frame.\n[image file: image_1.png]', prompt)
        self.assertTrue(prompt.endswith(cli_agent_llm.REPLY_RULES))

    def test_without_tools_the_model_is_not_told_about_tool_calls(self):
        prompt, _ = render_conversation([{"role": "system", "content": "Summarise."}, {"role": "user", "content": "Long text"}], [])
        self.assertNotIn("tool", prompt.lower())


class ParseReplyTests(unittest.TestCase):
    def test_json_object_becomes_tool_calls(self):
        for reply in ('{"tool_calls": [{"name": "plan", "arguments": {"idea": "狐狸"}}]}', '```json\n{"tool_calls": [{"name": "plan", "arguments": {"idea": "狐狸"}}]}\n```'):
            message = parse_reply(reply)
            self.assertEqual(message.text, "")
            self.assertEqual([(call.name, call.arguments) for call in message.tool_calls], [("plan", {"idea": "狐狸"})])
            raw = message.raw_message["tool_calls"][0]
            self.assertEqual((raw["id"], raw["type"], json.loads(raw["function"]["arguments"])), (message.tool_calls[0].id, "function", {"idea": "狐狸"}))

    def test_anything_else_is_the_answer(self):
        for reply in (
            "规划已完成，可以开始渲染。",
            '{"tool_calls": [{"name": "plan"}]} and then I will render.',  # prose after the JSON: not a clean tool call
            '{"note": "not a tool call"}',
            '{"tool_calls": [{"arguments": {}}]}',
            "{not json",
        ):
            message = parse_reply(reply)
            self.assertEqual((message.text, message.tool_calls), (reply, []), reply)
        self.assertEqual(parse_reply('{"tool_calls": [{"name": "plan", "arguments": "oops"}]}').tool_calls[0].arguments, {})

    def test_complete_runs_the_cli_with_the_rendered_prompt(self):
        seen = {}

        async def fake_run(command, prompt, images, timeout_seconds):
            seen.update(command=command, prompt=prompt, images=images, timeout=timeout_seconds)
            return '{"tool_calls": [{"name": "plan", "arguments": {"idea": "fox"}}]}'

        with patch.object(cli_agent_llm, "run_cli", fake_run):
            message = asyncio.run(CliAgentLLM(["my-cli"], timeout_seconds=7).complete([{"role": "user", "content": "go"}], TOOLS))
        self.assertEqual(message.tool_calls[0].name, "plan")
        self.assertEqual((seen["command"], seen["images"], seen["timeout"]), (["my-cli"], [], 7))
        self.assertIn("[user]\ngo", seen["prompt"])


if __name__ == "__main__":
    unittest.main()
