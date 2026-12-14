# -*- coding: utf-8 -*-
"""喵管家 一键启动器（打包成 exe 给非技术用户双击用）。

**文件作用**
源码版有 `启动管家.bat` / `Run_Butler.bat` 可用，但小白用户看不懂命令行窗口。
这个脚本被 PyInstaller 打成 exe 后，双击即可：不需要懂 Python，不需要手动开网页。

**行为顺序**（每一步都在防一种常见翻车）
  1. 切到程序所在目录（打包后取 exe 目录，源码运行取本文件目录）；
  2. 选解释器：优先用随包发的 `.venv\\Scripts\\python.exe`；
     找不到且是 frozen 状态 → 直接提示"请重新安装"，而不是崩一个看不懂的错；
  3. 端口探测：8123 已在监听 = 管家已经在跑，就**只打开网页后退出**，
     避免第二个进程再驱动一次微信（UIA 双开会互相抢窗口）；
  4. 否则用该解释器跑 `scripts/run_all.py --config butler_config.json --port 8123`，
     并把 PYTHONUTF8 / PYTHONIOENCODING / WECHATAUTO_RHYTHM 设好再传下去；
  5. 关闭窗口或 Ctrl+C 即停。

**自检开关**
  BUTLER_DRYRUN=1 时只打印 runner/config/venv 三个路径是否存在，然后返回 0。

**和 Run_Butler.bat 的区别**
  Run_Butler.bat 走 run_real.py（只跑 Bot，复用 master 的 DeepSeek 配置，面向开发者）；
  本文件走 run_all.py（Bot + 网页一起，面向最终用户）。

**与谁配合**
  scripts/run_all.py 是它真正拉起的进程；install_standalone.iss 负责把它装成开始菜单项。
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