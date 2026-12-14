# -*- coding: utf-8 -*-
"""真实运行启动器：复用 wxchatai-master 的 DeepSeek 配置并启动管家。

它会：
  1. 从 wxchatai-master/config.py 读取 DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / MODEL
     （不打印密钥）写入当前进程环境变量；
  2. 调用 butler.main 以真实网关（WechatautoGateway）启动。

用法（在 wxchat 目录、且已用 scripts/setup_env.ps1 建好 .venv）：
    .venv\\Scripts\\python.exe scripts\\run_real.py --config butler_config.json
"""
from __future__ import annotations

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MASTER_DIR = os.environ.get("WXCHATAI_MASTER_DIR", "")


def load_master_llm_env():
    if not MASTER_DIR:
        return
    master_cfg = os.path.join(MASTER_DIR, "config.py")
    if not os.path.exists(master_cfg):
        print(f"[run_real] 未找到 master 配置：{master_cfg}，将依赖 butler_config.json 或环境变量")
        return
    try:
        spec = importlib.util.spec_from_file_location("master_config", master_cfg)
        mc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mc)
        os.environ.setdefault("DEEPSEEK_API_KEY", getattr(mc, "DEEPSEEK_API_KEY", "") or "")
        os.environ.setdefault("DEEPSEEK_BASE_URL", getattr(mc, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
        os.environ.setdefault("MODEL", getattr(mc, "MODEL", "deepseek-flash"))
        print("[run_real] 已复用 wxchatai-master 的 DeepSeek 配置（密钥不显示）")
    except Exception as e:
        print(f"[run_real] 读取 master 配置失败: {e}")


def main():
    sys.path.insert(0, ROOT)
    load_master_llm_env()

    # 延迟导入，确保环境变量已就绪
    from butler.main import main as butler_main

    argv = ["--config", os.path.join(ROOT, "butler_config.json")]
    # 透传用户传参（覆盖默认 config 等）
    if len(sys.argv) > 1:
        argv = sys.argv[1:]
    return butler_main(argv)


if __name__ == "__main__":
    sys.exit(main())
