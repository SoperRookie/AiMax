"""Dialogue as written into a shot's ``audio_desc``.

The storyboard writes sound as tagged segments, for example::

    [Sound Effect] Soft thump. [Speaker] Hǔgē (whispering): "The vines grow here." [Ambient Sound] Rustling.

This module pulls the spoken lines out of that text, for the dialogue plan
shown to the user and for voice synthesis.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

_SEGMENT = re.compile(r"\[(?P<tag>[^\]]+)\]\s*(?P<body>[^\[]*)")
# "<who>: <line>", with or without quotation marks around the line.
_SPOKEN = re.compile(r"^(?P<who>[^:：]*?)\s*[:：]\s*(?P<line>.+?)\s*$", re.DOTALL)
_QUOTES = {'"': '"', "“": "”", "‘": "’", "'": "'", "「": "」", "『": "』"}
_MANNER = re.compile(r"^(?P<name>.*?)\s*[（(](?P<manner>[^）)]*)[）)]\s*$")


def parse_dialogue(audio_desc: str) -> list[dict[str, str]]:
    """Spoken lines in order, each as ``{"speaker", "manner", "line"}``."""
    lines = []
    for segment in _SEGMENT.finditer(audio_desc or ""):
        if segment.group("tag").strip().lower() != "speaker":
            continue
        spoken = _SPOKEN.match(segment.group("body").strip())
        if not spoken:
            continue
        who = spoken.group("who").strip()
        manner = ""
        if with_manner := _MANNER.match(who):
            who, manner = with_manner.group("name").strip(), with_manner.group("manner").strip()
        line = " ".join(spoken.group("line").split())
        if len(line) >= 2 and _QUOTES.get(line[0]) == line[-1]:
            line = line[1:-1].strip()
        elif len(line) >= 3 and line[-1] in ".。" and _QUOTES.get(line[0]) == line[-2]:
            line = line[1:-2].strip()
        if line:
            lines.append({"speaker": who, "manner": manner, "line": line})
    return lines


def dialogue_plan(shots: Iterable[Any]) -> list[dict[str, Any]]:
    """Every spoken line of a scene, in shot order, for review before rendering.

    *shots* are shot descriptions (objects or dicts) with ``idx`` and ``audio_desc``.
    """
    plan = []
    for shot in shots:
        get = shot.get if isinstance(shot, dict) else lambda key, default=None: getattr(shot, key, default)
        for entry in parse_dialogue(str(get("audio_desc", "") or "")):
            plan.append({"shot_idx": get("idx"), **entry})
    return plan
