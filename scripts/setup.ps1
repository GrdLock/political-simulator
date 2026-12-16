# One-time setup: Python and Node dependencies, TypeScript contracts, local model.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
foreach ($c in 'uv', 'node', 'pnpm') {
  if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { throw "$c is not installed. Install it and run setup again." }
}
Push-Location "$root/backend"; uv sync; if ($LASTEXITCODE) { throw 'uv sync failed' }; Pop-Location
Push-Location "$root/frontend"; pnpm install; if ($LASTEXITCODE) { throw 'pnpm install failed' }; Pop-Location
Push-Location "$root/backend"; uv run python ../scripts/export_ts.py; if ($LASTEXITCODE) { throw 'contract export failed' }; Pop-Location
$model = (Select-String -Path "$root/config/models.yaml" -Pattern '^\s+local:\s+(\S+:\S+)').Matches[0].Groups[1].Value
try {
  $tags = (Invoke-RestMethod http://localhost:11434/api/tags -TimeoutSec 5).models.name
  if ($tags -notcontains $model) { Write-Host "Pulling local model $model..."; ollama pull $model }
  Write-Host "Ollama ready with $model."
} catch { Write-Warning "Ollama is not answering on port 11434. Start it, then run: ollama pull $model" }
Write-Host 'Setup complete. Start with scripts/dev.ps1'
