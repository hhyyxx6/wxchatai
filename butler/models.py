# -*- coding: utf-8 -*-
"""核心数据模型：角色、联系人、消息、机器人设置（全项目唯一的数据结构定义处）。

**文件作用**
整个管家只有 4 种需要落盘/传递的数据，全部在这里定义成 dataclass，其它模块只 import、
不各自造结构。好处是两处天然一致：
  · 持久化——`to_dict()` / `from_dict()` 决定了 roster.json、settings.json、archive.json 的字段；
  · 权限——`Role` 与 `ROLE_RANK` 是 permissions.py 权限矩阵的唯一取值来源。

**包含内容**
  Role          4 级角色枚举：OWNER 主人 / ADMIN 管理 / NORMAL 普通 / UNKNOWN 陌生人
  ROLE_RANK     角色 → 数值优先级（UNKNOWN 0 < NORMAL 1 < ADMIN 2 < OWNER 3），
                权限比较只比数值，不写 if-else 链
  Person        名单里的一个人：name（微信昵称，唯一标识）+ role + remark（备注）+ persona（人格 id）
  IncomingMessage  网关回调进来的原始消息（sender / content / is_group / chat_name / ts）
  StoredMessage    归档进 archive.json 的消息（多一个方向字段，用于 /view 展示）
  RobotSettings    可在网页/指令里随时改的运行时开关（自动回复、转发目标、免打扰、
                   气泡字数、打字速度、跳过概率、记忆上限等）

**与谁配合**
  storage.py 用它们读写 JSON；permissions.py 用 Role 判权；engine.py 用它们做消息流转。
  改这里的字段名 = 改所有 JSON 的格式，属于破坏性变更，要同步 storage 的读写与网页前端。
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Role(str, Enum):
    """角色层级。"""

    OWNER = "owner"       # 主人：机器人拥有者，最高权限，可收到转发、可下达全部指令
    ADMIN = "admin"       # 管理：被授权的指定人，可管理机器人设置（指定人中的最高权限）
    NORMAL = "normal"     # 普通：被关注的指定人，仅可被查看消息 / 回复 / 转发
    UNKNOWN = "unknown"   # 陌生人：不在名单中，默认忽略


# 角色优先级：数值越大权限越高
ROLE_RANK = {Role.UNKNOWN: 0, Role.NORMAL: 1, Role.ADMIN: 2, Role.OWNER: 3}


@dataclass
class Person:
    """名单中的一个联系人。name 为微信昵称（作为唯一标识，不要写备注）。"""

    name: str
    role: Role = Role.NORMAL
    remark: str = ""                       # 备注，仅用于展示
    persona: str = ""                      # 回复人格 id（空 = 默认内置人格）
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["role"] = self.role.value
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Person":
        return cls(
            name=d["name"],
            role=Role(d.get("role", "normal")),
            remark=d.get("remark", ""),
            persona=d.get("persona", ""),
            created_at=d.get("created_at", time.time()),
        )


@dataclass
class IncomingMessage:
    """网关标准化后的一条入站消息。"""

    chat_name: str              # 会话名（私聊即对方昵称）
    sender: str                 # 实际发送者昵称
    content: str                # 文本内容（图片/表情等已转成占位/描述）
    msg_type: str = "text"      # text / image / emotion / miniapp ...
    timestamp: float = field(default_factory=time.time)
    is_group: bool = False
    raw: Any = None             # 原始消息对象，供下载图片等高级处理

    def display(self) -> str:
        ts = time.strftime("%m-%d %H:%M:%S", time.localtime(self.timestamp))
        tag = "" if self.msg_type == "text" else f"[{self.msg_type}]"
        return f"{ts} {tag}{self.content}".strip()


@dataclass
class StoredMessage:
    """归档的一条消息（用于 /view 查看指定人消息）。"""

    person: str
    sender: str
    content: str
    msg_type: str
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StoredMessage":
        return cls(**d)

    def display(self) -> str:
        ts = time.strftime("%m-%d %H:%M", time.localtime(self.timestamp))
        return f"[{ts}] {self.sender}: {self.content}"


@dataclass
class RobotSettings:
    """可被管理员/主人调整的机器人设置。"""

    auto_reply: bool = False              # 是否自动回复指定人
    auto_forward: bool = False            # 是否自动转发指定人消息给主人其他号
    bot_enabled: bool = True              # 机器人总开关（关=完全不回复/不转发/不处理）
    forward_targets: List[str] = field(default_factory=list)  # 主人其他号（昵称）
    reply_template: str = "（管家自动回复）已收到你的消息，会转达给主人。"
    forward_header: str = "[管家转发] 来自 {sender}: {content}"
    quiet_start: str = "23:00"            # 免打扰开始（HH:MM）
    quiet_end: str = "08:00"              # 免打扰结束（HH:MM）
    max_view: int = 20                    # /view 默认返回条数
    archive_limit: int = 200              # 每个联系人最多归档条数

    # ── 拟人对话 ──────────────────────────────────────────────
    bubble_max_chars: int = 18            # 单条气泡字数上限
    max_bubbles: int = 2                  # 一次回复最多几条气泡
    reply_skip_prob: float = 0.08         # 故意不回复概率（更像真人）
    avg_typing_speed: float = 0.3         # 打字速度（秒/字）
    rand_typing_min: float = 0.1
    rand_typing_max: float = 0.6
    persona_memory_max_chars: int = 1200  # 拼进 system 的长期记忆字数上限

    # ── 决策 ──────────────────────────────────────────────────
    decision_mode: str = "llm"            # rule / llm / hybrid

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "RobotSettings":
        base = cls()
        if not d:
            return base
        for k, v in d.items():
            if hasattr(base, k):
                setattr(base, k, v)
        return base
