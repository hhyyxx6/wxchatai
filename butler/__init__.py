# -*- coding: utf-8 -*-
"""管家机器人框架。

复用 wxchatai-master 的微信消息收发方式，实现"主人的管家"：
查看指定人消息、回复、转发到主人其他号，并按 普通 / 管理 分级授权。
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
