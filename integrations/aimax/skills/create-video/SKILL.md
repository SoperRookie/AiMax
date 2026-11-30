---
name: create-video
description: Use AiMax to plan a storyboard, render a video, or inspect a AiMax project or job.
---

1. Confirm whether the user wants idea-to-video, script-to-video, or novel-to-video, and summarize the source and requirements. Draft any requested script in chat first. Ask for explicit approval of the workflow and source before calling `aimax_plan`.
2. After approval, call `aimax_plan` with the selected workflow and `confirmed: true`. It creates a new project and returns a job ID. Check progress using `aimax_status`. Share the storyboard paths and session ID when planning finishes.
3. Ask separately for permission to render, since rendering can use paid image and video providers. Only then call `aimax_render` for that session with `confirmed: true`. Planning approval is not rendering approval.
4. Check the render job with `aimax_status`. Report the video or scene directory when complete. Paths are relative to the AiMax workspace. A busy result means another job is running; do not resubmit to check status.

When the user asks for AiMax itself to draft a script, discuss ideas, or review its project, use `aimax_agent` with the current brief and project session ID, when available. Then retrieve the answer with `aimax_status`. This uses AiMax's configured text model but does not authorize either pipeline.
