# -*- coding: utf-8 -*-
"""独立版打包入口（PyInstaller 的入口脚本）：一个 exe 里同时起 Bot 和网页。

**文件作用**
WeChatButler.spec 里的 `Analysis(['app_entry.py'])` 就是指向这里。
它跟「源码运行」的唯一区别是**工作目录怎么定**：
  源码运行 → 用本文件所在目录；
  打包运行（sys.frozen）→ 用 **exe 所在目录**，因为 exe 会被装到用户目录，
  数据/配置/记忆都必须跟着 exe 走，才能保证安装目录可写、卸载可清。

**跑起来做了什么**
  1. 切工作目录到 HERE；
  2. 设两个环境变量：WECHATAUTO_RHYTHM=off（关掉底层拟人节奏，避免和本项目的节奏打架）、
     PYTHONUTF8=1（中文路径与日志不乱码）；
  3. 读同目录的 butler_config.json；
  4. build_engine(use_mock=False) 装配真实网关；
  5. engine.start() 开始监听；
  6. webui.serve(..., host="127.0.0.1", port=BUTLER_PORT 或 8123, open_browser=True)
     起本地网页并自动开浏览器；finally 里 engine.stop() 保证退出时干净收尾。

**自检开关**
  设 BUTLER_DRYRUN=1 时，只逐项 import 依赖并打印 OK/FAIL 后退出（不连微信），
  用于验证打包产物有没有漏带模块。检查项：wechatauto / openai / cv2 / numpy /
  PIL / comtypes / uiautomation / pyautogui / winrt。

**与谁配合**
  butler.main.build_engine 提供装配；butler.webui 提供面板；
  WeChatButler.spec + install_standalone.iss 是它在打包链路里的上下游。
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