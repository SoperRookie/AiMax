"""Speak each shot's dialogue and lay it over the finished video.

Dialogue comes from the ``[Speaker] Name (manner): "line"`` parts of a shot's
``audio_desc``. Speech is synthesised offline with the voices built into
Windows (SAPI); other platforms have no engine wired up yet.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from utils.dialogue import parse_dialogue

_CJK = re.compile(r"[㐀-鿿]")

_SAPI_SCRIPT = r"""
Add-Type -AssemblyName System.Speech
$items = Get-Content -Raw -Encoding UTF8 -LiteralPath $args[0] | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $synth.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo }
foreach ($item in $items) {
    $voice = $voices | Where-Object { $_.Culture.Name -like "$($item.language)*" } | Select-Object -First 1
    if ($voice) { $synth.SelectVoice($voice.Name) }
    $synth.SetOutputToWaveFile($item.path)
    $synth.Speak($item.text)
    $synth.SetOutputToNull()
}
$synth.Dispose()
"""


class VoiceoverError(RuntimeError):
    pass


def dialogue_lines(audio_desc: str) -> list[str]:
    """The spoken lines in a shot's audio description, in order."""
    return [entry["line"] for entry in parse_dialogue(audio_desc)]


def collect_shots(project_dir: Path) -> list[dict[str, Any]]:
    """Every rendered shot under *project_dir* in playback order, with its dialogue."""
    shots = []
    number = lambda path: int(path.name.split("_")[-1])
    # A novel project keeps its scenes under videos/event_N/scene_M; the others under scene_N, or have a single scene.
    scene_dirs = (
        sorted(project_dir.glob("videos/event_*/scene_*"), key=lambda path: (number(path.parent), number(path)))
        or sorted(project_dir.glob("scene_*"), key=number)
        or [project_dir]
    )
    for scene_dir in scene_dirs:
        shot_dirs = [path for path in (scene_dir / "shots").glob("*") if path.name.isdigit()]
        for shot_dir in sorted(shot_dirs, key=lambda path: int(path.name)):
            video = shot_dir / "video.mp4"
            description = shot_dir / "shot_description.json"
            if not video.is_file() or not description.is_file():
                continue
            audio_desc = json.loads(description.read_text(encoding="utf-8")).get("audio_desc", "")
            shots.append({"video": video, "lines": dialogue_lines(audio_desc), "dir": shot_dir})
    return shots


def synthesize(items: list[dict[str, str]]) -> None:
    """Write one WAV per item ({text, path}) with the Windows speech engine."""
    if os.name != "nt":
        raise VoiceoverError("Voice synthesis currently needs Windows (it uses the built-in SAPI voices).")
    payload = [{**item, "language": "zh" if _CJK.search(item["text"]) else "en"} for item in items]
    with tempfile.TemporaryDirectory(prefix="aimax-voice-") as directory:
        manifest = Path(directory) / "lines.json"
        script = Path(directory) / "speak.ps1"
        manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        script.write_text(_SAPI_SCRIPT, encoding="utf-8-sig")
        done = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(manifest)],
            capture_output=True,
            timeout=600,
        )
    missing = [item["path"] for item in items if not Path(item["path"]).is_file()]
    if done.returncode != 0 or missing:
        detail = done.stderr.decode("utf-8", errors="replace").strip()[-400:]
        raise VoiceoverError(f"Windows speech synthesis failed: {detail or 'no audio was written'}")


def add_voiceover(project_dir: str | Path) -> dict[str, Any]:
    """Voice the dialogue of *project_dir* onto its final video.

    The silent render is kept as ``final_video_silent.mp4``. Returns the
    number of lines spoken; zero means the script had no dialogue and the
    video was left untouched.
    """
    from moviepy import AudioFileClip, CompositeAudioClip, VideoFileClip

    project_dir = Path(project_dir)
    final_video = project_dir / "final_video.mp4"
    silent_video = project_dir / "final_video_silent.mp4"
    source = silent_video if silent_video.is_file() else final_video
    if not source.is_file():
        raise VoiceoverError("There is no final video to add a voice track to.")

    shots = collect_shots(project_dir)
    items = []
    for shot in shots:
        shot["audio"] = shot["dir"] / "voice.wav"
        if shot["lines"]:
            items.append({"text": " ".join(shot["lines"]), "path": str(shot["audio"])})
    if not items:
        return {"lines": 0}
    synthesize(items)

    clips = []
    video = VideoFileClip(str(source))
    try:
        offset = 0.0
        for shot in shots:
            with VideoFileClip(str(shot["video"])) as clip:
                duration = clip.duration
            if shot["lines"] and offset < video.duration:
                clips.append(AudioFileClip(str(shot["audio"])).with_start(offset))
            offset += duration
        track = CompositeAudioClip(clips).with_duration(video.duration)
        voiced = project_dir / "final_video_voiced.tmp.mp4"
        video.with_audio(track).write_videofile(str(voiced), codec="libx264", audio_codec="aac", logger=None)
    finally:
        video.close()
        for clip in clips:
            clip.close()
    if not silent_video.is_file():
        final_video.replace(silent_video)
    voiced.replace(final_video)
    return {"lines": sum(len(shot["lines"]) for shot in shots)}
