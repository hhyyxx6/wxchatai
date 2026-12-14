# -*- coding: utf-8 -*-
"""真实微信冒烟测试：连接 → 注册监听 → 向测试会话发送一条消息，验证收发链路。

只向"自己"发一条可忽略的测试消息，可用于确认 wechatauto 收发在本机可用。
用法（需已 setup_env 建好 .venv，且微信已登录）：
    .venv\\Scripts\\python.exe scripts\\live_smoke.py --config butler_config.json --to 自己
"""
from __future__ import annotations

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ.setdefault("WECHATAUTO_RHYTHM", "off")

from butler.config import load_config  # noqa: E402
from butler.main import build_engine  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=os.path.join(ROOT, "butler_config.json"))
    parser.add_argument("--to", default="自己", help="测试发送目标（微信昵称）")
    parser.add_argument("--no-send", action="store_true", help="只连接与监听，不发送")
    parser.add_argument("--e2e", action="store_true", help="注入一条消息验证 接收->决策->真实回复 全链路")
    args = parser.parse_args()

    cfg = load_config(args.config)
    print("[smoke] 构建真实引擎 ...")
    engine, gw, storage = build_engine(cfg, use_mock=False)

    print("[smoke] 连接微信并注册监听 ...")
    engine.start()
    print(f"[smoke] NICK={gw.nickname!r}")
    print(f"[smoke] WATCH_COUNT={len(engine.watched_names())}")

    if not args.no_send:
        text = f"[管家联调] {time.strftime('%H:%M:%S')} 收到请忽略"
        ok = gw.send_text(text, args.to)
        print(f"[smoke] SEND_OK={ok}")

    if args.e2e:
        from butler.models import IncomingMessage, Role

        storage.upsert_person("测试对象", Role.NORMAL, "联调测试")
        orig_send = gw.send_text
        sent_calls = []

        def _rec(text, who):
            ok = orig_send(text, who)
            sent_calls.append((who, ok))
            return ok

        gw.send_text = _rec
        try:
            print("[smoke] E2E: inject normal msg -> agent reply (real send)")
            engine.handle_incoming(
                IncomingMessage(chat_name=args.to, sender="测试对象", content="你好，在吗？")
            )
            time.sleep(2)
        finally:
            gw.send_text = orig_send
            storage.remove_person("测试对象")
        all_ok = bool(sent_calls) and all(o for _, o in sent_calls)
        print(f"[smoke] E2E_SEND_COUNT={len(sent_calls)} E2E_ALL_OK={all_ok}")

    print("[smoke] 监听运行中，等待 5 秒（期间可让对方给机器人发消息观察是否触发）...")
    time.sleep(5)
    engine.stop()
    print("[smoke] 完成。说明：真实'收到他人消息'需另一账号发消息给机器人触发回调。")


if __name__ == "__main__":
    main()
