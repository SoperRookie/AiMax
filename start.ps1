# 在 Windows 上启动 AiMax 的 Web 界面（图像和视频走本地 ComfyUI）。
# 用法：在仓库根目录运行  .\start.ps1            启动时选择由谁来写故事、剧本和分镜
#                          .\start.ps1 -Brain claude   跳过选择，可选 ollama / claude / cursor / codex / hermes / openclaw
# 已经设置过的环境变量不会被覆盖，可以先设好再运行来改默认值。

param(
    [ValidateSet('ask', 'ollama', 'claude', 'cursor', 'codex', 'hermes', 'openclaw')]
    [string]$Brain = 'ask'
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

function Set-Default([string]$Name, [string]$Value) {
    if (-not [Environment]::GetEnvironmentVariable($Name)) {
        [Environment]::SetEnvironmentVariable($Name, $Value)
    }
}

function Test-Url([string]$Url) {
    try {
        Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host '找不到 .venv，请先在仓库根目录运行：uv sync' -ForegroundColor Red
    exit 1
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host '找不到 npm，请先安装 Node.js。' -ForegroundColor Red
    exit 1
}
if (-not (Test-Path (Join-Path $root 'web\node_modules\vite'))) {
    Write-Host '首次运行，正在安装 Web 界面的依赖...'
    npm --prefix (Join-Path $root 'web') install
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# 让 Web 服务用项目自己的 Python 环境启动智能体。
Set-Default 'AIMAX_PYTHON_CMD' $python
# 避免中文 Windows（GBK）下的编码报错。
Set-Default 'PYTHONUTF8' '1'
# 本地模型的上下文长度，让对话智能体及时压缩历史。
Set-Default 'AIMAX_CONTEXT_WINDOW_TOKENS' '32768'
# 本地模型比云端慢，而且并发请求要排队，放宽超时（单位：秒）。
Set-Default 'AIMAX_PLANNING_LLM_TIMEOUT_SECONDS' '1800'
Set-Default 'AIMAX_LLM_REQUEST_TIMEOUT_SECONDS' '1800'
Set-Default 'AIMAX_NARRATIVE_STEP_TIMEOUT_SECONDS' '3600'

$webHost = if ($env:AIMAX_WEB_HOST) { $env:AIMAX_WEB_HOST } else { '127.0.0.1' }
$webPort = if ($env:AIMAX_WEB_PORT) { $env:AIMAX_WEB_PORT } else { '4173' }
if (Test-Url "http://${webHost}:${webPort}/api/health") {
    Write-Host "AiMax 已经在运行：http://${webHost}:${webPort}  直接在浏览器里打开即可。" -ForegroundColor Green
    Write-Host '如果想重新启动，请先关掉正在运行的那个（在它的窗口按 Ctrl+C），再运行本脚本。'
    exit 0
}

# 选择“大脑”：由谁来对话、写故事剧本分镜、以及渲染时看图挑参考图。
# 选本机的智能体命令行时，用的是它自己的账号和模型。
$brains = @(
    @{ Key = 'ollama';   Label = '本地 Ollama（按 configs\agent.local.yaml）'; Commands = @() },
    @{ Key = 'claude';   Label = 'Claude Code';      Commands = @('claude') },
    @{ Key = 'cursor';   Label = 'Cursor';           Commands = @('agent', 'cursor-agent') },
    @{ Key = 'codex';    Label = 'Codex';            Commands = @('codex') },
    @{ Key = 'hermes';   Label = 'Hermes（爱马仕）'; Commands = @('hermes') },
    @{ Key = 'openclaw'; Label = 'OpenClaw（龙虾）'; Commands = @('openclaw') }
)

function Test-Brain($Item) {
    if ($Item.Commands.Count -eq 0) { return $true }
    foreach ($name in $Item.Commands) {
        if (Get-Command $name -ErrorAction SilentlyContinue) { return $true }
    }
    return $false
}

# 每次启动都问一遍（上次的选择会留在这个终端窗口的环境变量里，这里不沿用）；用 -Brain 可以跳过。
if ($Brain -eq 'ask') {
    if ([Console]::IsInputRedirected) {
        $Brain = 'ollama'
    } else {
        Write-Host ''
        Write-Host '由谁来当大脑（对话、规划、看图）？'
        for ($i = 0; $i -lt $brains.Count; $i++) {
            $mark = if (Test-Brain $brains[$i]) { '' } else { '  [未安装]' }
            Write-Host ("  {0}. {1}{2}" -f ($i + 1), $brains[$i].Label, $mark)
        }
        while ($true) {
            $answer = Read-Host '输入序号（直接回车选 1）'
            if (-not $answer) { $answer = '1' }
            $index = 0
            if ([int]::TryParse($answer, [ref]$index) -and $index -ge 1 -and $index -le $brains.Count) {
                $picked = $brains[$index - 1]
                if (Test-Brain $picked) { $Brain = $picked.Key; break }
                Write-Host "$($picked.Label) 没有安装，找不到命令 $($picked.Commands[0])。请换一个。" -ForegroundColor Yellow
            } else {
                Write-Host "请输入 1 到 $($brains.Count) 之间的序号。" -ForegroundColor Yellow
            }
        }
    }
}

$chosen = $brains | Where-Object { $_.Key -eq $Brain } | Select-Object -First 1
if (-not $chosen) {
    Write-Host "不认识的大脑：$Brain" -ForegroundColor Red
    exit 1
}
if (-not (Test-Brain $chosen)) {
    Write-Host "$($chosen.Label) 没有安装，找不到命令 $($chosen.Commands[0])。" -ForegroundColor Red
    exit 1
}
if ($Brain -eq 'ollama') {
    Remove-Item Env:AIMAX_LLM_CLI -ErrorAction SilentlyContinue
} else {
    $env:AIMAX_LLM_CLI = $Brain
}
Write-Host "大脑：$($chosen.Label)" -ForegroundColor Cyan

# 只有选本地 Ollama 当大脑时才需要它：没运行就在后台拉起来。它不随本脚本退出，要停止请在任务管理器里结束 ollama。
# 选了命令行当大脑后，对话、规划和看图都交给命令行，不再用 Ollama（小说转视频的向量检索在 Ollama 没开时会改用内置检索）。
$ollamaUrl = 'http://127.0.0.1:11434/api/tags'
if ($Brain -eq 'ollama' -and -not (Test-Url $ollamaUrl)) {
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Write-Host '正在后台启动 Ollama...'
        Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden
        $ready = $false
        foreach ($i in 1..15) {
            Start-Sleep -Seconds 1
            if (Test-Url $ollamaUrl) { $ready = $true; break }
        }
        if ($ready) {
            Write-Host 'Ollama 已启动。'
        } else {
            Write-Host '提示：Ollama 启动后 15 秒内没有响应，用到它的步骤可能失败。' -ForegroundColor Yellow
        }
    } else {
        Write-Host '提示：找不到 ollama 命令，用到它的步骤会失败。' -ForegroundColor Yellow
    }
}
if (-not (Test-Url 'http://127.0.0.1:8188/system_stats')) {
    Write-Host '提示：ComfyUI 没有响应（http://127.0.0.1:8188）。如果没开，渲染图像和视频前请先打开它；如果它正在渲染，可以忽略这条提示。' -ForegroundColor Yellow
}

Write-Host "正在启动 AiMax：http://${webHost}:${webPort}  （按 Ctrl+C 停止）" -ForegroundColor Green

Set-Location $root
npm --prefix (Join-Path $root 'web') run dev
