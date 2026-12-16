# Batch run. Example: scripts/headless.ps1 -Years 20 -Seeds 20 -Profile mock
param([int]$Years = 20, [int]$Seeds = 5, [string]$LlmProfile = 'mock', [ValidateSet('none', 'low', 'high')][string]$Sensitivity = 'none', [switch]$OpenMode, [switch]$NoSecurityEvents, [ValidateSet('isolated', 'connected')][string]$World = 'isolated')
$root = Split-Path $PSScriptRoot -Parent
$cliArgs = @('run', 'polsim', 'run', '--headless', '--years', $Years, '--seeds', $Seeds, '--profile', $LlmProfile, '--sensitivity', $Sensitivity, '--world', $World)
if ($OpenMode) { $cliArgs += '--open-mode' }
if ($NoSecurityEvents) { $cliArgs += '--no-security-events' }
Push-Location "$root/backend"; try { uv @cliArgs } finally { Pop-Location }
