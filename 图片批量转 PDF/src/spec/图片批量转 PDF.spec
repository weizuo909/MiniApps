# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\src\\zt_practice_workbench\\assets\\toolbox_icons\\images_to_pdf.png', 'assets'), ('C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\src\\product.json', '.'), ('C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\src\\zt_practice_workbench\\core\\image_orientation_worker.py', 'zt_practice_workbench/core')]
binaries = []
hiddenimports = []
tmp_ret = collect_all('customtkinter')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('tkinterdnd2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\src\\main.py'],
    pathex=['C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\src'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6', 'paddle', 'paddleocr', 'paddlex', 'pandas', 'scipy', 'torch', 'tensorflow', 'matplotlib', 'pytest', 'IPython', 'cv2'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='图片批量转 PDF',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:\\Users\\weizuo\\AppData\\Roaming\\ZhonghanTiandao\\PracticeWorkbench\\MiniApps\\图片批量转 PDF\\图片批量转 PDF.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='图片批量转 PDF',
)
