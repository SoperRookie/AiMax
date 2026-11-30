---
name: create-video
description: Use AvMax to plan a storyboard, render a video, or inspect a AvMax project or job.
---

1. Confirm whether the user wants idea-to-video, script-to-video, or novel-to-video, and summarize the source and requirements. Draft any requested script in chat first. Ask for explicit approval of the workflow and source before calling `avmax_plan`.
2. After approval, call `avmax_plan` with the selected workflow and `confirmed: true`. It creates a new project and returns a job ID. Check progress using `avmax_status`. Share the storyboard paths and session ID when planning finishes.
3. Ask separately for permission to render, since rendering can use paid image and video providers. Only then call `avmax_render` for that session with `confirmed: true`. Planning approval is not rendering approval.
4. Check the render job with `avmax_status`. Report the video or scene directory when complete. Paths are relative to the AvMax workspace. A busy result means another job is running; do not resubmit to check status.

When the user asks for AvMax itself to draft a script, discuss ideas, or review its project, use `avmax_agent` with the current brief and project session ID, when available. Then retrieve the answer with `avmax_status`. This uses AvMax's configured text model but does not authorize either pipeline.
