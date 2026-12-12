$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot\backend
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
  python -m venv .venv
}
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'app\.py' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe app.py
