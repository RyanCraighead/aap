$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".venv\Scripts\aap.exe")) {
    & $PSScriptRoot\install-windows.ps1
}

& .\.venv\Scripts\aap.exe serve --open-browser
