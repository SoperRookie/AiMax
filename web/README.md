# AiMax Web

The Web workspace uses the existing AiMax agent loop and JSONL event stream. It does not implement workflow decisions in the browser.

From the `AiMax` repository root, create the private local agent configuration once:

```bash
cp configs/agent.example.yaml configs/agent.local.yaml
```

```bash
cd web
npm install
npm run dev
```

Or from the repository root:

```bash
./aimax web
```

The default address is `http://127.0.0.1:4173`. Override it with `AIMAX_WEB_HOST` and `AIMAX_WEB_PORT`.

Production mode:

```bash
cd web
npm run build
cd ..
./aimax web start
```

Agent credentials continue to come from AiMax environment variables or `configs/agent.local.yaml`.

## Project flow

A step bar above the conversation shows where a project stands: create project, choose mode, create with the agent, character design, storyboard planning, video generation. Step status is derived from the artifacts on disk (`src/flow.ts`). The button at its end only places a suggested message in the composer; the agent still does the work.

Creating a project asks for a name and one of the three modes, and offers the generation settings: target video length (a seconds slider with 1, 3, 5, 8 and 10 minute shortcuts; 10 minutes is the maximum), image enhancement and voice synthesis. They are stored per project in `.working_dir/<session_id>/.generation_settings.json` through `/api/generation-settings` and applied by the Python adapters when the agent plans or renders.

## Stage details

Each step of the bar opens a panel listing what the step consists of and how far each part has got (for example keyframes 3 / 12), plus the running record of the current task for that step. The design step covers characters, the environment design and the dialogue plan. The storyboard step shows the shot list: one table per scene with each shot's size and camera move, what is on screen, and its dialogue or sound. Left alone, the panel follows whichever step is running.

## Artifacts, preview and export

The artifacts page sorts a project's images and videos into the final video, characters, and each scene's shots (keyframes and clip). Working files the pipeline leaves behind, such as candidate frames and transition clips, are hidden until asked for. Once a project has a final video, the flow bar offers to play it, the video step shows it in place, and every file has a download link. **Export** downloads the project as a ZIP archive: everything, only the visuals, or only the documents.

## Background work and the task list

Each project gets its own agent process (`agents.mjs`), pinned to its session with `AIMAX_PIN_SESSION`, so switching projects leaves the previous one working. A message sent to a project is a task: up to `AIMAX_WEB_MAX_RUNNING` (default 2) run at once and the rest queue, oldest first. The Tasks view lists what is running and what is waiting, with the current tool and progress, and can open, stop or cancel each one.

Reloading the page does not disturb running work: the server keeps the events of every task in flight (`GET /api/agent/turn?session=`) and the page rebuilds the conversation from them. A task that is stopped partway is noted in `.aimax/logs/interrupted_turns.jsonl` and shown in the project's history, with a button to continue.
