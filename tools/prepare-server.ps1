param([string]$Python = (Join-Path $HOME 'Anaconda3.0\python.exe'))
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)
$env:UV_NO_CACHE = '1'
$env:UV_PYTHON_DOWNLOADS = 'never'
$env:UV_LINK_MODE='copy'
if (!(Test-Path -LiteralPath .local\comfy-env\Scripts\python.exe)) {
    & $Python -B -m venv --without-pip --system-site-packages .local\comfy-env
    if ($LASTEXITCODE) {throw "Cannot create the server environment"}
}
uv pip install --python .local\comfy-env\Scripts\python.exe --no-deps --only-binary :all: -r tools\comfy-extra.txt
if ($LASTEXITCODE) { throw "Backend dependencies unavailable" }
