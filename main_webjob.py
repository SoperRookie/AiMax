"""Run one idea-to-video job for the Web UI: plan the storyboard, then render it.

The request is a JSON object on stdin:
    {"idea": str, "user_requirement": str, "style": str, "session_id": str, "project_name": str,
     "duration_seconds": number, "enhance_images": bool, "voice": bool}
An existing ``session_id`` resumes that project; otherwise a new one is created.
The last three are optional: a target length for the whole video, a second
pass that sharpens every image, and a spoken voice track for the dialogue.

Progress goes to stdout as JSON lines, one event per line:
    {"type": "session", "session_id": ...}
    {"type": "progress", "phase": 0-3, "stage": ..., "message": ...}
    {"type": "done", "ok": bool, "session_id": ..., "error": ..., "final_video": ...}
Phases are 0 story, 1 characters, 2 storyboard, 3 video, 4 voice.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

PHASE_STORY, PHASE_CHARACTERS, PHASE_STORYBOARD, PHASE_VIDEO, PHASE_VOICE = range(5)
SECONDS_PER_SHOT = 5.0
SHOTS_PER_SCENE = 8
MAX_DURATION_SECONDS = 600.0


def planning_phase(stage: str, current: int) -> int:
    """Map a planning stage name onto the page's timeline; never moves backwards."""
    if any(word in stage for word in ("storyboard", "shot", "camera")):
        phase = PHASE_STORYBOARD
    elif "character" in stage:
        phase = PHASE_CHARACTERS
    else:
        phase = PHASE_STORY
    return max(current, phase)


def plan_duration(seconds: float, fps: float) -> tuple[int, int]:
    """Split a target length into (shot count, frames per shot).

    Shots stay at or under SECONDS_PER_SHOT, which is what the local video
    model handles well; frame counts are of the form 4n+1, as it requires.
    """
    shots = max(1, math.ceil(seconds / SECONDS_PER_SHOT))
    frames = 4 * round(seconds / shots * fps / 4) + 1
    return shots, max(5, frames)


def apply_options(request: dict[str, Any]) -> str:
    """Turn the request's advanced settings into environment overrides; returns text to add to the requirements."""
    from agent_runtime.config import comfyui_options, video_provider

    if request.get("enhance_images"):
        os.environ["AIMAX_IMAGE_ENHANCE"] = "1"
    seconds = min(float(request.get("duration_seconds") or 0), MAX_DURATION_SECONDS)
    if seconds <= 0:
        return ""
    fps = 16.0
    if video_provider() == "comfyui":
        fps = float(comfyui_options("video").get("params", {}).get("fps", fps))
    shots, frames = plan_duration(seconds, fps)
    os.environ["AIMAX_VIDEO_PARAMS"] = json.dumps({"frames": frames})
    os.environ["AIMAX_OPENROUTER_VIDEO_DURATION"] = str(max(1, round(seconds / shots)))
    scenes = math.ceil(shots / SHOTS_PER_SCENE)
    return (
        f"The finished video must run about {seconds:g} seconds: exactly {shots} shot(s) in total, "
        f"each about {seconds / shots:.0f} seconds long, spread over {scenes} scene(s) of at most {SHOTS_PER_SCENE} shots."
    )


async def run(request: dict[str, Any], emit: Any) -> dict[str, Any]:
    from agent_runtime.aimax_adapters import AiMaxAdapters
    from agent_runtime.session_index import SessionIndex
    from agent_runtime.tools import ToolRuntimeContext

    workspace = Path.cwd()
    length_requirement = apply_options(request)
    sessions = SessionIndex(workspace)
    adapter = AiMaxAdapters(workspace, sessions)

    session_id = str(request.get("session_id") or "").strip()
    if not session_id or sessions.get(session_id) is None:
        session_id = sessions.create(project_name=str(request.get("project_name") or "").strip())["session_id"]
    emit({"type": "session", "session_id": session_id})

    phase = PHASE_STORY

    def progress_for(rendering: bool):
        def progress(event: dict[str, Any]) -> None:
            nonlocal phase
            if event.get("type") != "tool_progress":
                return
            detail = event["progress"]
            phase = PHASE_VIDEO if rendering else planning_phase(str(detail.get("stage", "")), phase)
            emit({"type": "progress", "phase": phase, "stage": detail.get("stage", ""), "message": detail.get("message", "")})

        return progress

    def context(name: str, rendering: bool) -> ToolRuntimeContext:
        return ToolRuntimeContext(name, name, progress_callback=progress_for(rendering))

    planned = await adapter.aimax_narrative_planning(
        {
            "session_id": session_id,
            "idea": str(request.get("idea") or ""),
            "user_requirement": " ".join(part for part in (str(request.get("user_requirement") or "").strip(), length_requirement) if part),
            "style": str(request.get("style") or ""),
        },
        context("aimax_narrative_planning", False),
    )
    session_id = planned.metadata.get("session_id") or session_id
    if not planned.ok:
        return {"ok": False, "session_id": session_id, "error": planned.content or "Planning failed."}

    rendered = await adapter.aimax_render_video({"session_id": session_id}, context("aimax_render_video", True))
    if not rendered.ok:
        return {"ok": False, "session_id": session_id, "error": rendered.content or "Rendering failed."}
    result = {"ok": True, "session_id": session_id, "final_video": rendered.metadata.get("final_video_path", "")}
    if request.get("voice") and result["final_video"]:
        from utils.voiceover import add_voiceover

        emit({"type": "progress", "phase": PHASE_VOICE, "stage": "voiceover", "message": "Synthesising dialogue"})
        try:
            voiced = await asyncio.to_thread(add_voiceover, (workspace / result["final_video"]).parent)
        except Exception as exc:  # the silent video is still a usable result
            emit({"type": "progress", "phase": PHASE_VOICE, "stage": "voiceover_failed", "message": f"Voice track skipped: {exc}"})
        else:
            message = f"Voice track added ({voiced['lines']} line(s))" if voiced["lines"] else "The script has no dialogue; no voice track added"
            emit({"type": "progress", "phase": PHASE_VOICE, "stage": "voiceover_done", "message": message})
    return result


def main() -> int:
    # Keep the event stream clean: anything else that prints goes to stderr.
    events = sys.stdout
    sys.stdout = sys.stderr

    def emit(event: dict[str, Any]) -> None:
        events.write(json.dumps(event, ensure_ascii=False) + "\n")
        events.flush()

    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        result = asyncio.run(run(request, emit))
    except Exception as exc:  # the page shows this message to the local user
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    emit({"type": "done", **result})
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
