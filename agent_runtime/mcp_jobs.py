from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryFile
from threading import Thread
from typing import Any
from uuid import uuid4

from . import file_lock
from .session_index import SessionIndex

JOB_ID = re.compile(r"[a-f0-9]{32}")
SESSION_ID = re.compile(r"[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*")
IN_PROGRESS = {"queued", "running"}
ARTIFACT_LIMIT = 100
PIPELINES = ("idea2video", "script2video", "novel2video")
ARTIFACT_SUFFIXES = {".json", ".txt", ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm"}
WORKER_CLAIM_TIMEOUT_SECONDS = 30.0


class MCPJobs:
    def __init__(self, workspace: Path, *, worker_entry: Path) -> None:
        self.workspace = workspace.resolve()
        self.worker_entry = worker_entry
        self.directory = self.workspace / ".aimax" / "mcp-jobs"
        if not self.directory.resolve().is_relative_to(self.workspace):
            raise RuntimeError("the MCP job directory must stay inside the workspace.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock_path = self.directory / "worker.lock"
        self.start_lock_path = self.directory / "start.lock"
        self._held_lock: Any = None
        self.sessions = SessionIndex(self.workspace)

    def _state_path(self, job_id: str) -> Path:
        if not JOB_ID.fullmatch(job_id):
            raise ValueError("Invalid job ID.")
        return self.directory / f"{job_id}.json"

    def write(self, state: dict[str, Any]) -> None:
        path = self._state_path(state["job_id"])
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)

    def start(self, operation: str, request: dict[str, Any]) -> dict[str, Any]:
        # start.lock serialises starters. It matters where the worker lock cannot be
        # inherited: there the workspace is briefly unlocked while the worker claims it.
        with self.start_lock_path.open("a+", encoding="utf-8") as start_lock, self.lock_path.open("a+", encoding="utf-8") as lock:
            file_lock.lock(start_lock)
            if not file_lock.try_lock(lock):
                lock.seek(0)
                return {"status": "busy", "job_id": lock.read().strip(), "message": "A AiMax MCP job is already running in this workspace."}
            job_id = uuid4().hex
            lock.seek(0)
            lock.truncate()
            lock.write(job_id)
            lock.flush()
            state = {"job_id": job_id, "operation": operation, "status": "queued", "session_id": request.get("session_id", "")}
            self.write(state)
            try:
                with TemporaryFile() as input_file:
                    input_file.write(json.dumps(request).encode("utf-8"))
                    input_file.seek(0)
                    child = self._spawn_worker(job_id, input_file, lock)
                Thread(target=child.wait, daemon=True).start()
            except OSError:
                state.update(status="failed", error="worker_unavailable")
                self.write(state)
            return state

    def _spawn_worker(self, job_id: str, input_file: Any, lock: Any) -> subprocess.Popen:
        command = [sys.executable, str(self.worker_entry), "--worker", job_id]
        options: dict[str, Any] = {"cwd": self.workspace, "stdin": input_file, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if file_lock.INHERITED_BY_CHILDREN:
            # The child inherits the held lock and keeps it after the MCP client exits.
            return subprocess.Popen(command, start_new_session=True, pass_fds=(lock.fileno(),), **options)

        # The lock cannot be handed to the child, so release it and wait for the
        # worker to take it itself (see claim_worker_lock) before letting go of start.lock.
        file_lock.unlock(lock)
        detached = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            # Survive a client that kills its process tree through a job object.
            child = subprocess.Popen(command, creationflags=detached | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except OSError:
            child = subprocess.Popen(command, creationflags=detached, **options)
        deadline = time.monotonic() + WORKER_CLAIM_TIMEOUT_SECONDS
        while file_lock.try_lock(lock):
            file_lock.unlock(lock)
            if child.poll() is not None or time.monotonic() >= deadline:
                child.kill()
                raise OSError("the MCP worker did not take the workspace lock")
            time.sleep(0.05)
        return child

    def claim_worker_lock(self) -> bool:
        """Called by the worker process: make sure it holds the workspace lock until it exits."""
        if file_lock.INHERITED_BY_CHILDREN:
            return True
        handle = self.lock_path.open("a+", encoding="utf-8")
        if not file_lock.lock(handle, timeout_seconds=WORKER_CLAIM_TIMEOUT_SECONDS):
            handle.close()
            return False
        self._held_lock = handle
        return True

    def _worker_owns(self, job_id: str) -> bool:
        with self.lock_path.open("a+", encoding="utf-8") as lock:
            if file_lock.try_lock(lock):
                file_lock.unlock(lock)
                return False
            lock.seek(0)
            return lock.read().strip() == job_id

    def read(self, job_id: str) -> dict[str, Any]:
        path = self._state_path(job_id)
        state = json.loads(path.read_text(encoding="utf-8"))
        if self._worker_owns(job_id):
            # Do not report completion until the next job can take the workspace lock.
            if state["status"] not in IN_PROGRESS:
                state["status"] = "running"
        elif state["status"] in IN_PROGRESS:
            # The worker may have written its final state just before releasing the lock.
            state = json.loads(path.read_text(encoding="utf-8"))
            if state["status"] in IN_PROGRESS:
                state.update(status="interrupted", error="worker_stopped")
        return state

    def project(self, session_id: str) -> dict[str, Any]:
        if len(session_id) > 96 or not SESSION_ID.fullmatch(session_id):
            raise ValueError("Invalid AiMax session ID.")
        session = self.sessions.get(session_id)
        if session is None:
            raise KeyError("Unknown AiMax session ID.")
        return session

    def project_root(self, session_id: str) -> Path:
        session = self.project(session_id)
        root = self.workspace / session["working_dir"]
        if root != self.workspace / ".working_dir" / session_id or root.resolve() != root:
            raise ValueError("Invalid AiMax project directory.")
        return root

    def artifacts(self, session_id: str) -> dict[str, Any]:
        root = self.project_root(session_id)
        artifacts: list[str] = []
        for pipeline in PIPELINES:
            folder = root / pipeline
            if not folder.is_dir() or folder.is_symlink():
                continue
            for current, dirs, files in os.walk(folder):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(current) / d).is_symlink())
                paths = (Path(current) / filename for filename in sorted(files) if not filename.startswith("."))
                for path in paths:
                    if path.suffix.lower() not in ARTIFACT_SUFFIXES or path.is_symlink() or not path.is_file():
                        continue
                    if len(artifacts) == ARTIFACT_LIMIT:
                        return {"artifacts": artifacts, "artifacts_truncated": True}
                    artifacts.append(path.relative_to(self.workspace).as_posix())
        return {"artifacts": artifacts, "artifacts_truncated": False}


def run_worker(jobs: MCPJobs, job_id: str, request: dict[str, Any]) -> int:
    if not jobs.claim_worker_lock():
        return 1
    state = jobs.read(job_id)
    if state["status"] != "queued" or not jobs._worker_owns(job_id):
        return 1
    state["status"] = "running"
    jobs.write(state)
    try:
        asyncio.run(_execute(jobs, state, request))
    except Exception:
        # Provider exceptions can include request headers, URLs or credentials.
        state.update(status="failed", error="worker_failed")
        jobs.write(state)
    return int(state["status"] != "succeeded")


async def _execute(jobs: MCPJobs, state: dict[str, Any], request: dict[str, Any]) -> None:
    if state["operation"] == "agent":
        from .mcp_agent import run_agent_turn

        await run_agent_turn(jobs, state, request)
        return

    from .tools import ToolRuntimeContext
    from .aimax_adapters import AiMaxAdapters, _ready_for_render

    adapter = AiMaxAdapters(jobs.workspace, jobs.sessions)
    if state["operation"] == "plan":
        session_id = jobs.sessions.create(project_name=request["project_name"])["session_id"]
        workflow = request["workflow"]
        if workflow == "novel2video":
            handler = adapter.aimax_novel_planning
            source_key = "novel_text"
        else:
            handler = adapter.aimax_narrative_planning
            source_key = "idea" if workflow == "idea2video" else "script"
        arguments = {
            "session_id": session_id,
            source_key: request["source"],
            "style": request["style"],
            "user_requirement": request["requirements"],
        }
    else:
        session_id = request["session_id"]
        handler = adapter.aimax_render_video
        arguments = {"session_id": session_id}
    state["session_id"] = session_id
    jobs.write(state)

    def progress(event: dict[str, Any]) -> None:
        if event["type"] == "tool_progress":
            state["stage"] = event["progress"]["stage"]
            jobs.write(state)

    tool = handler.__name__
    result = await handler(arguments, ToolRuntimeContext(tool, tool, progress_callback=progress))
    state["status"] = "succeeded" if result.ok else "failed"
    state["session_id"] = result.metadata.get("session_id") or session_id
    if state["operation"] == "plan":
        state["ready_for_render"] = _ready_for_render(jobs.sessions.artifact_checklist(state["session_id"]))
    if not result.ok:
        dependency_missing = result.metadata.get("error_type") == "dependency_missing"
        state["error"] = "dependency_missing" if dependency_missing else f'{state["operation"]}_failed'
        if dependency_missing:
            state["missing"] = result.metadata.get("missing", [])
    else:
        for output in ("final_video_path", "scene_videos_dir"):
            if value := result.metadata.get(output):
                path = (jobs.workspace / value).resolve()
                if path.is_relative_to(jobs.sessions.working_dir(state["session_id"])):
                    state[output] = path.relative_to(jobs.workspace).as_posix()
    jobs.write(state)
