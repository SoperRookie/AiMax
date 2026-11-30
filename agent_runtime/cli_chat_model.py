"""Use a locally installed agent CLI (Claude Code, Codex, ...) as the text model.

Each call runs the CLI once in its non-interactive mode: the conversation is
flattened into one prompt, and whatever the CLI prints is the reply. The CLI
uses its own login and model, so no API key is configured here.

A command is a list of arguments. The prompt reaches it in one of three ways:
    - an argument containing ``{prompt_file}``: the prompt is written to a
      temporary file and the placeholder becomes its path;
    - an argument containing ``{prompt}``: the prompt is passed inline;
    - neither: the prompt is written to the command's stdin.

Images in the conversation are saved as files in the directory the CLI runs
in and named in the prompt, for the CLI to open with its own file tools. A
preset may switch to different arguments for such calls (Claude Code needs its
Read tool enabled) or pass each file with a flag (Codex has ``--image``).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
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

SYSTEM_PROMPT = (
    "You are the text-generation backend of a video production pipeline. "
    "Reply with exactly the content the request asks for, in the format it asks for. "
    "Do not ask questions and do not add commentary. Use tools only to open image files you are told about."
)

_CLAUDE = ("-p", "--output-format", "text", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--system-prompt", SYSTEM_PROMPT)

Image = tuple[bytes, str]  # (content, file extension)


@dataclass(frozen=True)
class CliPreset:
    label: str
    executables: tuple[str, ...]
    arguments: tuple[str, ...]
    model_flag: str = ""
    # Used instead of ``arguments`` when the call carries images.
    image_arguments: tuple[str, ...] | None = None
    # Passed once per image, before the last argument, as ``<flag> <file>``.
    image_flag: str = ""


# Only the Claude Code entry has been run against a real install. The others follow
# each tool's published non-interactive mode; override with `llm.command` if a
# version differs.
PRESETS: dict[str, CliPreset] = {
    "claude": CliPreset("Claude Code", ("claude",), (*_CLAUDE, "--tools", ""), "--model", image_arguments=(*_CLAUDE, "--tools", "Read", "--allowedTools", "Read")),
    "codex": CliPreset("Codex", ("codex",), ("exec", "--skip-git-repo-check", "--sandbox", "read-only", "-"), "--model", image_flag="--image"),
    "cursor": CliPreset("Cursor", ("agent", "cursor-agent"), ("-p", "--output-format", "text", "{prompt}"), "--model"),
    "hermes": CliPreset("Hermes", ("hermes",), ("chat", "-Q", "--query-file", "-"), "--model"),
    "openclaw": CliPreset("OpenClaw", ("openclaw",), ("agent", "exec", "--message-file", "{prompt_file}")),
}


class CliChatModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class CliCommand:
    """How to run one CLI: its arguments for text calls and how it takes images."""

    arguments: tuple[str, ...]
    image_arguments: tuple[str, ...] | None = None
    image_flag: str = ""

    def __iter__(self):
        return iter(self.arguments)

    def __len__(self) -> int:
        return len(self.arguments)

    def __getitem__(self, index):
        return self.arguments[index]


def preset_command(name: str, model: str = "") -> CliCommand:
    preset = PRESETS.get(name.strip().lower())
    if preset is None:
        raise CliChatModelError(f"Unknown llm.cli '{name}'. Choose one of: {', '.join(PRESETS)}.")
    executable = next((found for candidate in preset.executables if (found := shutil.which(candidate))), None)
    if executable is None:
        raise CliChatModelError(f"{preset.label} is not installed: '{preset.executables[0]}' was not found on PATH.")
    head = (executable, preset.model_flag, model) if model and preset.model_flag else (executable,)
    return CliCommand(
        arguments=(*head, *preset.arguments),
        image_arguments=(*head, *preset.image_arguments) if preset.image_arguments is not None else None,
        image_flag=preset.image_flag,
    )


def as_command(command: Any) -> CliCommand:
    return command if isinstance(command, CliCommand) else CliCommand(arguments=tuple(command))


def decode_image(url: str) -> Image | None:
    """The bytes behind an ``image_url`` value: a data URL or bare base64. Remote URLs are not fetched."""
    extension = "png"
    payload = url.strip()
    if payload.startswith("data:"):
        header, _, payload = payload.partition(",")
        subtype = header[5:].split(";")[0].split("/")[-1].lower()
        extension = {"jpeg": "jpg"}.get(subtype, subtype) or "png"
    elif payload.startswith(("http://", "https://")):
        return None
    try:
        return base64.b64decode(payload, validate=True), extension
    except (binascii.Error, ValueError):
        return None


def content_text(content: Any, images: list[Image]) -> str:
    """Flatten one message's content; images are appended to *images* and named in the text."""
    if isinstance(content, str):
        return content
    parts = []
    for part in content or []:
        if isinstance(part, str):
            parts.append(part)
            continue
        kind = part.get("type")
        if kind == "text":
            parts.append(str(part.get("text", "")))
            continue
        source = part.get("image_url") if kind == "image_url" else None
        url = source.get("url") if isinstance(source, dict) else source
        image = decode_image(url) if isinstance(url, str) else None
        if image is None:
            parts.append("[an image was attached here; it cannot be shown to you]")
        else:
            images.append(image)
            parts.append(f"[image file: image_{len(images)}.{image[1]}]")
    return "\n".join(parts)


def render_prompt(messages: list[BaseMessage]) -> tuple[str, list[Image]]:
    """Flatten *messages* into one prompt, and collect the images it refers to."""
    sections: list[str] = []
    images: list[Image] = []
    for message in messages:
        heading = {"system": "Instructions", "human": "Request", "ai": "Your earlier reply"}.get(message.type, message.type)
        sections.append(f"## {heading}\n\n{content_text(message.content, images).strip()}")
    return "\n\n".join(sections), images


def _with_image_note(prompt: str, names: list[str]) -> str:
    if not names:
        return prompt
    return (
        f"{prompt}\n\n## Attached images\n\n"
        f"The images referred to above are files in the current directory: {', '.join(names)}. "
        "Open and look at every one of them before you answer."
    )


def _prepare(command: CliCommand, prompt: str, images: list[Image], directory: str) -> tuple[list[str], bytes | None]:
    """Write the call's files into *directory* and build its argument list; returns (argv, stdin bytes)."""
    names = []
    for index, (data, extension) in enumerate(images, start=1):
        names.append(f"image_{index}.{extension}")
        (Path(directory) / names[-1]).write_bytes(data)
    prompt = _with_image_note(prompt, names)

    arguments = list(command.image_arguments if images and command.image_arguments is not None else command.arguments)
    executable = shutil.which(arguments[0]) or arguments[0]
    arguments = arguments[1:]
    if images and command.image_flag:
        flags = [item for name in names for item in (command.image_flag, name)]
        arguments = [*arguments[:-1], *flags, *arguments[-1:]]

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


def _reply(argv: list[str], code: int | None, stdout: bytes, stderr: bytes) -> str:
    text = stdout.decode("utf-8", errors="replace").replace("\r\n", "\n").strip()
    if code != 0 or not text:
        detail = stderr.decode("utf-8", errors="replace").strip()[-800:] or text[-800:] or "no output"
        raise CliChatModelError(f"{Path(argv[0]).name} exited with code {code}: {detail}")
    return text


def run_cli_sync(command: Any, prompt: str, images: list[Image] | None = None, timeout_seconds: float = 900.0) -> str:
    # An empty working directory keeps the CLI from picking up this project's own agent instructions.
    with tempfile.TemporaryDirectory(prefix="aimax-cli-", ignore_cleanup_errors=True) as directory:
        argv, stdin = _prepare(as_command(command), prompt, images or [], directory)
        try:
            done = subprocess.run(argv, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL, capture_output=True, cwd=directory, timeout=timeout_seconds)
        except subprocess.TimeoutExpired as exc:
            raise CliChatModelError(f"{Path(argv[0]).name} did not answer within {timeout_seconds:g}s") from exc
        return _reply(argv, done.returncode, done.stdout, done.stderr)


async def run_cli(command: Any, prompt: str, images: list[Image] | None = None, timeout_seconds: float = 900.0) -> str:
    with tempfile.TemporaryDirectory(prefix="aimax-cli-", ignore_cleanup_errors=True) as directory:
        argv, stdin = _prepare(as_command(command), prompt, images or [], directory)
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=directory,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(stdin), timeout=timeout_seconds)
        except asyncio.TimeoutError as exc:
            raise CliChatModelError(f"{Path(argv[0]).name} did not answer within {timeout_seconds:g}s") from exc
        finally:
            # Also reached when the caller's own timeout cancels this call.
            if process.returncode is None:
                process.kill()
                await process.wait()
        return _reply(argv, process.returncode, stdout, stderr)


class CliChatModel(BaseChatModel):
    command: Any
    timeout_seconds: float = 900.0

    @property
    def _llm_type(self) -> str:
        return "aimax-cli"

    def _generate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        prompt, images = render_prompt(messages)
        text = run_cli_sync(self.command, prompt, images, self.timeout_seconds)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    async def _agenerate(self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        prompt, images = render_prompt(messages)
        text = await run_cli(self.command, prompt, images, self.timeout_seconds)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])
