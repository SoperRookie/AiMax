"""A plain-text log of what the agent process did, kept in the workspace.

The agent talks to its front end in JSON lines on stdout, so nothing else may
be printed there, and the pipelines' own output is discarded while they run.
This writes the same story to ``.aimax/logs/aimax-<date>.log`` instead: each
tool call and its progress, every error, and what the code reports through
``logging``. Set ``AIMAX_LOG_LEVEL`` (default ``INFO``) to change the detail.

Several agent processes share a workspace and append to the same day's file;
every line carries the process id and the session the process is pinned to.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

_EVENTS = logging.getLogger("aimax.events")
_handler: logging.Handler | None = None

# Chatty at INFO without saying anything about the run.
_QUIET_LOGGERS = ("httpcore", "openai._base_client", "PIL", "asyncio", "urllib3")


def run_log_path(workspace_root: str | Path = ".") -> Path:
    return Path(workspace_root) / ".aimax" / "logs" / f"aimax-{datetime.now():%Y%m%d}.log"


def run_log_active() -> bool:
    return _handler is not None


def setup_run_log(workspace_root: str | Path = ".") -> Path | None:
    """Start writing the run log. Returns its path, or None when it cannot be written."""
    global _handler
    if _handler is not None:
        return Path(_handler.baseFilename)  # type: ignore[attr-defined]
    path = run_log_path(workspace_root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
    except OSError:
        return None
    level = getattr(logging, os.environ.get("AIMAX_LOG_LEVEL", "INFO").strip().upper(), logging.INFO)
    handler.addFilter(_tag_session)
    handler.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)-7s [{os.getpid()} %(session)s] %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(level if isinstance(level, int) else logging.INFO)
    for name in _QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    _handler = handler
    return path


def _tag_session(record: logging.LogRecord) -> bool:
    # Read at each line: the process is pinned after the log starts, and moves on
    # to a new session when the user starts a new idea in the same project.
    from . import session_index

    record.session = session_index._pinned_session_id or "-"
    return True


def close_run_log() -> None:
    global _handler
    if _handler is not None:
        logging.getLogger().removeHandler(_handler)
        _handler.close()
        _handler = None


def log_event(event: dict[str, Any]) -> None:
    """Write one agent event to the run log, if it says something about the run."""
    if _handler is None:
        return
    kind = event.get("type")
    if kind == "tool_start":
        tool = event.get("tool") or {}
        _EVENTS.info("tool %s started: %s", tool.get("name"), _short(tool.get("arguments")))
    elif kind == "tool_progress":
        progress = event.get("progress") or {}
        _EVENTS.info("%s [%s] %s", (event.get("tool") or {}).get("name"), progress.get("stage"), progress.get("message"))
    elif kind == "tool_result":
        result = event.get("tool_result") or {}
        if result.get("ok"):
            _EVENTS.info("tool %s done", result.get("name"))
        else:
            _EVENTS.error("tool %s failed: %s", result.get("name"), _short(result.get("content"), 4000))
    elif kind == "error":
        _EVENTS.error("%s", event.get("message"))
    elif kind == "terminal":
        _EVENTS.info("%s: %s", event.get("stream", "stdout"), event.get("line"))
    elif kind == "status":
        _EVENTS.info("%s: %s", event.get("phase"), event.get("message"))
    elif kind == "done":
        _EVENTS.info("turn done: %s", _short(event.get("assistant")))


def _short(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else f"{text[:limit]}…"
