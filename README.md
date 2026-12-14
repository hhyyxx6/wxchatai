# 喵管家（Miao Butler / WeChatButler）

> 一个**纯本地运行**的微信「管家机器人」：替你盯着指定联系人，用大模型拟人回复，只把真正重要的事转达给你本人，并附带一个本地网页控制台。

面向 Windows + 微信 4.x（本机已登录）。不经过任何自建云服务，配置、名单、记忆、归档全部落在本机磁盘。

---

## 它解决什么问题

常见「AI 陪聊机器人」是*替你去聊*；喵管家是*替你看着*：

- 你有多个号 / 多台设备，想让一个号帮你看守若干重要联系人；
- 你想随时知道他们发了什么，而不是让机器人乱聊；
- 你希望重要的事（钱、合同、隐私、紧急求助）**只有严重到需要本人拍板时才转发**，其余正常闲聊就由管家应付；
- 不同的人要不同说话风格，且**彼此的记忆必须隔离**。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 监听收发 | 按会话注册微信回调；跳过自己发的消息，过滤系统/时间消息；单条异常不中断监听 |
| 拟人回复 | 按语义拆气泡、按字数算打字延迟、8% 概率故意不回、去 AI 腔词表、去句末句号 |
| 智能决策 | 大模型输出 `{"severity":0-5,"action":...}`；**severity < 3 一律不许转发**，再叠加能力开关 |
| 记忆隔离 | 每人三份文件：滚动上下文 / 待总结日志 / 长期记忆片段；容量按 `0.6×重要度 − 0.4×小时数` 淘汰 |
| 历史学习 | 读最近 30 天本地聊天记录，均匀抽样后分块摘要，生成「过往聊天要点」与「你们的聊天语气」 |
| 分级权限 | 主人 > 管理 > 普通 > 陌生人；改角色与改转发目标**仅主人**可用 |
| 本地控制台 | 名单 / 通讯录 / 机器人设置 / 记忆管理 / 大模型 / 实时日志 / 人格设定，单页切换 |
| 多模型 | 兼容 OpenAI 接口（DeepSeek、第三方反代、本地网关），可在网页里填、探测、测试 |

## 文件职责地图

每个文件顶部都有一段 docstring / 注释说明「它为什么存在、和谁配合」。
下表是同样的信息压成一张图，按**调用层次从下往上**排。

### 核心包 `butler/`

| 文件 | 层次 | 作用 |
| --- | --- | --- |
| `models.py` | 基础 | **数据结构的唯一定义处**：`Role` 四级角色、`ROLE_RANK`、`Person`、`IncomingMessage`、`StoredMessage`、`RobotSettings`。改字段名 = 改所有 JSON 格式 |
| `config.py` | 基础 | 启动时从 `butler_config.json` 读的**静态**配置（`EngineConfig`）。与 `RobotSettings` 分工：这个改了要重启，那个改完立即生效 |
| `permissions.py` | 基础 | **权限矩阵**：13 个 `Action` + 各自最低角色；`SET_ROLE` / `SET_TARGET` 仅主人，防止管理员自我加冕 |
| `storage.py` | 基础 | 四个 JSON 的唯一读写入口（roster / settings / archive / personas）。原子写入 + `PermissionError` 重试 + 线程锁 |
| `personas.py` | 基础 | 5 个内置通用人格；`is_builtin_persona()` 是「什么算内置」的**唯一权威**，真人契约人格永远非内置 |
| `gateway.py` | 网关 | 唯一直接驱动微信的模块。`WechatautoGateway` 真实收发 / `MockGateway` 离线测试；UIA 有线程亲和性 |
| `memory.py` | 记忆 | 每人三份文件的两层记忆（滚动上下文 / 待总结日志 / 长期片段），按 `0.6×重要度 − 0.4×小时数` 淘汰 |
| `llm.py` | 智能 | OpenAI 兼容客户端 + `FakeLLM`。`openai` **延迟导入**，空正文自动放大预算重试 |
| `persona.py` | 智能 | 拟人化：去 AI 腔、去句号、拆气泡、打字延迟、概率不回；`compose_system` 拼最终 prompt |
| `decision.py` | 智能 | 回还是转：`rule`/`llm`/`hybrid` 三模式，`REPLY`/`FORWARD`/`BOTH`/`SILENT` 四结果，**severity < 3 禁止转发** |
| `agent.py` | 智能 | `AgentBrain`：唯一同时接触记忆+人格+模型的模块。没模型时退化模板回复，绝不因模型挂了就不回 |
| `commands.py` | 主控 | 微信指令解析 + 判权。15 条指令，越权统一回「没有权限」，异常包装不中断监听 |
| `engine.py` | 主控 | **消息流水线**：角色解析 → 指令 → 归档 → 决策 → 回复/转发；本身不含业务细节 |
| `webui.py` | 入口 | 本地网页控制台，25 个 `/api` 接口。单线程 HTTPServer（保证 UIA 线程亲和）+ 只听 127.0.0.1 + Host/Origin 校验挡 CSRF |
| `preflight.py` | 入口 | 真机自检 6 项。`--probe-chats` / `--llm-ping` 有副作用（弹窗、花钱），默认关 |
| `main.py` | 入口 | 装配线：`build_engine()` 工厂 + CLI（`--mock` / `--demo`） |
| `__init__.py` | — | 公共 API 统一 re-export，外部只需 `from butler import ...` |

### 启动脚本 `scripts/`

| 文件 | 作用 | 什么时候用 |
| --- | --- | --- |
| `run_all.py` | **Bot + 网页同进程**，共用一个微信连接 | 日常推荐，唯一需要记住的一个 |
| `run_webui.py` | 只开网页，连微信仅为读通讯录，不监听消息 | 刚装好、先配名单。**别和 `run_all.py` 同时开**（UIA 双开会抢窗口） |
| `run_real.py` | 从相邻 `wxchatai-master/config.py` 借模型配置（不打印密钥） | 开发期不想把 key 写进配置。部署时借不到，走 `butler_config.json` |
| `live_smoke.py` | 只向「自己」发一条测试消息 | 换机器/改网关后，先确认底层通不通，再开全量监听 |
| `setup_env.ps1` | 建 Python 3.11 venv + 装依赖（阿里云镜像，失败回退官方源） | 新机器第一步 |

### 测试 `tests/`（47 个用例，全离线）

| 文件 | 守什么 |
| --- | --- |
| `test_engine.py` | 骨架：角色分流、权限、指令、归档、免打扰、总开关 |
| `test_intelligent.py` | 智能层：记忆隔离与淘汰、决策四结果 + severity 闸门、去 AI 腔、降级不抛异常 |
| `test_webui.py` | 真起 HTTP 服务打 25 个接口：**空 owners 被拒**、**旧主人降级**、**非本机来源 403**、内置人格不可删 |

### 入口与打包

| 文件 | 作用 |
| --- | --- |
| `启动管家.bat` | 源码版一键启动：找 Python → 建 venv → 装依赖 → 查端口 → 跑 `run_all.py`。面向普通用户 |
| `Run_Butler.bat` | 开发者最小启动：只检查 `.venv` 后跑 `run_real.py`，不装环境、不开网页 |
| `app_entry.py` | PyInstaller 入口。打包后以 **exe 所在目录**为工作目录，保证安装目录可写 |
| `launcher.py` | 打包版一键启动器：端口已在监听就只开网页退出，避免双开微信驱动 |
| `WeChatButler.spec` | PyInstaller onedir 配置，对 6 个动态导入包用 `collect_all` |
| `install.iss` | 装「源码 + `.venv`」，适合会改代码的人 |
| `install_standalone.iss` | 装「PyInstaller 产物」，适合普通用户。两者 `AppId` 不同，可并存 |

### 配置与工程文件

| 文件 | 作用 |
| --- | --- |
| `butler_config.example.json` | 配置模板，完整字段（含 `owner`/`initial_people`/`quiet_*` 等全部示例值），**无密钥** |
| `butler_config.package.json` | 发布用干净配置：`api_key` 空、`owners` 空、名单空。`install.iss` 装的就是它 |
| `butler_config.json` | **本机真实配置，绝不入库**（含 `api_key`、主人号、初始名单）。已在 `.gitignore` |
| `requirements.txt` | 运行依赖及各自用途。**跑测试不需要这些** |
| `.gitignore` | 安全底线：运行数据 / 真实配置 / 用户人设 / 构建产物。只放行 example 与 package 两个模板 |
| `push_github.ps1` | 一键推 GitHub。注意 `gh`/`git` **不读 Windows 系统代理**，脚本会先设 `HTTPS_PROXY` |
| `LICENSE` | MIT |
| `app.ico` | 程序与安装包图标 |

> `prompts/` 与 `fewshot/` 是**可选的用户目录**，默认不存在，放进去才会被读取：
> `prompts/<昵称>.md` 作为该人的额外人设，`fewshot/<昵称>.jsonl` 放 few-shot 样例。
> 两者可能含真实姓名与说话指纹，已在 `.gitignore` 里排除。

## 环境要求

- Windows 10/11，微信 4.x 已登录，主窗口保持可见（底层是 UIA 自动化）
- Python 3.9–3.13，**推荐 3.11**
- 一个 OpenAI 兼容的模型接口（DeepSeek 官方、第三方反代或本地网关均可）

## 快速开始

```bat
:: 1) 建环境并装依赖（会自动找 3.11、建 .venv、装依赖）
scripts\setup_env.ps1

:: 2) 生成配置
copy butler_config.example.json butler_config.json

:: 3) 启动（Bot + 网页同进程，自动开浏览器）
.venv\Scripts\python.exe scripts\run_all.py --config butler_config.json --port 8123
```

打开 <http://127.0.0.1:8123/>，在「大模型」页填写 `base_url` / `model` / `api_key` 并点测试；在「通讯录」页勾选要盯的人加入名单；最后在「机器人设置」里指定**主人号**。

也可以直接双击 `启动管家.bat`：它会自动检测端口 8123，已在运行就只打开浏览器，不会重复拉起第二个微信驱动。

### 其它启动方式

```bat
:: 只开网页，不连微信（先调界面/加人）
.venv\Scripts\python.exe scripts\run_webui.py --no-connect

:: 本地演示：Mock 网关 + 假模型，不连微信不联网
.venv\Scripts\python.exe -m butler.main --config butler_config.json --mock --demo

:: 真机自检（Python/依赖/微信进程/连接/昵称，可选逐个探测会话与模型探活）
.venv\Scripts\python.exe -m butler.preflight --config butler_config.json --probe-chats --llm-ping

:: 单元测试（全离线）
.venv\Scripts\python.exe -m unittest discover -s tests
```

## 配置说明（`butler_config.json`）

| 字段 | 说明 |
| --- | --- |
| `data_dir` | 数据目录（roster / settings / archive / personas 的落盘位置） |
| `owners` | 主人号昵称列表，最高权限；**至少保留一个**，否则没人能改转发目标或调整角色 |
| `initial_people` | 初始名单 `{name, role, remark}`，role 为 `normal` / `admin` |
| `command_prefix` | 微信指令前缀，默认 `/` |
| `decision_mode` | `llm`（推荐）/ `hybrid` / `rule` |
| `context_turns` | 拼进模型的最近对话轮数（默认 12） |
| `memory_log_threshold` | 累计多少条触发一次长期记忆总结（默认 40） |
| `persona_dir` / `memory_dir` / `fewshot_dir` | 人设目录 / 记忆目录 / few-shot 目录（后两者可留空） |
| `llm.*` | `base_url` / `model` / `api_key` / `temperature` / `max_tokens` |
| `seed_settings` | 首次运行写入的默认机器人设置（见下） |

`seed_settings` 只在 `settings.json` **不存在**时生效，之后以网页上的修改为准：

- `auto_reply` / `auto_forward` / `bot_enabled`：三个开关
- `forward_targets`：转发目标（主人其他号）
- `quiet_start` / `quiet_end`：免打扰时段；`start == end` 表示**不静音**
- `bubble_max_chars` / `max_bubbles`：单气泡字数与一次最多几条
- `reply_skip_prob`：故意不回复的概率
- `avg_typing_speed` / `rand_typing_min` / `rand_typing_max`：打字节奏
- `persona_memory_max_chars`：拼进 system prompt 的长期记忆上限

## 微信指令

指令只对主人 / 管理生效；普通联系人的消息一律走「归档 + 自动处理」，不会被当成指令。

```
/help  /status  /list  /ping
/view <昵称> [条数]          查看该人最近消息
/reply <昵称> <内容>          以机器人身份回复
/forward <昵称> [条数]        把该人最近消息转发到主人其他号
/autoreply on|off            自动回复开关
/autoforward on|off          自动转发开关
/target add|del <账号>|list   维护转发目标（仅主人）
/set <键> <值>                改 reply_template / forward_header / quiet_start / quiet_end
/add <昵称> [normal|admin]    添加指定人（升为管理仅主人）
/del <昵称>                   删除指定人
/role <昵称> normal|admin     调整角色（仅主人）
/memory list|view|search|clear|add   统一查看/管理记忆（管理）
```

## 权限模型

| 角色 | 能做什么 |
| --- | --- |
| 主人 OWNER | 全部；可删/降级他人；改转发目标；不可被删除或降级 |
| 管理 ADMIN | 开关设置、增删普通联系人、查看/回复/转发、统一管理记忆 |
| 普通 NORMAL | 无任何管理权，只会被归档/回复/转发 |
| 陌生人 UNKNOWN | 直接忽略 |

## 打包（可选）

- 独立运行目录（PyInstaller onedir，无需目标机装 Python）：

  ```bat
  python -m PyInstaller --noconfirm --clean WeChatButler.spec
  ```

  产物在 `dist\WeChatButler\`。

- 安装包（Inno Setup，用 ISCC 编译）：
  - `install_standalone.iss`：打包 `dist\` 产物，**推荐**；
  - `install.iss`：打包源码 + `.venv`，适合本机可控环境。

  两者都只安装 `butler_config.package.json`（无 key、无 owners、无名单），首次启动在网页里自填。

## 隐私与安全

**这个仓库不包含任何真实聊天记录、记忆、人设契约、密钥或个人信息。** 以下内容全部在 `.gitignore` 中：

- `butler_data/`（名单、设置、归档、人格库）、`memory/`、`wechatauto_logs/`、`*.log`、`*.jsonl`
- `butler_config.json`（本地真实配置，含 `api_key`）
- `prompts/`、`fewshot/`（用户级人设，可能含真实姓名与说话指纹）

使用建议：

1. **控制台只监听 `127.0.0.1`**，并校验 `Host` / `Origin`，拒绝非本机来源，以阻断 DNS rebinding 与跨站表单提交。
2. **务必设置 `owners`**。为空时没有任何账号拥有最高权限，改转发目标 / 改角色的入口是关闭的。
3. **人格分层**：`butler/personas.py` 里的 5 个通用人格是唯一随代码发布的内置人格，不含任何真实身份信息；从真实聊天里提炼的「契约型」人格属于你的本地数据，存于 `butler_data/personas.json`，可随时在网页上删除，也不会被打进安装包。
4. 不要把 `butler_config.json`、`butler_data/`、`memory/`、日志提交到任何公开仓库。

## 已知边界

- 群聊归档按**发送者**分桶，`/view <群名>` 查不到群消息（1:1 私聊不受影响）。
- 底层依赖 UIA 操作微信窗口，运行期间不要最小化/遮挡微信主窗口，也不要同时开两个实例。
- 大模型不可用时自动退化为模板回复，不会静默丢消息。

## 许可

[MIT License](LICENSE)
