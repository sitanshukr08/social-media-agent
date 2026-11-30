param([string]$DataDir = $env:STUDIO_HOME)
$ErrorActionPreference = 'Stop'
if (-not $DataDir) {
    $DataDir = Join-Path $HOME '.local/share/social-media-agent'
}
if (-not [IO.Path]::IsPathFullyQualified($DataDir)) { throw 'Use an absolute data directory.' }
$env:STUDIO_HOME = $DataDir
$env:UV_CACHE_DIR = Join-Path $DataDir '.install/win-cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $DataDir '.install/win-python'
$env:TEMP = Join-Path $DataDir '.install/win-temp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$venv = Join-Path $DataDir 'venv-windows'
$python = Join-Path $venv 'Scripts/python.exe'
uv python install 3.10.22
if ($LASTEXITCODE) { throw 'Python install failed.' }
if (-not (Test-Path -LiteralPath $python)) {
    uv venv $venv --python 3.10.22 --managed-python
    if ($LASTEXITCODE) { throw 'Virtual environment creation failed.' }
}
uv pip install --python $python --default-index https://download.pytorch.org/whl/cpu 'torch==2.5.1+cpu'
if ($LASTEXITCODE) { throw 'CPU torch install failed.' }
uv pip install --python $python -r (Join-Path $PSScriptRoot 'voice-requirements.txt')
if ($LASTEXITCODE) { throw 'Speech dependencies failed to install.' }
& $python (Join-Path $PSScriptRoot 'voice_install.py')
if ($LASTEXITCODE) { throw 'Voice asset verification failed.' }
Write-Output "Voice runtime: $python"
