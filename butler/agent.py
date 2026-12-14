# -*- coding: utf-8 -*-
"""AgentBrain：把「记忆 + 人设 + 大模型 + 决策」组装成机器人的大脑。

**文件作用**
engine.py 只管"收到消息该走哪条路"，具体"怎么回、回什么"全交给这里。
它是唯一同时接触记忆、人格、大模型三个子系统的模块，等于总装车间。

**职责**
  · remember_user / remember_assistant  记下对话（写短期上下文 + 待总结日志）
  · maybe_summarize                     攒够阈值就压缩成长期记忆块（调 llm.summarize）
  · build_messages                      拼 system prompt（人格契约 + 事实记忆 + 当前时间）
                                        并附带最近 N 轮上下文
  · decide                              转调 decision.DecisionEngine，判回复还是转发
  · generate_reply                      真正请求大模型；失败时退化为模板回复
  · load_persona                        取人格：已分配 → prompts/<昵称>.md → 内置默认

**降级策略（重要）**
没有大模型、没网络、模型报错时，generate_reply 回落到模板文本而不是抛异常。
保证"框架永远能跑起来"，不会因为模型挂了就连消息都不回。

**与谁配合**
  engine.py 在指定人消息分支里调 decide / generate_reply / remember_*；
  memory.py 提供两层记忆读写；persona.py 提供人设与拟人化；
  llm.py 提供模型调用；decision.py 提供决策。
"""
from __future__ import annotations

import logging
import os
from typing import List, Optional

from .decision import Decision, DecisionEngine
from .llm import BaseLLM
from .memory import MemoryStore, safe_name
from .persona import compose_system, load_fewshot, load_persona

logger = logging.getLogger(__name__)

DEFAULT_PERSONA = (
    "你是主人的贴身管家，替主人照看微信消息。\n"
    "要求：\n"
    "1. 用简短、自然、口语化的中文回复，像正常人发微信，不要书面腔、不要列点、不要表情符号刷屏。\n"
    "2. 一次回复最多 1-2 句话，能一句说清就别啰嗦。\n"
    "3. 你不掌握主人的私人事务细节；涉及钱财、隐私、需要本人拍板的事，不要擅自答应，表示会转达主人。\n"
    "4. 不要暴露你是程序或 AI。"
)


class AgentBrain:
    def __init__(
        self,
        llm: Optional[BaseLLM] = None,
        memory: Optional[MemoryStore] = None,
        decider: Optional[DecisionEngine] = None,
        persona_dir: str = "prompts",
        default_persona: str = DEFAULT_PERSONA,
        fewshot_dir: Optional[str] = None,
        context_turns: int = 12,
        memory_max_chars: int = 1200,
    ):
        self.llm = llm
        self.memory = memory or MemoryStore("memory")
        self.decider = decider or DecisionEngine(mode="rule", llm=llm)
        self.persona_dir = os.path.abspath(persona_dir)
        self.default_persona = default_persona or DEFAULT_PERSONA
        self.fewshot_dir = fewshot_dir
        self.context_turns = context_turns
        self.memory_max_chars = memory_max_chars
        self.persona_resolver = None  # 引擎注入：person_name -> persona_text 或 None

    # ------------------------------------------------------------- 人设
    def load_persona(self, person: str) -> str:
        # 1) 该监听对象被分配的人格（来自存储的人格库）
        if self.persona_resolver:
            try:
                text = self.persona_resolver(person)
                if text:
                    return text
            except Exception as e:
                logger.warning("解析人格失败[%s]: %s", person, e)
        # 2) 人设文件 prompts/<name>.md
        path = os.path.join(self.persona_dir, f"{safe_name(person)}.md")
        if os.path.exists(path):
            try:
                return load_persona(path)
            except Exception as e:
                logger.warning("读取人设失败[%s]: %s", person, e)
        # 3) 默认人格
        return self.default_persona

    def _fewshot(self, person: str) -> List[dict]:
        if not self.fewshot_dir:
            return []
        path = os.path.join(self.fewshot_dir, f"{safe_name(person)}.jsonl")
        return load_fewshot(path, limit=12)

    # ------------------------------------------------------------- 决策
    def decide(self, msg, settings) -> Decision:
        return self.decider.decide(msg, settings)

    # ------------------------------------------------------------- 记忆
    def remember_user(self, msg) -> None:
        try:
            self.memory.append_turn(msg.sender, "user", msg.content)
        except Exception as e:
            logger.error("写入用户记忆失败: %s", e)

    def remember_assistant(self, person: str, text: str) -> None:
        try:
            self.memory.append_turn(person, "assistant", text)
            self.maybe_summarize(person)
        except Exception as e:
            logger.error("写入助手记忆失败: %s", e)

    def maybe_summarize(self, person: str) -> None:
        try:
            if not self.memory.should_summarize(person):
                return
            log_text = self.memory.log_text(person)
            if not log_text.strip():
                return
            if not self.llm:
                return  # 无大模型时保留日志，待有模型再总结
            summary = self.llm.summarize(log_text)
            if not summary:
                return
            importance = self.llm.score_importance(summary)
            self.memory.add_memory_block(person, summary, importance)
            self.memory.clear_log(person)
            logger.info("记忆总结完成: %s（重要度 %s）", person, importance)
        except Exception as e:
            logger.error("记忆总结失败: %s", e)

    # ------------------------------------------------------------- 生成回复
    def build_messages(self, msg, settings) -> List[dict]:
        system = compose_system(
            self.load_persona(msg.sender),
            self.memory.get_long_term(msg.sender, settings.persona_memory_max_chars),
        )
        history = self.memory.get_context(msg.sender, self.context_turns)
        return [{"role": "system", "content": system}, *self._fewshot(msg.sender), *history]

    def generate_reply(self, msg, settings) -> Optional[str]:
        # 有模型：走人设 + 记忆 + 上下文
        if self.llm:
            text = self.llm.chat(self.build_messages(msg, settings))
            if text:
                return text
        # 无模型/失败：退化模板回复
        try:
            return settings.reply_template.format(sender=msg.sender, content=msg.content)
        except Exception:
            return settings.reply_template
