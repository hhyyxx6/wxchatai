# -*- coding: utf-8 -*-
"""引擎配置：启动时从 butler_config.json 读入的「静态」配置。

**与 models.RobotSettings 的分工**（最容易混淆的一对）
  · 本文件 EngineConfig——**启动时**决定进程怎么跑：数据放哪、连哪个大模型、用哪种决策模式。
    改了要重启进程才生效，来源是磁盘上的 butler_config.json。
  · models.RobotSettings——**运行时**由主人/管理员随手改的开关（自动回复、转发目标、免打扰、
    气泡字数……），存在 data_dir/settings.json，改完立即生效，不必重启。
  一句话：EngineConfig 是「装机器时拧的螺丝」，RobotSettings 是「用的时候按的按钮」。

**包含内容**
  data_dir        数据目录，roster/settings/archive/personas 四个 JSON 都落在这里
  owners          主人昵称列表（最高权限，接收转发、可下全部指令）；至少保留一个
  initial_people  首次初始化名单 [{name, role, remark}]，仅当 roster.json 不存在时写入
  command_prefix  微信指令前缀，默认 "/"
  seed_settings   首次初始化 settings.json 用的默认值（之后以网页修改为准）
  enable_agent    是否启用「记忆 + 人设 + 大模型」智能体层；关掉就只剩模板回复
  persona_dir     可选的外部人设目录（<昵称>.md），留空则只用内置/自定义人格
  memory_dir      记忆目录（每人 3 份文件，见 memory.py）
  fewshot_dir     可选 few-shot 目录（<昵称>.jsonl），默认空 = 不加载
  context_turns   拼进模型的最近对话轮数
  memory_log_threshold  累计多少条待总结日志后触发一次长期记忆压缩
  decision_mode   rule / llm / hybrid（详见 decision.py）
  default_persona 默认人格 id，留空用内置 steward
  llm             {api_key, base_url, model, temperature, max_tokens}
  reply_provider  运行时注入的回复函数，不从 JSON 读（给测试替换用）
  logger_level    日志级别

**与谁配合**
  load_config() 被 main.py / app_entry.py / 各 scripts 调用；
  webui.py 的 /api/llm 与 /api/owners 会**回写这个 JSON 文件**，
  所以网页上改模型或主人号是持久的，而不只是改内存。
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
