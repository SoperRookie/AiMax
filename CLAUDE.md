# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目简介

AiMax（PyPI 包名 `aimax`，v1.2.0）：一个智能体式视频生成框架。它把一个创意、一份剧本或一段小说文本，通过串联 LLM 规划智能体、图像生成（关键帧/角色肖像）、视频生成（逐镜头片段）和最终合成，变成成片。Python 3.12+，用 `uv` 管理；另有两个 Node.js 前端（终端界面和 Web 界面）驱动同一个 Python 智能体。

## 本仓库的 Git 约定

- 代码只推送到 `dev`，不要推送到 `main` 或 `test`。
- 提交信息和 PR 描述中不要添加 `Co-Authored-By` 或任何其他 AI 署名。

## 常用命令

Python（仓库根目录）：

```bash
uv sync                                   # 安装依赖（dev 组包含 pytest）
uv run pytest                             # 运行全部测试
uv run pytest tests/test_agent_loop.py    # 运行单个文件
uv run pytest tests/test_agent_loop.py -k <测试名>   # 运行单个测试
uv run python main_agent.py               # 智能体 REPL（参数：--once "..."、--jsonl、--new-session、--session <id>）
uv run python main_idea2video.py          # 直接运行管线，输入内容写在脚本里
uv run python main_script2video.py
uv run python main_mcp.py                 # MCP stdio 服务；需要额外依赖：uv sync --extra mcp
```

测试是 `unittest` 风格的类，通过 pytest 运行；没有 `conftest.py`，测试使用假的 LLM/生成器，不发起网络请求。项目没有配置 linter 或格式化工具。

读写文本文件时一律显式写 `encoding="utf-8"`，否则在中文 Windows（GBK）下会读坏 UTF-8 文件。需要文件锁时用 `agent_runtime/file_lock.py`，不要直接用 `fcntl`（Windows 上没有）；注意 Windows 的锁属于加锁的进程，子进程继承不到，`mcp_jobs.py` 因此让工作进程自己去拿锁。

终端界面（`ui/`，Ink + tsx，无构建步骤）：

```bash
npm --prefix ui ci
npm --prefix ui test          # 用 tsx 运行各个 *.test.ts
./aimax tui [new | resume [<session_id>]]
```

Web 界面（`web/`，Vite + React，Node 服务在 `server.mjs`）：

```bash
cd web && npm install
npm run dev        # http://127.0.0.1:4173（可用 AIMAX_WEB_HOST / AIMAX_WEB_PORT 修改）；Windows 上可用仓库根目录的 .\start.ps1
npm run build && npm run start
npm test           # vitest
```

仓库根目录的 `./aimax` 是面向源码检出的 bash 启动脚本（`tui`、`web`、`web start`），在 Windows 上需用 Git Bash 运行。安装后的 `aimax` 命令是另一个程序：`cli_entrypoints/aimax_cli.py`（`init`、`ui-install`、`agent`、`mcp`、`tui`、`web`）。

发布是手动的：`.github/workflows/publish-pypi.yml`（workflow_dispatch，仅在 `main` 上运行）。

## 配置

存在两套相互独立的配置体系，不要混用：

- **智能体运行时**（智能体 REPL、终端界面、Web 界面、MCP）：`configs/agent.local.yaml`，由 `configs/agent.example.yaml` 复制而来，已被 git 忽略。包含 `llm`、`image`、`video`、`image_selection` 等段；小说规划可选配 `embedding`/`reranker`，不配或连不上时用进程内的检索兜底（`agent_runtime/local_retrieval.py`）。每个值都可以被 `AIMAX_*` 环境变量覆盖，且环境变量优先（见 `agent_runtime/config.py`）。图像/视频的具体实现是根据 `base_url` 的域名（`openrouter.ai` 或 `yunwu.ai`）选择的；唯一的例外是本地 ComfyUI，要显式写 `provider: comfyui` 并用 `workflow` 指向一份 API 格式的工作流 JSON（占位符语法见 `tools/comfyui_client.py`）。
- **直跑管线**（`main_idea2video.py`、`main_script2video.py`）：`configs/idea2video*.yaml` / `configs/script2video*.yaml`，其中 `image_generator`/`video_generator` 以 `class_path` + `init_args` 的形式给出，由 `tools/render_backend.py` 实例化，并可为每个服务配置限流。

`run_shell` 是内置的智能体工具，只有设置了 `AIMAX_ENABLE_RUN_SHELL` 才会启用。

## 架构

### 分层

1. **`interfaces/`** —— 各阶段之间传递的 Pydantic 数据模型（角色、场景、镜头、机位、帧、图像/视频输出）。
2. **`agents/`** —— 单一职责的 LLM 步骤（编剧、分镜师、角色提取、机位图像生成、最佳图像选择、小说压缩等）。每个都封装一个 LangChain 聊天模型，返回 `interfaces` 中的模型。
3. **`tools/`** —— 各服务商的客户端。`tools/protocols.py` 把 `ImageGenerator`（`generate_single_image`）和 `VideoGenerator`（`generate_single_video`）定义为结构化 `Protocol`；新增服务商只需实现对应的异步方法，不需要继承基类。要在 `tools/__init__.py` 中导出，`class_path: tools.<类名>` 才能解析到。
4. **`pipelines/`** —— 流程编排。`Script2VideoPipeline` 是核心：角色 → 分镜 → 镜头拆解 → 机位树 → 帧提示词 → 关键帧 → 片段 → 成片。`Idea2VideoPipeline` 先由创意发展出故事和剧本，再按场景调用剧本管线。`Novel2MoviePipeline` 压缩长篇文本，用向量检索 + 重排序提取事件和场景，并生成各场景剧本。管线会把每个产物缓存到工作目录下，输出已存在的步骤会被跳过，断点续跑就是靠这个实现的。
5. **`agent_runtime/`** —— 建立在管线之上的交互式智能体（见下）。
6. **`ui/` 和 `web/`** —— 前端。

### 智能体运行时

`agent_runtime/loop.py` 中的 `build_runtime()` 负责组装：`SessionIndex` → `ToolRegistry`（`tools.py` 的内置工具 + AiMax 适配器）→ `ToolExecutor` → `PromptBuilder` → `OpenAICompatibleLLM` → `AgentLoop`。

- `AgentLoop.stream_events()` 是一个异步生成器，也是一轮对话的唯一事实来源：它调用 LLM，执行其请求的工具调用（最多 `MAX_TOOL_PASSES` 轮），把结果回传，并产出带类型的事件（`turn`、`status`、`token`、`tool_start`、`tool_progress`、`tool_result`、`terminal`、`done`、`session`、`error`、`prompt_trace`）。
- `agent_runtime/aimax_adapters.py` 把管线以三个工具的形式暴露给 LLM：`aimax_narrative_planning`、`aimax_novel_planning`、`aimax_render_video`。规划只产出文本产物；渲染是单独的、需要用户明确要求的步骤。
- `prompts/agent.md` 和 `prompts/workflow.md` 构成系统提示词。`workflow.md` 写明了各工作流的 DAG 和行为约束（用户必须先明确选择 `idea2video` / `script2video` / `novel2video`，才能调用规划工具；只有用户要求时才渲染）。要改变智能体的行为，通常是改这两个文件，而不是改代码。
- `ContextCompactor` 在 token 压力大或用户输入 `/compact` 时对历史做摘要压缩。
- `ToolResult.model_content` 用来把图像内容块带到下一次 LLM 调用（`view_image` 使用），并且被有意排除在 `as_dict()` 之外，因此图像字节不会进入日志或会话历史。

### 工作区状态

运行时把当前工作目录当作工作区：

- `.working_dir/<session_id>/{idea2video,script2video,novel2video}/` —— 产物的权威位置。所有工作流输出都必须放在当前会话目录下，绝不能直接放在 `.working_dir/<workflow>/` 下。
- `.aimax/sessions.json` —— 仅作会话索引（当前会话、阶段、过期标记、压缩摘要）；`.aimax/memory.md` —— 用户偏好。
- `SessionIndex.artifact_checklist()` 根据磁盘上的文件判断就绪状态；修改某个产物会把它的下游产物标记为过期。

### 前端与 MCP

两个前端都不包含工作流逻辑。它们都以子进程方式启动 `main_agent.py --jsonl --stdin-repl`，把用户输入写入其 stdin，并渲染 stdout 输出的 JSONL 事件流。因此，管线代码往 stdout 打印的任何内容都会破坏这个协议——适配器会重定向管线输出（`_suppress_pipeline_output`），改用进度回调上报。`AIMAX_AGENT_COMMAND`、`AIMAX_PYTHON_CMD`、`AIMAX_UV_CMD`、`AIMAX_AGENT_ENTRY` 和 `AIMAX_WORKSPACE_ROOT` 控制子进程的启动方式。

Web 界面在对话之上加了一条流程引导（`web/src/flow.ts`）：创建项目 → 选择模式 → 对话创作 → 角色设计 → 分镜规划 → 视频生成。各步的状态只根据磁盘上的产物判断，“下一步”按钮只是把一句话填进输入框，仍由用户发送、由智能体执行。点开某一步可以看到它由哪些部分组成、各完成了多少，以及当前任务在这一步的运行记录。“设计”一步包括角色、环境设计（`environment_design.json`：场景、时间天气、光线、色调、氛围、道具、环境音，由 `agents/environment_designer.py` 生成，分镜按它来画）和台词表（`dialogue.json`，由 `utils/dialogue.py` 从各镜头的音频描述里整理出来）。“分镜规划”一步以镜头表的形式展示分镜：每个场景一张表，列出每个镜头的景别/运镜、画面、台词/音效。这三列是 `storyboard.json` 里每个镜头的 `shot_type`、`summary`、`sound`，和给图像、视频模型用的长描述 `visual_desc` 并存；管线同时把它写成 `shot_list.md`（`utils/shot_list.py`）。新建项目时选的模式和生成设置（视频时长、图像增强、语音合成）存在 `.working_dir/<session_id>/.generation_settings.json`，由适配器读取（`agent_runtime/generation_settings.py`）：时长在规划时变成镜头数要求、在渲染时变成每个镜头的帧数，图像增强是 `tools/image_enhancer.py` 的二次细化，语音合成是 `utils/voiceover.py`（目前只有 Windows 自带语音）。因此这些设置对终端界面和 MCP 发起的规划、渲染同样生效。

产物页把图片和视频按“成片 / 角色 / 场景-镜头”归类（`web/src/visualLibrary.ts`），管线留下的候选画面、过渡片段等中间素材默认收起。成片可以在流程条、“视频生成”一步和产物页直接预览和下载；整个项目可以导出成 ZIP（`/api/export?session=&scope=all|visuals|documents`，`web/zip.mjs` 逐个文件流式写出、不压缩）。

Web 服务为每个项目各起一个智能体进程（`web/agents.mjs`），切换项目时原项目在后台继续运行。每个进程用环境变量 `AIMAX_PIN_SESSION` 钉在自己的会话上（`session_index.pin_process_session`），不受共享的 `active_session_id` 影响；多个智能体共用一个工作区时必须这样做。发给项目的一条消息是一个任务，同时运行的任务数受 `AIMAX_WEB_MAX_RUNNING`（默认 2）限制，超出的排队。服务端缓存每个进行中任务的事件，页面刷新或晚打开时据此恢复进度；被中途停掉的任务记在 `.aimax/logs/interrupted_turns.jsonl`，因为智能体自己的历史只在一轮结束时才写。

文本模型可以换成本机的智能体命令行（`llm.cli` 或环境变量 `AIMAX_LLM_CLI`）。设置后所有需要文本模型的地方都走命令行，不再调用 `llm` 的接口：管线里的规划和看图步骤用 `agent_runtime/cli_chat_model.py`（图片存成文件交给命令行自己读），对话智能体用 `agent_runtime/cli_agent_llm.py`（把对话和工具清单写进提示词，命令行用约定的 JSON 回复来发起工具调用）。

本机同时跑 Ollama 和 ComfyUI 时两者会抢显存，渲染会慢几十倍。`agent_runtime/gpu_turns.py` 让它们轮流使用显卡：同一时刻只有一方工作，换手时让另一方卸载模型。渲染相关的改动不要绕开它。

`main_mcp.py` 通过 stdio 提供 `aimax_plan`、`aimax_render`、`aimax_status`、`aimax_agent`（见 `agent_runtime/mcp_server.py`）。实际工作在一个分离的工作进程中运行（`main_mcp.py --worker <job_id>`，见 `agent_runtime/mcp_jobs.py`），客户端断开后仍会继续；每个工作区同一时间只能有一个任务。`integrations/aimax/` 存放 Codex / Claude Code 的插件清单。

### 打包

仓库采用扁平布局（顶层的 `agents`、`tools`、`utils` 等直接被 import），但 wheel 会通过 `pyproject.toml` 中 hatch 的 `sources` 把这些目录重映射到 `aimax_package/app/` 下，`aimax_cli.py` 也是按这个路径定位应用（找不到时回退到源码检出目录）。新增顶层包或运行时需要的文件（提示词、配置模板、资源文件）时，要同时加到 wheel 和 sdist 的 `only-include` / `sources` / `force-include` 表里，否则在源码目录下能跑，安装后的包里却会缺失。`tests/test_hygiene_guards.py` 会检查 pyproject 的一致性。
