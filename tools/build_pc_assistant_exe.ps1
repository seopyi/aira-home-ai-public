param(
    [string]$PythonExe = "python",
    [switch]$CopySourceEnv
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$pcDir = Join-Path $repoRoot "apps\pc-assistant"
$venvDir = Join-Path $repoRoot ".venv-pc-assistant-build"
$tempDir = Join-Path $repoRoot ".build-tmp"
$pcDistRoot = Join-Path $pcDir "dist"
$pcBuildRoot = Join-Path $pcDir "build"
$distDir = Join-Path $pcDir "dist\ARIADesktopAssistant"
$legacyDistDir = Join-Path $repoRoot "dist\ARIADesktopAssistant"
$desktopEnvExample = Join-Path $pcDir ".env.desktop.example"
$desktopEnv = Join-Path $distDir ".env"
$desktopEnvFromBundle = Join-Path $distDir ".env.desktop.example"
$rootEnv = Join-Path $repoRoot ".env"

New-Item -ItemType Directory -Force -Path $tempDir | Out-Null
$env:TEMP = $tempDir
$env:TMP = $tempDir

Write-Host "==> Preparing build venv"
if (-not (Test-Path $venvDir)) {
    & $PythonExe -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create build venv"
    }
}

$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Build venv python not found: $venvPython"
}

& $venvPython -m pip --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "==> Bootstrapping pip in build venv"
    & $venvPython -m ensurepip --upgrade --default-pip
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to bootstrap pip inside build venv"
    }
}

Write-Host "==> Installing build dependencies"
& $venvPython -m pip install --upgrade pip setuptools wheel
if ($LASTEXITCODE -ne 0) {
    throw "Failed to upgrade pip/setuptools/wheel"
}
$packages = @(
    "pyinstaller>=6.0.0",
    "openai>=1.0.0",
    "python-dotenv>=1.0.0",
    "numpy>=1.26.0",
    "sounddevice>=0.4.6",
    "soundfile>=0.12.1",
    "requests>=2.31.0",
    "webrtcvad-wheels>=2.0.14",
    "edge-tts>=6.1.0",
    "pyttsx3>=2.90",
    "faster-whisper>=1.0.0"
)
& $venvPython -m pip install @packages
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install desktop build dependencies"
}

Write-Host "==> Running import smoke test"
$env:PYTHONPATH = $pcDir
& $venvPython -c "import config, voice_assistant; print('smoke:ok'); print(config.ARIA_SERVER_URL)"
if ($LASTEXITCODE -ne 0) {
    throw "Import smoke test failed"
}

Write-Host "==> Building EXE with PyInstaller"
Push-Location $repoRoot
try {
    & $venvPython -m PyInstaller --noconfirm --clean --distpath $pcDistRoot --workpath $pcBuildRoot (Join-Path $pcDir "voice_assistant.spec")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed"
    }
}
finally {
    Pop-Location
}

if (-not (Test-Path $distDir)) {
    if (Test-Path $legacyDistDir) {
        New-Item -ItemType Directory -Force -Path $pcDistRoot | Out-Null
        Copy-Item -Recurse -Force -LiteralPath $legacyDistDir -Destination $pcDistRoot
    }
}

if (-not (Test-Path $distDir)) {
    throw "Build output not found: $distDir"
}

Write-Host "==> Preparing runtime env"
if (-not (Test-Path $desktopEnv)) {
    if ($CopySourceEnv -and (Test-Path $rootEnv)) {
        Copy-Item -LiteralPath $rootEnv -Destination $desktopEnv -Force
    }
    elseif (Test-Path $desktopEnvFromBundle) {
        Copy-Item -LiteralPath $desktopEnvFromBundle -Destination $desktopEnv -Force
    }
    elseif (Test-Path $desktopEnvExample) {
        Copy-Item -LiteralPath $desktopEnvExample -Destination $desktopEnv -Force
    }
}

Write-Host ""
Write-Host "Build complete:"
Write-Host "  EXE: $distDir\ARIADesktopAssistant.exe"
Write-Host "  ENV: $desktopEnv"
