# AiMax with Codex and Claude Code

Connect AiMax to Codex or Claude Code on Linux, macOS or Windows with Python 3.12 or newer.

## Install

From the AiMax checkout:

```bash
uv tool install ".[mcp]"
```

Run `aimax init` in your workspace and configure your model providers in `configs/agent.local.yaml`.

## Connect with MCP

Replace `/path/to/workspace` with the workspace you initialized:

```bash
codex mcp add aimax -- aimax mcp --workspace /path/to/workspace
claude mcp add --transport stdio aimax -- aimax mcp --workspace /path/to/workspace
```

If the client cannot find `aimax`, use the absolute path returned by `command -v aimax`.

To run straight from a source checkout instead (after `uv sync --extra mcp`), point the client at the checkout's interpreter and start it from the workspace:

```bash
claude mcp add --transport stdio aimax -- /path/to/AiMax/.venv/bin/python /path/to/AiMax/main_mcp.py
```

On Windows the interpreter is `.venv\Scripts\python.exe`; add `--env PYTHONUTF8=1`.

## Or load the plugin

- **Codex:** install AiMax from the repository marketplace in the Plugins directory. From the repository root, the CLI equivalent is `codex plugin marketplace add "$PWD"`, then `codex plugin add aimax@aimax-local`. Start a new session after installing.
- **Claude Code:** run `claude --plugin-dir /path/to/AiMax/integrations/aimax` from your AiMax workspace.

The plugin uses the current directory by default. Set `AIMAX_WORKSPACE_ROOT` before launching the client to use another workspace.

## Use the tools

- `aimax_plan` generates storyboards in a new project from a confirmed idea, script, or novel excerpt.
- `aimax_render` renders an existing AiMax session. Confirm rendering separately, even if planning was already approved.
- `aimax_status` returns a job's progress, session ID, result, and available artifact paths. You can also look up artifacts directly by session ID.
- `aimax_agent` delegates one turn to AiMax to discuss ideas, draft a script, or review project documents. Pass the session ID to use an existing project and include any context needed for that turn.

Jobs run in the background and continue if the client disconnects. On Windows a client that runs the server inside a kill-on-close job object without breakaway rights (the Python MCP SDK's stdio client does) takes the job down with it; Claude Code does not. Use the returned job ID to check the result. Each workspace runs one MCP job at a time.
