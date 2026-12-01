"""The shot list: a storyboard laid out the way a director reads it.

One table per scene, one row per shot::

    场景一：现代街头（白天，写实暖色）
    | # | 景别/运镜 | 画面 | 台词/音效 |
    | 5 | 远景，跟拍 | 少年甩着名牌包走在街上 | 哼小调 |

The storyboard keeps a long ``visual_desc`` per shot for the image and video
models; the three columns here are the short form people review.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from utils.dialogue import parse_dialogue

_CJK = re.compile(r"[぀-ヿ一-鿿]")
_TAG = re.compile(r"\[[^\]]+\]\s*")
_CLAUSE_END = re.compile(r"[。.!！?？;；\n]")
_NUMERALS = "零一二三四五六七八九十"


def _get(item: Any, key: str) -> str:
    value = item.get(key) if isinstance(item, dict) else getattr(item, key, "")
    return " ".join(str(value or "").split())


def _shorten(text: str, limit: int) -> str:
    """The first sentence, cut to *limit* characters."""
    end = _CLAUSE_END.search(text)
    if end and end.start() > 0:
        text = text[: end.start()]
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def shot_rows(storyboard: Iterable[Any], first_number: int = 1) -> list[dict[str, Any]]:
    """Rows of the shot list. Storyboards written before the columns existed are summarised from their long descriptions."""
    rows = []
    for offset, shot in enumerate(storyboard):
        audio = _get(shot, "audio_desc")
        sound = _get(shot, "sound")
        if not sound:
            spoken = parse_dialogue(audio)
            sound = " / ".join(f"{line['speaker']}：“{line['line']}”" for line in spoken) if spoken else _shorten(_TAG.sub("", audio), 60)
        rows.append({
            "number": first_number + offset,
            "shot_type": _get(shot, "shot_type"),
            "summary": _get(shot, "summary") or _shorten(_get(shot, "visual_desc").replace("<", "").replace(">", ""), 80),
            "sound": sound,
        })
    return rows


def _ordinal(number: int) -> str:
    if number <= 10:
        return _NUMERALS[number]
    if number < 20:
        return "十" + _NUMERALS[number - 10]
    return str(number)


def scene_heading(scene_number: int | None, environment: Any = None, chinese: bool = True) -> str:
    """"场景一：现代街头（白天，写实暖色）", from the environment design's short title."""
    title = _get(environment, "title") if environment is not None else ""
    if not title and environment is not None:
        title = _shorten(_get(environment, "location"), 40)
    if scene_number is None:
        label = "场景" if chinese else "Scene"
    else:
        label = f"场景{_ordinal(scene_number)}" if chinese else f"Scene {scene_number}"
    if not title:
        return label
    return f"{label}：{title}" if chinese else f"{label}: {title}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|") or "—"


def render_shot_list(storyboard: Iterable[Any], environment: Any = None, scene_number: int | None = None, first_number: int = 1) -> str:
    """The scene's shot list as Markdown, with headings in Chinese when the content is."""
    rows = shot_rows(storyboard, first_number)
    sample = " ".join(row["summary"] + row["sound"] for row in rows) + (_get(environment, "location") if environment is not None else "")
    chinese = bool(_CJK.search(sample))
    columns = ("#", "景别/运镜", "画面", "台词/音效") if chinese else ("#", "Shot / camera", "Picture", "Dialogue / sound")
    lines = [
        f"## {scene_heading(scene_number, environment, chinese)}",
        "",
        "| " + " | ".join(columns) + " |",
        "| --- | --- | --- | --- |",
    ]
    lines += [f"| {row['number']} | {_cell(row['shot_type'])} | {_cell(row['summary'])} | {_cell(row['sound'])} |" for row in rows]
    return "\n".join(lines) + "\n"
