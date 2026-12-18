param(
  [int]$Port = 8767,
  [string]$HostAddress = "127.0.0.1"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$runtime = Join-Path $root "runtime"
$platform = Join-Path $root "platform"
$secretPath = Join-Path $runtime "deepseek.secret.txt"
$feishuSecretPath = Join-Path $runtime "feishu-webhook.secret.txt"

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class BpoCredentialManager {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct CREDENTIAL {
        public UInt32 Flags;
        public UInt32 Type;
        public string TargetName;
        public string Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public UInt32 CredentialBlobSize;
        public IntPtr CredentialBlob;
        public UInt32 Persist;
        public UInt32 AttributeCount;
        public IntPtr Attributes;
        public string TargetAlias;
        public string UserName;
    }

    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CredRead(string target, int type, int reservedFlag, out IntPtr credentialPtr);

    [DllImport("advapi32.dll")]
    private static extern void CredFree(IntPtr credentialPtr);

    public static string ReadSecret(string target) {
        IntPtr pointer;
        if (!CredRead(target, 1, 0, out pointer) || pointer == IntPtr.Zero) {
            return "";
        }
        try {
            CREDENTIAL credential = (CREDENTIAL)Marshal.PtrToStructure(pointer, typeof(CREDENTIAL));
            if (credential.CredentialBlob == IntPtr.Zero || credential.CredentialBlobSize == 0) {
                return "";
            }
            return Marshal.PtrToStringUni(
                credential.CredentialBlob,
                (int)(credential.CredentialBlobSize / 2)
            ).TrimEnd('\0');
        } finally {
            CredFree(pointer);
        }
    }
}
'@

$pythonPathFile = Join-Path $runtime "python-path.txt"
$python = if (Test-Path -LiteralPath $pythonPathFile) {
  (Get-Content -Raw -LiteralPath $pythonPathFile).Trim()
} else {
  (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $python -or -not (Test-Path -LiteralPath $python)) {
  throw "未找到 Python，请先运行 setup.ps1。"
}

$managedModelKey = [BpoCredentialManager]::ReadSecret("BPO/model/api_key")
if ($managedModelKey) {
  $env:DEEPSEEK_API_KEY = $managedModelKey
} elseif (Test-Path -LiteralPath $secretPath) {
  try {
    $encrypted = (Get-Content -Raw -LiteralPath $secretPath).Trim()
    $secure = ConvertTo-SecureString $encrypted
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
      $env:DEEPSEEK_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
      [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
  } catch {
    Write-Warning "旧模型密钥文件无法在当前 Windows 账户下解密，继续使用凭据管理器或其他配置。"
  }
}

$managedWebhook = [BpoCredentialManager]::ReadSecret("BPO/feishu/webhook")
$feishuDecryptFailed = $false
if ($managedWebhook) {
  $env:BPO_FEISHU_WEBHOOK = $managedWebhook
} elseif (Test-Path -LiteralPath $feishuSecretPath) {
  try {
    $encryptedFeishu = (Get-Content -Raw -LiteralPath $feishuSecretPath).Trim()
    $secureFeishu = ConvertTo-SecureString $encryptedFeishu
    $feishuBstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureFeishu)
    try {
      $env:BPO_FEISHU_WEBHOOK = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($feishuBstr)
    } finally {
      [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($feishuBstr)
    }
  } catch {
    $feishuDecryptFailed = $true
    Write-Warning "旧飞书 Webhook 文件无法在当前 Windows 账户下解密，继续使用凭据管理器或其他配置。"
  }
}
if ($feishuDecryptFailed -and -not $env:BPO_FEISHU_WEBHOOK) {
  Write-Warning "旧飞书 Webhook 无法在当前账户解密；服务将改用飞书机器人应用凭据发送群卡片。"
}

if (-not $env:BPO_PORT) {
  $env:BPO_PORT = [string]$Port
}
if (-not $env:BPO_HOST) {
  $env:BPO_HOST = $HostAddress
}
if (-not $env:BPO_COPILOT_PROVIDER) {
  $env:BPO_COPILOT_PROVIDER = "cloud"
}

# 自动把当前版本的签名 CRX 设为更新地址使用的固定文件，避免版本清单与安装包错位。
$extensionManifest = Join-Path $root "extension\manifest.json"
if (Test-Path -LiteralPath $extensionManifest) {
  $extensionVersion = (Get-Content -Raw -Encoding UTF8 -LiteralPath $extensionManifest | ConvertFrom-Json).version
  $versionedCrx = Join-Path $platform "downloads\boke-ai-copilot-v$extensionVersion.crx"
  $activeCrx = Join-Path $platform "downloads\boke-ai-copilot.crx"
  if (Test-Path -LiteralPath $versionedCrx) {
    Copy-Item -LiteralPath $versionedCrx -Destination $activeCrx -Force
  }
}

Set-Location -LiteralPath $platform
& $python "server.py"
