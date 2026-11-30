"""The agent's own model, served by a local agent CLI instead of a chat-completions API.

The agent loop speaks the OpenAI chat format: messages in, an assistant
message with optional tool calls out. A CLI only takes a prompt and prints
text, so the conversation and the tool list are written into the prompt and
the CLI is asked to answer either in plain text or with a JSON object naming
the tools to call.
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import uuid4

from .cli_chat_model import Image, content_text, run_cli
from .llm import AssistantMessage
from .models import ToolCall

REPLY_RULES = """## How to reply

Decide what the conversation needs next and reply in exactly one of two ways:

1. To call tools, reply with ONLY a JSON object and nothing else:
   {"tool_calls": [{"name": "<tool name>", "arguments": {<arguments>}}]}
   Use only the tools listed above and only the arguments their schemas define.
2. To answer the user, reply with your message as plain text. Do not wrap it in JSON.

Do not describe a tool call in prose instead of making it, and never invent a tool result."""

_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n(.*?)\n?```\s*$", re.DOTALL)


def render_conversation(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> tuple[str, list[Image]]:
    """Write an OpenAI-format conversation and tool list as one prompt."""
    images: list[Image] = []
    system = [content_text(message.get("content"), images) for message in messages if message.get("role") == "system"]
    sections = ["## Instructions\n\n" + "\n\n".join(part.strip() for part in system if part.strip())]
    if tools:
        listed = [
            {"name": tool["function"]["name"], "description": tool["function"].get("description", ""), "parameters": tool["function"].get("parameters", {})}
            for tool in tools
            if isinstance(tool.get("function"), dict)
        ]
        sections.append("## Tools you can call\n\n" + json.dumps(listed, ensure_ascii=False, indent=1))
    turns = []
    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        text = content_text(message.get("content"), images).strip()
        if role == "assistant":
            calls = [
                {"name": call.get("function", {}).get("name"), "arguments": _loads(call.get("function", {}).get("arguments"))}
                for call in message.get("tool_calls") or []
            ]
            if calls:
                text = f"{text}\n(called tools: {json.dumps(calls, ensure_ascii=False)})".strip()
            turns.append(f"[assistant]\n{text}")
        elif role == "tool":
            turns.append(f"[result of tool {message.get('name', '')}]\n{text}")
        else:
            turns.append(f"[user]\n{text}")
    sections.append("## Conversation so far\n\n" + "\n\n".join(turns))
    if tools:
        sections.append(REPLY_RULES)
    return "\n\n".join(sections), images


def _loads(value: Any) -> Any:
    if not isinstance(value, str):
        return value or {}
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {}


def parse_reply(text: str) -> AssistantMessage:
    """Read the CLI's reply as tool calls when it is the agreed JSON object, and as an answer otherwise."""
    stripped = text.strip()
    if fenced := _FENCE.match(stripped):
        stripped = fenced.group(1).strip()
    calls: list[ToolCall] = []
    if stripped.startswith("{"):
        try:
            payload, end = json.JSONDecoder().raw_decode(stripped)
        except json.JSONDecodeError:
            payload, end = None, 0
        requested = payload.get("tool_calls") if isinstance(payload, dict) else None
        if isinstance(requested, list) and not stripped[end:].strip():
            for item in requested:
                if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
                    arguments = item.get("arguments")
                    calls.append(ToolCall(id=f"tool-{uuid4().hex[:12]}", name=item["name"], arguments=arguments if isinstance(arguments, dict) else {}))
    if not calls:
        return AssistantMessage(text=text.strip(), raw_message={"role": "assistant", "content": text.strip()})
    raw_calls = [{"id": call.id, "type": "function", "function": {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)}} for call in calls]
    return AssistantMessage(text="", tool_calls=calls, raw_message={"role": "assistant", "content": "", "tool_calls": raw_calls})


class CliAgentLLM:
    """Drop-in for ``OpenAICompatibleLLM`` that runs an agent CLI for every completion."""

    def __init__(self, command: Any, timeout_seconds: float = 900.0) -> None:
        self.command = command
        self.timeout_seconds = timeout_seconds

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AssistantMessage:
        prompt, images = render_conversation(messages, tools)
        return parse_reply(await run_cli(self.command, prompt, images, self.timeout_seconds))
