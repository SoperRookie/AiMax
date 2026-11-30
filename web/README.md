# AiMax Web

One page with four tabs: an idea-to-video form (idea, requirements, style, advanced settings), a chat with the AiMax agent, a library of everything the project has produced, and the generation log. Projects, their files and a video preview sit alongside.

Layout and feature set follow [ViMax_Webui](https://github.com/Shybert-AI/ViMax_Webui) (MIT). The page is plain HTML, CSS and JavaScript with no npm dependencies and no build step.

## Run

Create `configs/agent.local.yaml` from `configs/agent.example.yaml` first. Then, from the repository root:

```bash
node web/server.mjs      # or: ./aimax web, or .\start.ps1 on Windows
```

The default address is `http://127.0.0.1:4173`. Override it with `AIMAX_WEB_HOST` and `AIMAX_WEB_PORT`.

## How it works

- `server.mjs` serves `index.html` and `static/`, and runs one job at a time.
- A job is `main_webjob.py`: it plans the storyboard and then renders it through the same adapters the agent uses, so models come from `configs/agent.local.yaml` and `AIMAX_*` environment variables. It reports progress as JSON lines on stdout.
- The chat tab is `chat.mjs`: it runs `main_agent.py --jsonl --stdin-repl` for the selected project and relays its events. The agent needs a tool-calling model from `llm` in the config; a CLI brain only replaces the planning model.
- Advanced settings are applied by `main_webjob.py`: the target length (1, 3, 5, 8 or 10 minutes; 10 is the maximum) becomes a shot and scene count for the planner plus a frame count for the video backend (`AIMAX_VIDEO_PARAMS`), image enhancement wraps the image generator in a second pass (`tools/image_enhancer.py`), and voice synthesis speaks each shot's dialogue onto the final video (`utils/voiceover.py`, Windows SAPI voices only for now).
- Projects are AiMax sessions. Files live in `.working_dir/<session_id>/`; starting a job on an existing project resumes it, skipping artifacts that already exist.
- `AIMAX_PYTHON_CMD` selects the Python interpreter; without it the server looks for `.venv` next to `main_webjob.py`, then falls back to `uv run python`.

## API

| Route | Purpose |
|---|---|
| `POST /api/generate` | Start a job: `{idea, user_requirement, style, project, project_name, duration_seconds, enhance_images, voice}` |
| `POST /api/stop` | Stop the running job; finished artifacts are kept |
| `GET /api/task_status` | Job state, phase and elapsed time |
| `GET /api/logs` | Server-sent events with the job's log lines |
| `GET /api/projects` | Project list |
| `GET /api/files?project=` | Files and statistics of a project |
| `GET /api/text?project=&path=` | Contents of a text file |
| `GET /api/file?project=&path=` | A file's bytes (supports ranges; `download=1` to save) |
| `GET /api/system` | CPU, memory and disk usage, and which brain is in use |
| `POST /api/chat/start` | Start the agent on a project (`{project}`), or on a new one |
| `POST /api/chat/message` | Send `{text}` to the agent |
| `POST /api/chat/stop` | Stop the agent |
| `GET /api/chat/events` | Server-sent events with the agent's JSON-line events |
| `GET /api/chat/history?project=` | Earlier turns of a project |

## Test

```bash
npm --prefix web test
```
