# Voice Assistant EXE Packaging Guide

## Packaging Target

The desktop voice assistant is packaged as a PyInstaller one-folder build.

Output target:

- `apps/pc-assistant/dist/ARIADesktopAssistant/ARIADesktopAssistant.exe`

One-folder is used on purpose because the app depends on native audio libraries and speech runtime files. It is easier to debug and more reliable than one-file for this project.

## Files Added For Packaging

- `apps/pc-assistant/voice_assistant_entry.py`
  Runtime bootstrap entrypoint for both source runs and EXE runs.

- `apps/pc-assistant/app_runtime.py`
  Resolves app paths safely in both normal Python mode and PyInstaller frozen mode.

- `apps/pc-assistant/.env.desktop.example`
  Desktop-specific runtime template that is safe to ship with the EXE.

- `apps/pc-assistant/voice_assistant.spec`
  PyInstaller spec for the desktop client.

- `tools/build_pc_assistant_exe.ps1`
  Repeatable build script that creates a dedicated venv, installs packaging dependencies, runs a smoke import, and builds the EXE.

- `build-pc-assistant-exe.bat`
  Simple Windows launcher for the PowerShell build script.

## Why The Old Direct Script Was Not Enough

Running `voice_assistant.py` directly works during development, but packaging needs extra runtime handling:

- bundled resource paths are different inside PyInstaller
- writable data should not be stored inside the bundle archive
- `.env`, `logs`, and `data` need stable locations next to the EXE
- database bootstrap must happen automatically

That is why `voice_assistant_entry.py` exists.

## Build Command

From the repo root:

```powershell
.\build-pc-assistant-exe.bat
```

If you explicitly want to copy the repo root `.env` into the built app:

```powershell
.\build-pc-assistant-exe.bat -CopySourceEnv
```

## Build Script Flow

The PowerShell build script does this:

1. creates `.venv-pc-assistant-build`
2. installs PyInstaller and required desktop runtime packages
3. runs an import smoke test for `config` and `voice_assistant`
4. builds the EXE with `voice_assistant.spec`
5. creates `dist/ARIADesktopAssistant/.env` when missing

## Runtime Layout After Build

Inside the built folder:

- `ARIADesktopAssistant.exe`
- `.env`
- `.env.desktop.example`
- `data/`
- `logs/`

The EXE writes user-local runtime files inside the build folder by default. That makes it easy to move, test, and inspect without touching repo source files.

## What Still Depends On The User Environment

- a working microphone and speaker
- desktop audio device permissions
- optional first-run speech model download
- FastAPI server availability if you use remote-server mode

## Recommended Distribution Shape

For now, the best distribution format is:

1. build the one-folder output
2. zip the whole `ARIADesktopAssistant` directory
3. send the zip or upload it
4. tell the user to keep the folder structure intact when extracting

Do not send only the `.exe` file by itself. The supporting runtime files next to it are part of the app.
