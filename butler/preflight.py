# -*- coding: utf-8 -*-
"""真实运行前的自检（preflight）：一次性把「跑不起来」的原因指出来。

**文件作用**
真机联调最费时的不是写代码，是搞不清卡在哪一步：微信没登、依赖没装、
UIA 权限不够、模型 key 没填……本模块按顺序逐项探测并打印明确结论，
避免用户对着一个空控制台猜。

**检查项**
  1. Python 版本（3.11 为佳）
  2. 依赖能否导入：wechatauto / openai / psutil 等
  3. 微信客户端是否在运行（进程 + 主窗口存在）
  4. 能否连接微信、读到机器人昵称（WeChat().nickname）
  5. 名单中的会话能否逐个打开（--probe-chats 才做，会真的点开聊天窗口）
  6. 大模型是否可用（--llm-ping 才做，会真的发一次请求消耗额度）

**为什么后两项要开关控制**
它们有副作用：会弹窗、会花钱。默认只做无副作用的检查，用户显式要求时才深探。

**用法**
    python -m butler.preflight --config butler_config.json
    python -m butler.preflight --config butler_config.json --probe-chats
    python -m butler.preflight --config butler_config.json --llm-ping
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys

from .config import load_config


def _ok(cond):
    return "✅" if cond else "❌"


def check_python():
    v = sys.version_info
    good = (3, 9) <= (v.major, v.minor) < (3, 14)
    tip = "" if good else "（wxautox4/wechatauto 仅支持 3.9-3.13，请用 3.11 运行）"
    return good, f"Python {v.major}.{v.minor}.{v.micro} {tip}"


def has_module(name):
    return importlib.util.find_spec(name) is not None


def check_deps():
    deps = ["wechatauto", "openai", "psutil"]
    result = {d: has_module(d) for d in deps}
    missing = [d for d, ok in result.items() if not ok]
    detail = "已安装" if not missing else f"缺失: {', '.join(missing)}（请先运行 scripts/setup_env.ps1）"
    return result, detail


def check_wechat_process():
    try:
        import psutil
    except Exception:
        return None, "psutil 未安装，跳过进程检查"
    names = []
    for p in psutil.process_iter(["name", "pid"]):
        try:
            n = (p.info.get("name") or "")
            if n.lower() in ("wechat.exe", "weixin.exe"):
                names.append(f"{n}({p.info['pid']})")
        except Exception:
            continue
    return bool(names), (f"发现微信进程: {', '.join(names)}" if names else "未发现微信进程（请先登录电脑微信）")


def check_wechat_connect():
    """尝试连接微信并读取昵称。返回 (ok, nickname, detail)。"""
    try:
        from wechatauto import WeChat
    except Exception as e:
        return False, "", f"无法导入 wechatauto: {e}"
    try:
        wx = WeChat()
        nickname = getattr(wx, "nickname", "") or ""
        return bool(nickname), nickname, (f"连接成功，机器人昵称: {nickname}" if nickname else "已连接但未读到昵称")
    except Exception as e:
        return False, "", f"连接微信失败: {e}"


def probe_chats(names, wx=None):
    """尝试逐个打开会话（ChatWith）以验证名单可用。"""
    if wx is None:
        try:
            from wechatauto import WeChat
            wx = WeChat()
        except Exception as e:
            return [(n, False, f"未连接微信: {e}") for n in names]
    out = []
    for n in names:
        try:
            wx.ChatWith(n)
            out.append((n, True, "可打开"))
        except Exception as e:
            out.append((n, False, f"打不开: {e}"))
    return out


def llm_ping(config):
    from .llm import LLMClient

    cfg = config.llm or {}
    api_key = cfg.get("api_key") or os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        return False, "未提供 API Key（config.llm.api_key 或环境变量 DEEPSEEK_API_KEY）"
    client = LLMClient(
        api_key=api_key,
        base_url=cfg.get("base_url") or os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        model=cfg.get("model") or os.environ.get("MODEL", "deepseek-flash"),
        max_tokens=16,
    )
    text = client.chat([{"role": "user", "content": "只回复两个字：正常"}])
    return bool(text), f"模型返回: {text!r}" if text else "模型无响应（检查 Key/网络/base_url）"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="喵管家真实联调自检")
    parser.add_argument("--config", default="butler_config.json")
    parser.add_argument("--probe-chats", action="store_true", help="逐个尝试打开监听会话")
    parser.add_argument("--llm-ping", action="store_true", help="真实调用一次大模型探活")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    watch = list(config.owners) + [p.get("name") for p in config.initial_people if p.get("name")]

    print("=" * 60)
    print("喵管家 · 真实联调自检")
    print("=" * 60)

    ok_py, d_py = check_python()
    print(f"{_ok(ok_py)} [Python]   {d_py}")

    deps, d_deps = check_deps()
    print(f"{_ok(not [d for d, o in deps.items() if not o])} [依赖]     {d_deps}")

    ok_proc, d_proc = check_wechat_process()
    print(f"{_ok(ok_proc) if ok_proc is not None else '➖'} [微信进程] {d_proc}")

    ok_conn, nick, d_conn = check_wechat_connect()
    print(f"{_ok(ok_conn)} [微信连接] {d_conn}")

    print(f"➖ [监听名单] {watch}")

    if args.probe_chats and ok_conn:
        try:
            from wechatauto import WeChat
            wx = WeChat()
        except Exception:
            wx = None
        print("- 逐个探测会话可打开性：")
        for name, ok, detail in probe_chats(watch, wx):
            print(f"  {_ok(ok)} {name}: {detail}")

    if args.llm_ping:
        ok_llm, d_llm = llm_ping(config)
        print(f"{_ok(ok_llm)} [大模型] {d_llm}")

    print("-" * 60)
    ready = ok_py and not [d for d, o in deps.items() if not o] and ok_conn
    print("结论：", "✅ 具备真实运行条件，可执行 scripts/run_real.py" if ready
          else "⚠️ 尚有未通过项，请按上面提示处理后重试")
    print("=" * 60)
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
