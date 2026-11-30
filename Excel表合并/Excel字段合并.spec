# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['app', 'app.main', 'app.ui.window', 'app.engine.merge', 'openpyxl', 'pandas']
hiddenimports += collect_submodules('openpyxl')


a = Analysis(
    ['run.py'],
    pathex=['.'],
    binaries=[],
    datas=[('app/assets/app.ico', 'assets'), ('app/assets/logo.png', 'assets'), ('app/assets/logo-256.png', 'assets')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'pytest', 'tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Excel字段合并',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app/assets/app.ico'],
)
