# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['file_search_tool.py'],
    pathex=[],
    binaries=[],
    datas=[('image1.ico', '.')],
    hiddenimports=['PyQt5.sip'],
    hookspath=[],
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
    a.binaries,
    a.datas,
    [],
    name='文件管理搜索工具',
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
    icon=r'j:\ZZ1-个人资料\Python_DM\Python_m1\文件管理搜索\image1.ico',
)
