$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:UV_NO_CACHE='1'
$env:UV_LINK_MODE='copy'
$env:UV_PYTHON_DOWNLOADS='never'
if (!(Test-Path -LiteralPath .venv\Scripts\python.exe)) {
  python -B -m venv .venv --without-pip
  if ($LASTEXITCODE) { throw "Cannot create Atelier environment" }
}
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
if ($LASTEXITCODE) { throw "Cannot install core packages" }
