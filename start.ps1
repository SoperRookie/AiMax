# 在 Windows 上启动 AiMax 的 Web 界面（本地 Ollama + ComfyUI 的配置）。
# 用法：在仓库根目录运行  .\start.ps1
# 已经设置过的环境变量不会被覆盖，可以先设好再运行来改默认值。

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
if (-not (Test-Path (Join-Path $root 'web\node_modules'))) {
    Write-Host '首次运行，正在安装 Web 界面的依赖...'
    npm --prefix (Join-Path $root 'web') install
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# 让 Web 服务用项目自己的 Python 环境启动智能体。
Set-Default 'AIMAX_PYTHON_CMD' $python
# 避免中文 Windows（GBK）下的编码报错。
Set-Default 'PYTHONUTF8' '1'
# 本地模型的上下文长度，让智能体及时压缩历史。
Set-Default 'AIMAX_CONTEXT_WINDOW_TOKENS' '32768'
# 本地模型比云端慢，而且并发请求要排队，放宽超时（单位：秒）。
Set-Default 'AIMAX_PLANNING_LLM_TIMEOUT_SECONDS' '1800'
Set-Default 'AIMAX_LLM_REQUEST_TIMEOUT_SECONDS' '1800'
Set-Default 'AIMAX_NARRATIVE_STEP_TIMEOUT_SECONDS' '3600'

# Ollama 没运行就在后台拉起来。它不随本脚本退出，要停止请在任务管理器里结束 ollama。
$ollamaUrl = 'http://127.0.0.1:11434/api/tags'
if (-not (Test-Url $ollamaUrl)) {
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
            Write-Host '提示：Ollama 启动后 15 秒内没有响应，对话和规划可能失败。' -ForegroundColor Yellow
        }
    } else {
        Write-Host '提示：找不到 ollama 命令，对话和规划会失败。请先安装并启动 Ollama。' -ForegroundColor Yellow
    }
}
if (-not (Test-Url 'http://127.0.0.1:8188/system_stats')) {
    Write-Host '提示：ComfyUI 没有运行（http://127.0.0.1:8188），渲染图像和视频前请先打开它。' -ForegroundColor Yellow
}

$webHost = if ($env:AIMAX_WEB_HOST) { $env:AIMAX_WEB_HOST } else { '127.0.0.1' }
$webPort = if ($env:AIMAX_WEB_PORT) { $env:AIMAX_WEB_PORT } else { '4173' }
Write-Host "正在启动 AiMax：http://${webHost}:${webPort}  （按 Ctrl+C 停止）" -ForegroundColor Green

Set-Location $root
npm --prefix (Join-Path $root 'web') run dev
