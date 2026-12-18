# Saves your Anthropic API key to ai-engine/.env so the "Ask Claude" assistant and AI narratives can use Claude.
# The key is typed into a hidden prompt, checked against the Anthropic API, and never printed.
# Usage (from the project folder):  powershell -ExecutionPolicy Bypass -File scripts\set-claude-key.ps1

$ErrorActionPreference = 'Stop'
$envFile = Join-Path $PSScriptRoot '..\ai-engine\.env'
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $PSScriptRoot '..\ai-engine\.env.example') $envFile }

Write-Host 'Create a key at https://console.anthropic.com/settings/keys (usage is billed to your Anthropic account).'
$secure = Read-Host 'Paste your Anthropic API key (input hidden)' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim() }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
if (-not $key) { Write-Host 'No key entered - nothing changed.'; exit 1 }

Write-Host 'Checking the key with the Anthropic API...'
try {
  Invoke-RestMethod -Uri 'https://api.anthropic.com/v1/models?limit=1' -Headers @{ 'x-api-key' = $key; 'anthropic-version' = '2023-06-01' } | Out-Null
  Write-Host 'Key accepted.' -ForegroundColor Green
} catch {
  $code = $_.Exception.Response.StatusCode.value__
  if ($code -eq 401) { Write-Host 'The API rejected this key (401). Nothing was saved.' -ForegroundColor Red; exit 1 }
  Write-Host "Could not verify the key right now (status $code) - saving it anyway." -ForegroundColor Yellow
}

$lines = @(Get-Content $envFile -Encoding UTF8)
$found = $false
$lines = $lines | ForEach-Object { if ($_ -match '^\s*ANTHROPIC_API_KEY\s*=') { $found = $true; "ANTHROPIC_API_KEY=$key" } else { $_ } }
if (-not $found) { $lines += "ANTHROPIC_API_KEY=$key" }
[IO.File]::WriteAllLines((Resolve-Path $envFile), [string[]]$lines, (New-Object Text.UTF8Encoding $false))
$key = $null
Write-Host 'Saved to ai-engine\.env. The running app picks it up automatically - open "Ask Claude" and click "Check again".' -ForegroundColor Green
