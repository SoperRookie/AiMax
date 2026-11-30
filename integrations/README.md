# AvMax with Codex and Claude Code

Connect AvMax to Codex or Claude Code on Linux or macOS with Python 3.12 or newer.

## Install

From the AvMax checkout:

```bash
uv tool install ".[mcp]"
```

Run `avmax init` in your workspace and configure your model providers in `configs/agent.local.yaml`.

## Connect with MCP

Replace `/path/to/workspace` with the workspace you initialized:

```bash
codex mcp add avmax -- avmax mcp --workspace /path/to/workspace
claude mcp add --transport stdio avmax -- avmax mcp --workspace /path/to/workspace
```

If the client cannot find `avmax`, use the absolute path returned by `command -v avmax`.

## Or load the plugin

- **Codex:** install AvMax from the repository marketplace in the Plugins directory. From the repository root, the CLI equivalent is `codex plugin marketplace add "$PWD"`, then `codex plugin add avmax@avmax-local`. Start a new session after installing.
- **Claude Code:** run `claude --plugin-dir /path/to/AvMax/integrations/avmax` from your AvMax workspace.

The plugin uses the current directory by default. Set `AVMAX_WORKSPACE_ROOT` before launching the client to use another workspace.

## Use the tools

- `avmax_plan` generates storyboards in a new project from a confirmed idea, script, or novel excerpt.
- `avmax_render` renders an existing AvMax session. Confirm rendering separately, even if planning was already approved.
- `avmax_status` returns a job's progress, session ID, result, and available artifact paths. You can also look up artifacts directly by session ID.
- `avmax_agent` delegates one turn to AvMax to discuss ideas, draft a script, or review project documents. Pass the session ID to use an existing project and include any context needed for that turn.

Jobs run in the background and continue if the client disconnects. Use the returned job ID to check the result. Each workspace runs one MCP job at a time.
