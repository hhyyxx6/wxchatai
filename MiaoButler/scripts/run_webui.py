# -*- coding: utf-8 -*-
"""仅启动本地网页控制台（连接微信用于读取通讯录，但不启动消息监听）。

适合：只调整名单/设置，暂不跑收发。若 Bot 已在运行，请改用 scripts/run_all.py（避免双开微信驱动）。
用法：
    .venv\\Scripts\\python.exe scripts\\run_webui.py --config butler_config.json --port 8123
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
