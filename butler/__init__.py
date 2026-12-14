# -*- coding: utf-8 -*-
"""butler —— 喵管家：本地运行的微信「管家机器人」核心包。

**这个包是干什么的**
替你盯着几个指定联系人：他们发消息时，机器人用指定人格**拟人回复**（像人发的微信），
遇到够严重的事才**转发到你其他号**；每人的记忆独立隔离，不会串。全程在你本机跑，
消息不经过任何第三方服务器（只把文本发给你的大模型接口）。

**分层结构**（从上到下，谁调谁一目了然）
  入口层   main.py（装配+启动）  preflight.py（真机自检）  webui.py（本地网页控制台）
  主控层   engine.py（消息流水线）  commands.py（微信指令解析与判权）
  智能层   agent.py（大脑总装）→ decision.py（回复还是转发）
                               → persona.py（拟人化）  llm.py（模型调用）
  记忆层   memory.py（两层记忆，每人隔离）
  基础层   storage.py（JSON 持久化）  personas.py（内置人格定义）
           permissions.py（权限矩阵）  models.py（数据结构）  config.py（静态配置）
  网关层   gateway.py（真实微信 WechatautoGateway / 假网关 MockGateway）

**对外导出**
这里把常用类集中 re-export，外部只需 `from butler import ButlerEngine, MockGateway`，
不必记住每个类在哪个子模块。__all__ 里列出的就是这个包的公共 API。

**与谁配合**
  scripts/ 下的启动脚本、app_entry.py（打包入口）、tests/ 都只依赖本包。
"""

from .models import (
    IncomingMessage,
    Person,
    RobotSettings,
    Role,
    StoredMessage,
)
from .storage import Storage
from .gateway import BaseGateway, MockGateway, WechatautoGateway
from .permissions import Action, can
from .commands import CommandRouter
from .config import EngineConfig, load_config
from .engine import (
    ButlerEngine,
    LLMReplyProvider,
    ReplyProvider,
    TemplateReplyProvider,
)
from .persona import bubble_delays, humanize_reply, should_stay_silent
from .memory import MemoryStore
from .decision import Decision, DecisionEngine, DecisionType
from .llm import BaseLLM, FakeLLM, LLMClient
from .agent import AgentBrain, DEFAULT_PERSONA

__all__ = [
    "IncomingMessage",
    "StoredMessage",
    "Person",
    "RobotSettings",
    "Role",
    "Storage",
    "BaseGateway",
    "MockGateway",
    "WechatautoGateway",
    "Action",
    "can",
    "CommandRouter",
    "EngineConfig",
    "load_config",
    "ButlerEngine",
    "ReplyProvider",
    "TemplateReplyProvider",
    "LLMReplyProvider",
    # 智能体
    "AgentBrain",
    "DEFAULT_PERSONA",
    "MemoryStore",
    "DecisionEngine",
    "DecisionType",
    "Decision",
    "BaseLLM",
    "LLMClient",
    "FakeLLM",
    "humanize_reply",
    "bubble_delays",
    "should_stay_silent",
]
