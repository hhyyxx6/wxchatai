# -*- coding: utf-8 -*-
"""喵管家 一键启动器（打包为 exe 用）。

行为：
- 切到程序所在目录（exe 与项目文件放在一起）；
- 若 8123 已在监听 → 直接打开网页并退出（避免重复启动）；
- 否则用项目内 `.venv\\Scripts\\python.exe` 运行 `scripts/run_all.py`（Bot + 网页），并自动开浏览器。
"""
import os
import socket
import subprocess
import sys
import time

# exe 所在目录（打包后 sys.executable 指向 exe；源码运行时用本文件目录）
APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
os.chdir(APP_DIR)

PORT = 8123
URL = "http://127.0.0.1:%d/" % PORT
runner = os.path.join(APP_DIR, "scripts", "run_all.py")
config = os.path.join(APP_DIR, "butler_config.json")

venv_py = os.path.join(APP_DIR, ".venv", "Scripts", "python.exe")


def port_open(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def main():
    print("=" * 50)
    print("            喵管家  一键启动")
    print("=" * 50)
    print("目录 :", APP_DIR)

    if os.path.exists(venv_py):
        py = venv_py
    elif getattr(sys, "frozen", False):
        print("未找到内置运行环境 .venv，请重新安装本软件（或把程序放回软件目录）。")
        input("按回车退出...")
        return 1
    else:
        py = sys.executable
    print("Python:", py)

    if os.environ.get("BUTLER_DRYRUN") == "1":
        print("[dry-run] runner=", os.path.exists(runner), " config=", os.path.exists(config),
              " venv=", os.path.exists(venv_py))
        return 0

    if not os.path.exists(runner):
        print("找不到 scripts/run_all.py。请把本程序放在管家项目目录里运行。")
        input("按回车退出...")
        return 1

    if port_open(PORT):
        import webbrowser
        print("检测到管家已在运行，正在打开网页：", URL)
        webbrowser.open(URL)
        time.sleep(2)
        return 0

    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("WECHATAUTO_RHYTHM", "off")
    cmd = [py, runner, "--config", config, "--port", str(PORT)]
    print("启动命令：", " ".join(cmd))
    print("（关闭此窗口即停止管家；按 Ctrl+C 也可停止）")
    print("-" * 50)
    try:
        return subprocess.call(cmd, cwd=APP_DIR, env=env)
    except KeyboardInterrupt:
        return 0
    except Exception as e:
        print("启动失败：", e)
        input("按回车退出...")
        return 1


if __name__ == "__main__":
    sys.exit(main())