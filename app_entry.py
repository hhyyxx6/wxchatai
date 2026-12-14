# -*- coding: utf-8 -*-
"""独立版打包入口：启动 Bot + 网页（等价 run_all），供 PyInstaller 打包。

打包后（frozen）以 exe 所在目录为工作目录；数据/配置/记忆都在该目录下（安装到用户目录可写）。
支持 BUTLER_DRYRUN=1：只做依赖导入自检并退出。
"""
import os
import sys

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
os.environ.setdefault("WECHATAUTO_RHYTHM", "off")
os.environ.setdefault("PYTHONUTF8", "1")

if os.environ.get("BUTLER_DRYRUN") == "1":
    mods = ["wechatauto", "openai", "cv2", "numpy", "PIL", "comtypes", "uiautomation", "pyautogui", "winrt"]
    out = []
    for m in mods:
        try:
            __import__(m)
            out.append(m + ":OK")
        except Exception as e:
            out.append(m + ":FAIL(" + type(e).__name__ + ")")
    print("[dry-run] " + " | ".join(out))
    sys.exit(0)

from butler.config import load_config  # noqa: E402
from butler.main import build_engine  # noqa: E402
from butler import webui  # noqa: E402


def main():
    config_path = os.path.join(HERE, "butler_config.json")
    cfg = load_config(config_path)
    engine, gw, storage = build_engine(cfg, use_mock=False)
    engine.start()
    port = int(os.environ.get("BUTLER_PORT", "8123"))
    try:
        webui.serve(engine, config_path, host="127.0.0.1", port=port, open_browser=True)
    finally:
        engine.stop()


if __name__ == "__main__":
    main()