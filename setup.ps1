param(
  [int]$Port = 8767,
  [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$runtime = Join-Path $root "runtime"
$platform = Join-Path $root "platform"
$secretPath = Join-Path $runtime "deepseek.secret.txt"
$pythonPathFile = Join-Path $runtime "python-path.txt"

New-Item -ItemType Directory -Path $runtime -Force | Out-Null

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) {
  throw "未找到 Python。请安装 Python 3.9 或更高版本。"
}
Set-Content -LiteralPath $pythonPathFile -Value $python -Encoding UTF8

$localModelSetup = Join-Path $root "setup-local-model.ps1"
if (Test-Path -LiteralPath $localModelSetup) {
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $localModelSetup -Port 11434
  if ($LASTEXITCODE -ne 0) {
    Write-Warning "Local model failed to start; the main service will use cloud fallback."
  }
}

if (-not (Test-Path -LiteralPath $secretPath)) {
  $secureKey = Read-Host "请输入新的 DeepSeek API Key" -AsSecureString
  if ($secureKey.Length -eq 0) {
    throw "API Key 不能为空。"
  }
  $encrypted = $secureKey | ConvertFrom-SecureString
  Set-Content -LiteralPath $secretPath -Value $encrypted -Encoding ASCII
}

$env:BPO_PORT = [string]$Port
$env:BPO_HOST = $HostAddress

$startScript = Join-Path $root "start.ps1"
$taskName = "Boke-AI-Copilot-8767"
$action = New-ScheduledTaskAction `
  -Execute "powershell.exe" `
  -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$startScript`" -Port $Port -HostAddress `"$HostAddress`""
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Days 3650)

Register-ScheduledTask `
  -TaskName $taskName `
  -Action $action `
  -Trigger $trigger `
  -Settings $settings `
  -Description "波克客服 AI 中台与浏览器副驾驶服务" `
  -Force | Out-Null

Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $taskName
Start-Sleep -Seconds 4

try {
  $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 6
  if (-not $health.ok) {
    throw "健康检查未通过"
  }
  Write-Host "部署完成：http://${HostAddress}:$Port"
  Write-Host "浏览器扩展已预配置到 http://127.0.0.1:$Port"
} catch {
  throw "服务已创建，但健康检查失败：$($_.Exception.Message)"
}
