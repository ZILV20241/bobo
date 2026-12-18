$taskName = "Boke-AI-Copilot-8767"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
$secretPath = Join-Path $PSScriptRoot "runtime\deepseek.secret.txt"
if (Test-Path -LiteralPath $secretPath) {
  Remove-Item -LiteralPath $secretPath -Force
}
Write-Host "波克客服中台计划任务和本地加密密钥已移除。"
