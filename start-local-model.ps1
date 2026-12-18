param(
  [int]$Port = 11434,
  [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$runtime = Join-Path $root "runtime"
$platform = Join-Path $root "platform"
$pythonPathFile = Join-Path $runtime "python-path.txt"
$python = if (Test-Path -LiteralPath $pythonPathFile) {
  (Get-Content -Raw -LiteralPath $pythonPathFile).Trim()
} else {
  (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $python -or -not (Test-Path -LiteralPath $python)) {
  throw "Python was not found. Run setup.ps1 first."
}

$env:PYTHONPATH = Join-Path $runtime "local-model\python-packages"
$env:BPO_LOCAL_MODEL_HOST = $HostAddress
$env:BPO_LOCAL_MODEL_PORT = [string]$Port
$env:BPO_LOCAL_MODEL_PROVIDER = "cpu"
$env:BPO_LOCAL_MODEL_DIR = "qwen2.5-3b-instruct"
$env:BPO_LOCAL_MODEL_CONTEXT = "4096"
$env:BPO_LOCAL_MODEL_MAX_OUTPUT = "512"

Set-Location -LiteralPath $platform
& $python "local_model\local_model_server.py"
