# -*- coding: utf-8 -*-
"""只启动本地网页控制台（**不开消息监听**）：适合先调名单、暂不跑收发。

**文件作用**
新装好、名单还没配的时候用。它连微信只为了**读通讯录**（列会话、搜联系人），
不注册消息回调，所以不会替你回任何人。

**⚠ 官方提醒：别和 run_all.py 同时开**
网页本身没问题，问题是两边都会连微信驱动。Bot 已在跑时请直接用 run_all.py 的网页
（同一个 8123），不要另起本脚本，否则 UIA 双开会抢窗口、漏消息。

**用法**
    .venv\\Scripts\\python.exe scripts\\run_webui.py --config butler_config.json --port 8123

**与谁配合**
  butler.webui.serve；与 run_all.py 共用同一套网页界面，只是不挂 engine.start()。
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
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--no-connect", action="store_true", help="不连接微信（通讯录将为空，可手工添加）")
    args = ap.parse_args()

    cfg = load_config(args.config)
    engine, gw, storage = build_engine(cfg, use_mock=False)
    if not args.no_connect:
        print("[run_webui] 连接微信（读取通讯录用）...")
        try:
            gw.connect()
            print(f"[run_webui] 昵称={gw.nickname!r}")
        except Exception as e:
            print(f"[run_webui] 连接失败（仍可手工添加）：{e}")

    try:
        webui.serve(engine, os.path.abspath(args.config), host=args.host,
                    port=args.port, open_browser=not args.no_open)
    finally:
        engine.stop()


if __name__ == "__main__":
    main()
