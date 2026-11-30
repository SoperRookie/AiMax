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
