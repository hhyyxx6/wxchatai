# 喵管家（Miao Butler）

> 一个**本地运行**的微信「管家机器人」：替你盯消息、拟人回复，重要事项再转达本人，并带一个现代化可视化控制台。

支持 Windows + 微信 4.x（需本机已登录）。不依赖任何云端服务，数据全部保存在本地。

## 功能特性

- **监听收发**：监听指定联系人或群，读取历史用于学习语气、记忆上下文。
- **拟人回复**：分气泡、打字节奏、按概率不回，去 AI 腔（内置多种人格预设，可自定义）。
- **智能决策**：由大模型判断消息「严重度」，仅**严重 / 需本人处理**时转发给主人，其余正常回复。
- **记忆系统**：每个用户与机器人**私聊隔离**、互不可见；管理员可统一查看 / 检索 / 清理。
- **本地控制台**：名单、通讯录、机器人设置、记忆管理、大模型、实时日志、人格设定，一页切换。
- **多模型**：兼容 OpenAI 接口（如 DeepSeek），也支持接入第三方反代 / 本地网关。

## 目录结构

```
butler/               核心逻辑（网关、引擎、决策、记忆、人格、WebUI 等）
scripts/              启动脚本（run_all / run_webui / run_real / setup_env）
tests/                单元测试（unittest）
app_entry.py          打包入口（WebUI + Bot 同进程）
launcher.py           一键启动器（打包用）
WeChatButler.spec     PyInstaller 打包配置
install_standalone.iss Inno Setup 安装包脚本
butler_config.example.json  配置模板
requirements.txt      依赖
```

## 环境要求

- Windows（微信 4.x，主窗口保持可见、已登录）
- Python 3.11+

## 快速开始

1. 复制配置模板并填写大模型信息：

   ```bat
   copy butler_config.example.json butler_config.json
   ```

   编辑 `butler_config.json` 中的 `llm.api_key` / `llm.base_url` / `llm.model`（也可启动后在网页「大模型」里填写）。

2. 安装依赖：

   ```bat
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. 启动（管理员启动）（Bot + 网页同进程，自动打开浏览器）：

   ```bat
   .venv\Scripts\python.exe scripts\run_all.py --config butler_config.json
   ```

   打开 <http://127.0.0.1:8123/>

   其它启动方式：
   - 仅网页（不连微信）：`.venv\Scripts\python.exe scripts\run_webui.py --no-connect`
   - 本地演示（Mock，不连微信/不联网）：`.venv\Scripts\python.exe -m butler.main --config butler_config.json --mock --demo`
   - 自检：`.venv\Scripts\python.exe -m unittest discover -s tests`

## 打包（可选）

- 独立运行目录（PyInstaller onedir）：

  ```bat
  python -m PyInstaller --noconfirm --clean WeChatButler.spec
  ```

  产物在 `dist\WeChatButler\`，内含 Python 与依赖，可在无 Python 的机器运行。

- 安装包（Inno Setup）：用 ISCC 编译 `install_standalone.iss`。

## 配置说明（`butler_config.json` 主要字段）

| 字段 | 说明 |
| --- | --- |
| `owners` | 主人号（最高权限）列表 |
| `initial_people` | 初始名单：`{name, role, remark}`，role 为 `normal`/`admin` |
| `decision_mode` | `llm`（AI 判严重度，推荐）/`hybrid`/`rule` |
| `context_turns` | 短时记忆保留轮数 |
| `memory_log_threshold` | 累计多少条触发一次长期记忆总结 |
| `llm.*` | 模型 `base_url`/`model`/`api_key`/`temperature`/`max_tokens` |
| `seed_settings` | 自动回复/转发、安静时段、气泡长度等默认设置 |

> 也可通过环境变量 `WXCHATAI_MASTER_DIR` 指向另一个项目以复用其模型配置（可选，默认不启用）。

## 隐私与安全

本仓库**不包含**任何真实聊天记录、记忆、人设契约、密钥或个人信息：

- `butler_data/`、`memory/`、`wechatauto_logs/`、`*.log` 等本地运行数据已在 `.gitignore` 中忽略；
- `butler_config.json`（含真实 `api_key`）不纳入版本控制，仅提供 `butler_config.example.json` 模板；
- 首次运行会在本地生成数据目录，请勿提交。

请勿把包含真实密钥或个人数据的配置、日志、数据库提交到任何公开仓库。

## 许可

本项目基于 [MIT License](LICENSE) 开源。
