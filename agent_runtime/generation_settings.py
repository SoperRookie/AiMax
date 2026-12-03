"""Per-project generation settings chosen in the Web UI.

They live in ``.working_dir/<session_id>/.generation_settings.json`` so the
page can write them without touching the session index:

    {"mode": "idea2video", "duration_seconds": 60, "enhance_images": false, "voice": true}

``duration_seconds`` is a target for the whole video (0 = let the plan
decide); planning turns it into a shot count and rendering into a frame count.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

SETTINGS_FILE = ".generation_settings.json"
MODES = ("idea2video", "script2video", "novel2video")
SECONDS_PER_SHOT = 5.0
SHOTS_PER_SCENE = 8
MAX_DURATION_SECONDS = 600.0
DEFAULTS: dict[str, Any] = {"mode": "", "duration_seconds": 0.0, "enhance_images": False, "voice": False}


def load_generation_settings(working_dir: str | Path) -> dict[str, Any]:
    """Read a project's settings; anything missing or malformed falls back to the default."""
    settings = dict(DEFAULTS)
    try:
        payload = json.loads((Path(working_dir) / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return settings
    if not isinstance(payload, dict):
        return settings
    if payload.get("mode") in MODES:
        settings["mode"] = payload["mode"]
    duration = payload.get("duration_seconds")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        settings["duration_seconds"] = min(float(duration), MAX_DURATION_SECONDS)
    settings["enhance_images"] = payload.get("enhance_images") is True
    settings["voice"] = payload.get("voice") is True
    return settings


def plan_duration(seconds: float, fps: float) -> tuple[int, int]:
    """Split a target length into (shot count, frames per shot).

    Shots stay at or under SECONDS_PER_SHOT, which is what the local video
    model handles well; frame counts are of the form 4n+1, as it requires.
    """
    shots = max(1, math.ceil(seconds / SECONDS_PER_SHOT))
    frames = 4 * round(seconds / shots * fps / 4) + 1
    return shots, max(5, frames)


def length_requirement(seconds: float) -> str:
    """The sentence that tells the planner how many shots and scenes to write; empty when no length is set."""
    if seconds <= 0:
        return ""
    shots, _ = plan_duration(seconds, 16.0)
    scenes = math.ceil(shots / SHOTS_PER_SCENE)
    return (
        f"The finished video must run about {seconds:g} seconds: exactly {shots} shot(s) in total, "
        f"each about {seconds / shots:.0f} seconds long, spread over {scenes} scene(s) of at most {SHOTS_PER_SCENE} shots."
    )


def with_length_requirement(user_requirement: str, settings: dict[str, Any]) -> str:
    requirement = length_requirement(float(settings.get("duration_seconds") or 0))
    if not requirement or requirement in user_requirement:
        return user_requirement
    return f"{user_requirement.strip()} {requirement}".strip()


def target_shot_count(settings: dict[str, Any]) -> int:
    """The number of shots the whole video should have, or 0 when no length is set."""
    seconds = float(settings.get("duration_seconds") or 0)
    return plan_duration(seconds, 16.0)[0] if seconds > 0 else 0


def video_params(settings: dict[str, Any], fps: float) -> dict[str, Any]:
    """ComfyUI video params implied by the settings (the per-shot frame count), or {}."""
    seconds = float(settings.get("duration_seconds") or 0)
    if seconds <= 0:
        return {}
    return {"frames": plan_duration(seconds, fps)[1]}
