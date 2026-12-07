# AiMax 运行指南

## 环境准备

跑通项目需要 Python 3.12+、uv 和 Node.js 三样工具,外加模型服务的 API Key。

| 工具 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.12 或更高 | 智能体、管线、MCP 服务 |
| uv | 最新版 | 管理 Python 依赖和虚拟环境 |
| Node.js + npm | 20 或更高 | 终端界面(`ui/`)和 Web 界面(`web/`) |
| Git Bash | 随 Git for Windows 安装 | 仅 Windows:运行仓库根目录的 `./aimax` 启动脚本 |

只用命令行智能体或直跑管线时,可以不装 Node.js。

## 安装依赖

所有命令都在仓库根目录执行,Python 依赖必装,两个前端按需安装。

1. 安装 Python 依赖(含 pytest):

    ```bash
    uv sync
    ```

2. 需要 MCP 服务时,改用带额外依赖的安装:

    ```bash
    uv sync --extra mcp
    ```

3. 需要终端界面时,安装 `ui/` 的依赖:

    ```bash
    npm --prefix ui ci
    ```

4. 需要 Web 界面时,安装 `web/` 的依赖:

    ```bash
    cd web
    npm install
    ```

## 配置

项目有两套互相独立的配置,按你要用的运行方式填其中一套即可。

### 智能体运行时(REPL、终端界面、Web 界面、MCP)

复制模板并填入模型、地址和 Key,该文件已被 git 忽略:

```powershell
Copy-Item configs/agent.example.yaml configs/agent.local.yaml
```

| 配置段 | 是否必填 | 说明 |
| --- | --- | --- |
| `llm` | 必填 | 规划用的聊天模型,OpenAI 兼容接口;关键帧多选一时需支持视觉 |
| `image` | 渲染时必填 | 关键帧和角色肖像生成 |
| `video` | 渲染时必填 | 逐镜头视频生成 |
| `image_selection.num_candidates` | 可选 | 每帧候选图数量,默认 2;设为 1 则不做视觉筛选 |
| `embedding`、`reranker` | 否 | 小说规划的向量检索与重排序；不配置时用内置的字词匹配检索 |
| `content.rating` | 否 | 内容分级,`general`(默认)或 `adult`,见下 |
| `network.local_only` | 否 | 仅限本地:模型服务地址必须在本机或内网,见下 |

两条容易踩坑的规则:

- 图像和视频的实现由 `base_url` 的域名决定,只识别 `openrouter.ai` 和 `yunwu.ai`,没有单独的 provider 配置项。
- `image` 和 `video` 的 `api_key` 留空时,会回退使用 `llm` 的 Key。

每个值都能用环境变量覆盖,且环境变量优先。命名规则是 `AIMAX_<段>_<键>`,例如:

```powershell
$env:AIMAX_LLM_MODEL = "<模型名>"
$env:AIMAX_LLM_BASE_URL = "<接口地址>"
$env:AIMAX_LLM_API_KEY = "<你的 Key>"
$env:AIMAX_IMAGE_API_KEY = "<你的 Key>"
$env:AIMAX_VIDEO_API_KEY = "<你的 Key>"
```

`AIMAX_API_KEY` 可作为 llm、image、video 三者共用的兜底 Key。

#### 内容分级与全自托管部署

`content.rating`(或环境变量 `AIMAX_CONTENT_RATING`)决定给模型的内容要求:

- `general`(默认):故事和分镜保持适合所有观众,敏感画面用暗示代替。
- `adult`:面向成人观众的制作方使用。成人题材按剧本原样写,但有两条不放宽:所有角色必须是成年人;不得出现真实人物。

这个设置只改变提示词,不检查模型的产出,也不能让托管服务接受它们禁止的内容。用 `adult` 时应当全部使用自己部署的模型:

- `llm.base_url` 指向本机或内网的 OpenAI 兼容服务(例如 Ollama 的 `http://127.0.0.1:11434/v1`)。
- `image` 和 `video` 写 `provider: comfyui` 并各自指定工作流。
- `embedding`、`reranker` 不配置,用内置检索。
- 三个 `base_url` 都必须显式填写:留空时会回退到默认的托管服务地址。
- 打开 `network.local_only: true`(或 `AIMAX_LOCAL_ONLY=1`):之后任何指向本机和内网以外的服务地址都会直接报错、不发请求,留空回退到托管地址的情况也会被拦住。公司自己的域名写进 `network.allowed_hosts`。打开后不能使用命令行大脑(`llm.cli`、`llm.command`)。这个开关只管智能体运行时的配置,直跑管线用的 `configs/idea2video*.yaml`、`configs/script2video*.yaml` 不受它约束。

成年人和真实人物这两条只写在提示词里,模型未必总是遵守,成片仍需人工审核;当地法规要求的处理(例如打码)也要在后期完成。

### 直跑管线(`main_idea2video.py`、`main_script2video.py`)

直接编辑 `configs/idea2video.yaml` 或 `configs/script2video.yaml`,填入三处 `api_key`:

- `chat_model.init_args`:模型名、`base_url` 和 Key。
- `image_generator` 与 `video_generator`:用 `class_path`(如 `tools.ImageGeneratorNanobananaGoogleAPI`)指定实现类,`init_args` 里填 Key。
- 每个服务可设 `max_requests_per_minute` 和 `max_requests_per_day` 限流,设为 `null` 关闭。

这两个文件受 git 跟踪,填了 Key 之后不要提交。`*_minimax.yaml` 是聊天模型改用 MiniMax 的同类模板,图像和视频生成类不变。

## 运行方式

五种入口里,前四种走同一个 Python 智能体,只有直跑管线绕过智能体。第一次建议先用智能体 REPL 验证配置。

| 入口 | 启动命令 | 适用场景 |
| --- | --- | --- |
| 智能体 REPL | `uv run python main_agent.py` | 命令行对话,最快验证配置 |
| 终端界面 | `./aimax tui` | 在终端里用图形化的会话界面 |
| Web 界面 | `npm run dev`(在 `web/` 下) | 浏览器操作,访问 http://127.0.0.1:4173 |
| 直跑管线 | `uv run python main_idea2video.py` | 不经对话,一次性从输入跑到成片 |
| MCP 服务 | `uv run python main_mcp.py` | 供 Claude Code、Codex 等客户端调用 |

### 智能体 REPL

```bash
uv run python main_agent.py                      # 交互式对话,Ctrl+C 退出
uv run python main_agent.py --once "你的需求"     # 只跑一轮后退出
uv run python main_agent.py --new-session        # 新建会话
uv run python main_agent.py --session <id>       # 恢复指定会话
uv run python main_agent.py --jsonl              # 每行输出一个 JSON 事件
```

对话流程分两步:

1. 先明确告诉智能体用哪个工作流(`idea2video`、`script2video` 或 `novel2video`),它才会开始规划,规划只产出文本。
2. 确认规划结果后,明确要求“渲染”,它才会生成图像和视频。

输入 `/compact` 可以手动压缩对话历史。

### 终端界面

先装好 `ui/` 的依赖,然后在 Git Bash 里执行:

```bash
./aimax tui                        # 恢复当前会话
./aimax tui new                    # 新建会话
./aimax tui resume <session_id>    # 恢复指定会话
```

### Web 界面

```bash
cd web
npm run dev                        # 开发模式
npm run build && npm run start     # 构建后以生产模式运行
```

默认地址是 http://127.0.0.1:4173,可用 `AIMAX_WEB_HOST` 和 `AIMAX_WEB_PORT` 修改。在 Git Bash 里也可以用 `./aimax web` 和 `./aimax web start`,在 PowerShell 里用 `.\start.ps1`。

### 日志在哪里

- **启动 Web 服务的终端窗口**:每个项目的工具调用、渲染进度和错误会逐行打印,行首是时间和项目 ID。不想看可以设 `AIMAX_WEB_QUIET=1`。
- **`.aimax/logs/aimax-<日期>.log`**:智能体进程写的完整日志,包括工具调用与进度、每个错误、以及管线里的警告(例如"模型不支持看图,改按文字描述挑参考图")。Web、终端界面和 `main_agent.py` 都会写;同一工作区的多个项目写进同一个文件,每行带进程号和项目 ID。用 `AIMAX_LOG_LEVEL=DEBUG` 可以看到更细的内容。在 PowerShell 里实时查看:`Get-Content .aimax\logsimax-*.log -Wait -Tail 50 -Encoding utf8`。
- **`.aimax/logs/tool_calls.jsonl`**:每次工具调用的参数和结果。
- ComfyUI 和 Ollama 自己的报错在它们各自的窗口里,不在这里。

### 直跑管线

输入内容写在脚本顶部的变量里,改完再运行:

```bash
uv run python main_idea2video.py       # 改 idea、user_requirement、style
uv run python main_script2video.py     # 改 script、user_requirement、style
```

两个脚本分别读取 `configs/idea2video.yaml` 和 `configs/script2video.yaml`。中断后重跑会跳过已生成的产物,从断点继续。

### MCP 服务

```bash
uv sync --extra mcp
uv run python main_mcp.py
```

服务通过 stdio 提供 `aimax_plan`、`aimax_render`、`aimax_status`、`aimax_agent` 四个工具。每个工作区同一时间只能跑一个任务,客户端断开后任务仍会继续。

## 产物位置

成片文件名是 `final_video.mp4`,所在目录取决于运行入口。运行时把启动命令所在的目录当作工作区。

| 路径 | 内容 |
| --- | --- |
| `.working_dir/<session_id>/idea2video/` | 智能体运行时的 idea2video 产物 |
| `.working_dir/<session_id>/script2video/` | 智能体运行时的 script2video 产物 |
| `.working_dir/<session_id>/novel2video/` | 智能体运行时的 novel2video 产物 |
| `.working_dir/idea2video/`、`.working_dir/script2video/` | 直跑管线的产物,由配置里的 `working_dir` 决定 |
| `.aimax/sessions.json` | 会话索引:当前会话、阶段、过期标记 |
| `.aimax/memory.md` | 用户偏好 |

想重新生成某一步,删掉对应的产物文件再运行即可,已存在的产物不会重做。

## 运行测试

测试全部使用假的 LLM 和生成器,不发网络请求,也不需要 API Key。

```bash
uv run pytest                                        # 全部 Python 测试
uv run pytest tests/test_agent_loop.py               # 单个文件
uv run pytest tests/test_agent_loop.py -k <测试名>    # 单个测试
npm --prefix ui test                                 # 终端界面测试
npm --prefix web test                                # Web 界面测试(vitest)
```

## Windows 注意事项与常见问题

在 Windows 上有一件事和其他平台不同:

- `./aimax` 是 bash 脚本,只能在 Git Bash 里运行,PowerShell 里用不了。`uv run python ...` 和 `npm ...` 命令在 PowerShell 里正常;启动 Web 界面可以直接用 `.\start.ps1`。

| 现象 | 原因与处理 |
| --- | --- |
| `error: ui dependencies are missing` | 没装终端界面依赖,执行 `npm --prefix ui ci` |
| `error: web dependencies are missing` | 没装 Web 依赖,在 `web/` 下执行 `npm install` |
| 智能体启动正常但调用模型报鉴权错误 | `configs/agent.local.yaml` 不存在或 `api_key` 为空;文件缺失时不会报错,而是静默使用内置默认地址 |
| 渲染时找不到图像或视频实现 | `image`/`video` 的 `base_url` 域名不是 `openrouter.ai` 或 `yunwu.ai` |
| 智能体提示 `run_shell is disabled` | 该工具默认关闭,需要时设置 `AIMAX_ENABLE_RUN_SHELL=1` |
| 读写中文文本报编码错误 | 中文 Windows 默认 GBK,代码里读写文件要显式写 `encoding="utf-8"` |
