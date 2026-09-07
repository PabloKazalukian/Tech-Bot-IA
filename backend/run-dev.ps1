# Levanta el backend en 0.0.0.0 para que responda en la LAN
# (http://192.168.1.36:8000) y no solo en 127.0.0.1.
$ErrorActionPreference = "Stop"
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectDir

& "$projectDir\.venv\Scripts\Activate.ps1"

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000