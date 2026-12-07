$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectRoot

if (-not $env:CONDA_PREFIX -or (Split-Path -Leaf $env:CONDA_PREFIX) -ne "py312") {
    Write-Error "请先激活 py312 环境：conda activate py312"
}
if (-not (Test-Path -LiteralPath ".env") -and -not $env:DEEPSEEK_API_KEY) {
    Write-Error "请设置 DEEPSEEK_API_KEY，或复制 .env.example 为 .env 并填写密钥。"
}

python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
