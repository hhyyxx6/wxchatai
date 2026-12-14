# -*- coding: utf-8 -*-
"""引擎配置：启动时从 JSON 文件加载的静态配置（区别于可在运行时修改的 RobotSettings）。

配置项：
- data_dir         数据目录（roster/settings/archive 的 JSON 落盘位置）
- owners           主人微信号昵称列表（可下达全部指令、接收转发）
- initial_people   初始指定人名单 [{name, role, remark}]
- command_prefix   指令前缀，默认 "/"
- seed_settings    首次初始化 settings.json 用的默认设置
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class EngineConfig:
    data_dir: str = "butler_data"
    owners: List[str] = field(default_factory=list)
    initial_people: List[Dict[str, str]] = field(default_factory=list)
    command_prefix: str = "/"
    seed_settings: Dict[str, Any] = field(default_factory=dict)

    # ── 智能体（记忆 / 人设 / 大模型 / 决策）──────────────
    enable_agent: bool = True
    persona_dir: str = "prompts"
    memory_dir: str = "memory"
    fewshot_dir: str = ""                 # 可选，留空则不加载 few-shot
    context_turns: int = 12
    memory_log_threshold: int = 40        # 累计多少条日志后触发长期总结
    decision_mode: str = "llm"            # rule / llm / hybrid（llm=AI判定严重度决定回复或转发）
    default_persona: str = ""             # 留空用内置管家人设
    llm: Dict[str, Any] = field(default_factory=dict)  # {api_key, base_url, model, temperature, max_tokens}

    # 运行时注入，不从 JSON 读取
    reply_provider: Optional[Callable] = None
    logger_level: str = "INFO"

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EngineConfig":
        return cls(
            data_dir=d.get("data_dir", "butler_data"),
            owners=list(d.get("owners", [])),
            initial_people=list(d.get("initial_people", [])),
            command_prefix=d.get("command_prefix", "/") or "/",
            seed_settings=dict(d.get("seed_settings", {})),
            enable_agent=bool(d.get("enable_agent", True)),
            persona_dir=d.get("persona_dir", "prompts"),
            memory_dir=d.get("memory_dir", "memory"),
            fewshot_dir=d.get("fewshot_dir", ""),
            context_turns=int(d.get("context_turns", 12)),
            memory_log_threshold=int(d.get("memory_log_threshold", 40)),
            decision_mode=d.get("decision_mode", "llm"),
            default_persona=d.get("default_persona", ""),
            llm=dict(d.get("llm", {})),
            logger_level=d.get("logger_level", "INFO"),
        )


def load_config(path: str) -> EngineConfig:
    """从 JSON 文件加载引擎配置。文件不存在时返回默认配置。"""
    if not os.path.exists(path):
        return EngineConfig()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return EngineConfig.from_dict(data)
