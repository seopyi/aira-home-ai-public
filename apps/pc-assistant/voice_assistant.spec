# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all


pc_dir = Path(SPECPATH).resolve()
repo_root = pc_dir.parents[1]
hooks_dir = pc_dir / "pyinstaller-hooks"
entry_script = pc_dir / "voice_assistant_entry.py"

datas = [
    (str(repo_root / "aria_core" / "db" / "schema.sql"), "db"),
    (str(pc_dir / ".env.example"), "."),
    (str(pc_dir / ".env.desktop.example"), "."),
]
binaries = []
hiddenimports = []

for package_name in [
    "openai",
    "numpy",
    "sounddevice",
    "soundfile",
    "webrtcvad",
    "edge_tts",
    "pyttsx3",
    "faster_whisper",
    "ctranslate2",
    "av",
    "tokenizers",
    "requests",
]:
    try:
        pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(package_name)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hiddenimports
    except Exception:
        pass


a = Analysis(
    [str(entry_script)],
    pathex=[str(repo_root), str(pc_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(hooks_dir)],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ARIADesktopAssistant",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ARIADesktopAssistant",
)
