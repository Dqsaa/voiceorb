# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for VoiceOrb. Build with:  .\scripts\build.ps1
# (or directly: python -m PyInstaller VoiceOrb.spec --noconfirm --clean)
from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

# faster-whisper ships a data file (the voice-activity model) and ctranslate2 ships DLLs.
datas, binaries, hiddenimports = collect_all('faster_whisper')
binaries += collect_dynamic_libs('ctranslate2')
# Modules loaded by name at runtime, which PyInstaller can't see by reading imports.
hiddenimports += [
    'pynput.keyboard._win32', 'pynput.mouse._win32']

a = Analysis(
    ['voice_orb/main.py'],
    pathex=[SPECPATH],  # project root, so "import voice_orb" resolves
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='VoiceOrb',
    console=False,  # no terminal window
    icon=['assets/orb.ico'],
)
coll = COLLECT(exe, a.binaries, a.datas, name='VoiceOrb')
