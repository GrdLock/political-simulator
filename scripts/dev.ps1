# Start backend (8000) and frontend (5173). Ctrl+C stops both.
param([switch]$NoBrowser)
$root = Split-Path $PSScriptRoot -Parent
$api = Start-Process uv -ArgumentList 'run', 'uvicorn', 'polsim.api.app:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory "$root/backend" -NoNewWindow -PassThru
try {
  if (-not $NoBrowser) { Start-Job { Start-Sleep 4; Start-Process 'http://localhost:5173' } | Out-Null }
  Push-Location "$root/frontend"
  pnpm dev
} finally {
  Pop-Location
  if (-not $api.HasExited) { taskkill /PID $api.Id /T /F | Out-Null }
}
