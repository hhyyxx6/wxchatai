# -*- coding: utf-8 -*-
"""一体化启动（**日常推荐就用这个**）：Bot 实时收发 + 本地网页控制台，同一进程共享一个微信连接。

**文件作用**
四个启动脚本里最完整的一个，也是 `启动管家.bat` 和打包版 launcher 最终拉起的那个。

**为什么要"同一进程"**
wechatauto 基于 UIA，对线程和窗口有独占性。如果 Bot 一个进程、网页一个进程，
两边都要连微信 → 双开驱动、互相抢聊天窗口，表现为消息漏收或乱回。
放同一进程里共用一个网关，网页点"回复"和后台自动回复走的是同一条连接。

**做三件事**
  1. 读配置、build_engine 装真实网关并 engine.start()；
  2. 起 webui.serve(host=127.0.0.1, port=--port, open_browser=True)；
  3. 捕获 Ctrl+C，先停引擎再关服务，保证 JSON 落盘完整、微信连接正常断开。

**用法**
    .venv\\Scripts\\python.exe scripts\\run_all.py --config butler_config.json --port 8123
    启动后浏览器打开 http://127.0.0.1:8123 管理名单/设置，Bot 同时在后台收发。

**与谁配合**
  butler.main.build_engine + butler.webui；被 启动管家.bat 和 launcher.py 调用。
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ.setdefault("WECHATAUTO_RHYTHM", "off")

from butler.config import load_config  # noqa: E402
from butler.main import build_engine  # noqa: E402
from butler import webui  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(ROOT, "butler_config.json"))
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-bot", action="store_true", help="只开网页，不启动收发监听")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args()

    cfg = load_config(args.config)
    print("[run_all] 构建引擎 ...")
    engine, gw, storage = build_engine(cfg, use_mock=False)

    if args.no_bot:
        print("[run_all] 仅连接微信（不启动监听）...")
        gw.connect()
    else:
        print("[run_all] 启动 Bot（连接+监听）...")
        engine.start()
    print(f"[run_all] 机器人昵称={gw.nickname!r}")

    try:
        webui.serve(engine, os.path.abspath(args.config), host=args.host,
                    port=args.port, open_browser=not args.no_open)
    finally:
        engine.stop()


if __name__ == "__main__":
    main()
