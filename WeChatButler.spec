# -*- mode: python ; coding: utf-8 -*-
# ============================================================================
#  WeChatButler.spec —— PyInstaller 打包配置（onedir，产出 build/dist 供 Inno Setup 再打包）
#
#  文件作用：告诉 PyInstaller「从 app_entry.py 出发，把哪些东西一起塞进产物」。
#            没有这个文件，打出来的 exe 一启动就会缺模块——因为微信驱动链大量用
#            运行时动态导入，静态分析扫不到。
#
#  三个列表的意思：
#    datas          要拷进产物的数据文件。这里只放 butler_config.example.json（示例配置，
#                   不含密钥）到根目录。真实配置绝不打包，见 install.iss 改用 package 配置。
#    binaries       非 Python 的二进制依赖（由 collect_all 自动收集）
#    hiddenimports  静态分析看不见、必须显式声明的模块
#
#  为什么要对这几个包用 collect_all：
#    wechatauto / uiautomation / comtypes / pyautogui / winrt / cv2 都是「运行时按名字
#    动态加载」的包（winrt 更是按模块名动态生成），PyInstaller 的静态扫描找不到，
#    必须整包收集（代码 + 数据 + 二级依赖），否则 exe 里会缺 uiautomation 的 manifest
#    或 winrt 的 .pyd，表现为启动即崩。
#
#  产物用在哪：install_standalone.iss 把 onedir 产物打成安装包；开发期通常用
#             install.iss 直接打包源码 + .venv。
# ============================================================================
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

# 只打包示例配置（不含真实 api_key），避免密钥随产物外泄
datas = [('butler_config.example.json', '.')]
binaries = []
hiddenimports = []
hiddenimports += collect_submodules('winrt')
hiddenimports += collect_submodules('comtypes')
tmp_ret = collect_all('wechatauto')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('uiautomation')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('comtypes')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pyautogui')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('winrt')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('cv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['app_entry.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    [],
    exclude_binaries=True,
    name='WeChatButler',
    icon='app.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='WeChatButler',
)
