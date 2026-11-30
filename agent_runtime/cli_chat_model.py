"""Use a locally installed agent CLI (Claude Code, Codex, ...) as the planning chat model.

Each call runs the CLI once in its non-interactive mode: the conversation is
flattened into one prompt, and whatever the CLI prints is the reply. The CLI
uses its own login and model, so no API key is configured here.

A command is a list of arguments. The prompt reaches it in one of three ways:
    - an argument containing ``{prompt_file}``: the prompt is written to a
      temporary file and the placeholder becomes its path;
    - an argument containing ``{prompt}``: the prompt is passed inline;
    - neither: the prompt is written to the command's stdin.

These CLIs cannot be handed images, so a call that carries any is passed to
``vision_fallback`` when one is set, and otherwise sent with the images
replaced by a note.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict

SYSTEM_PROMPT = (
    "You are the text-generation backend of a video production pipeline. "
    "Reply with exactly the content the request asks for, in the format it asks for. "
    "Do not use tools, do not ask questions, and do not add commentary."
)


@dataclass(frozen=True)
class CliPreset:
    label: str
    executables: tuple[str, ...]
    arguments: tuple[str, ...]
    model_flag: str = ""


# Only the Claude Code entry has been run against a real install. The others follow
# each tool's published non-interactive mode; override with `llm.command` if a
# version differs.
PRESETS: dict[str, CliPreset] = {
    "claude": CliPreset(
        "Claude Code",
        ("claude",),
        ("-p", "--output-format", "text", "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--system-prompt", SYSTEM_PROMPT),
        "--model",
    ),
    "codex": CliPreset("Codex", ("codex",), ("exec", "--skip-git-repo-check", "--sandbox", "read-only", "-"), "--model"),
    "cursor": CliPreset("Cursor", ("agent", "cursor-agent"), ("-p", "--output-format", "text", "{prompt}"), "--model"),
    "hermes": CliPreset("Hermes", ("hermes",), ("chat", "-Q", "--query-file", "-"), "--model"),
    "openclaw": CliPreset("OpenClaw", ("openclaw",), ("agent", "exec", "--message-file", "{prompt_file}")),
}


class CliChatModelError(RuntimeError):
    pass


def preset_command(name: str, model: str = "") -> list[str]:
    preset = PRESETS.get(name.strip().lower())
    if preset is None:
        raise CliChatModelError(f"Unknown llm.cli '{name}'. Choose one of: {', '.join(PRESETS)}.")
    executable = next((found for candidate in preset.executables if (found := shutil.which(candidate))), None)
    if executable is None:
        raise CliChatModelError(f"{preset.label} is not installed: '{preset.executables[0]}' was not found on PATH.")
    arguments = list(preset.arguments)
    if model and preset.model_flag:
        arguments = [preset.model_flag, model, *arguments]
    return [executable, *arguments]


def render_prompt(messages: list[BaseMessage]) -> tuple[str, bool]:
    """Flatten *messages* into one prompt; also report whether any carried an image."""
    sections: list[str] = []
    has_image = False
    for message in messages:
        if isinstance(message.content, str):
            text = message.content
        else:
            parts = []
            for part in message.content:
                if isinstance(part, str):
                    parts.append(part)
                elif part.get("type") == "text":
                    parts.append(str(part.get("text", "")))
                else:
                    has_image = True
                    parts.append("[an image was attached here; it cannot be shown to you]")
            text = "\n".join(parts)
        heading = {"system": "Instructions", "human": "Request", "ai": "Your earlier reply"}.get(message.type, message.type)
        sections.append(f"## {heading}\n\n{text.strip()}")
    return "\n\n".join(sections), has_image


class CliChatModel(BaseChatModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    command: list[str]
    timeout_seconds: float = 900.0
    vision_fallback: Any = None

    @property
    def _llm_type(self) -> str:
        return "aimax-cli"

    def _prepare(self, prompt: str, directory: str) -> tuple[list[str], bytes | None]:
        """Build the argument list for one call; returns (argv, stdin bytes)."""
        executable = shutil.which(self.command[0]) or self.command[0]
        arguments = self.command[1:]
        stdin: bytes | None = prompt.encode("utf-8")
        if any("{prompt_file}" in argument for argument in arguments):
            prompt_file = Path(directory) / "prompt.md"
            prompt_file.write_text(prompt, encoding="utf-8")
            arguments = [argument.replace("{prompt_file}", str(prompt_file)) for argument in arguments]
            stdin = None
        inline = any("{prompt}" in argument for argument in arguments)
        if inline:
            arguments = [argument.replace("{prompt}", prompt) for argument in arguments]
            stdin = None
        if os.name == "nt" and executable.lower().endswith((".cmd", ".bat")):
            if inline:
                # cmd.exe would reinterpret quotes, % and & inside the prompt.
                raise CliChatModelError(
                    f"{executable} is a batch script, so the prompt cannot be passed as an argument safely. "
                    "Set llm.command to a form that reads the prompt from stdin or from {prompt_file}."
                )
            return ["cmd", "/d", "/c", executable, *arguments], stdin
        return [executable, *arguments], stdin

    def _reply(self, argv: list[str], code: int | None, stdout: bytes, stderr: bytes) -> ChatResult:
        text = stdout.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
        if code != 0 or not text:
            detail = stderr.decode("utf-8", errors="replace").strip()[-800:] or text[-800:] or "no output"
            raise CliChatModelError(f"{Path(argv[0]).name} exited with code {code}: {detail}")
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        prompt, has_image = render_prompt(messages)
        if has_image and self.vision_fallback is not None:
            return ChatResult(generations=[ChatGeneration(message=self.vision_fallback.invoke(messages))])
        # An empty working directory keeps the CLI from picking up this project's own agent instructions.
        with tempfile.TemporaryDirectory(prefix="aimax-cli-") as directory:
            argv, stdin = self._prepare(prompt, directory)
            try:
                done = subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL, capture_output=True, cwd=directory, timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                raise CliChatModelError(f"{Path(argv[0]).name} did not answer within {self.timeout_seconds:g}s") from exc
            return self._reply(argv, done.returncode, done.stdout, done.stderr)

    async def _agenerate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        prompt, has_image = render_prompt(messages)
        if has_image and self.vision_fallback is not None:
            return ChatResult(generations=[ChatGeneration(message=await self.vision_fallback.ainvoke(messages))])
        with tempfile.TemporaryDirectory(prefix="aimax-cli-", ignore_cleanup_errors=True) as directory:
            argv, stdin = self._prepare(prompt, directory)
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=directory,
            )
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(stdin), timeout=self.timeout_seconds)
            except asyncio.TimeoutError as exc:
                raise CliChatModelError(f"{Path(argv[0]).name} did not answer within {self.timeout_seconds:g}s") from exc
            finally:
                # Also reached when the caller's own timeout cancels this call.
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            return self._reply(argv, process.returncode, stdout, stderr)
