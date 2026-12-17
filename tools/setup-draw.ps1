# Local SVG renderer used by the role workbench. No change to the shared Python or model worker.
$ErrorActionPreference = 'Stop'
$homeDir = Split-Path -Parent $PSScriptRoot
$cacheDir = Join-Path $homeDir '.local/uv-02d'
$python = Join-Path $homeDir '.venv/Scripts/python.exe'
$dest = Join-Path $homeDir '.local/d-draw'
if (!(Test-Path -LiteralPath $python)) { throw 'Set up the core first' }
$previous = $env:UV_PYTHON_DOWNLOADS
try {
    $env:UV_PYTHON_DOWNLOADS = 'never'
    uv pip install --cache-dir $cacheDir --only-binary=:all: --no-deps --python $python --target $dest 'resvg-py==0.5.0'
    if ($LASTEXITCODE) { throw 'Local renderer setup failed' }
} finally { $env:UV_PYTHON_DOWNLOADS=$previous }

