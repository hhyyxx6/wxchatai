# -*- coding: utf-8 -*-
"""决策模块：这条消息该「机器人替主人回」，还是「转给主人自己处理」。

**文件作用**
这是本项目的核心分歧点——它决定了机器人是"替你聊"还是"替你看着"。
每次收到指定人的消息，先过这里拿一个决策，engine 再照决策执行。

**三种模式**（由 config.decision_mode 选）
  rule     纯关键词规则：确定、零成本、可离线测试（DEFAULT_FORWARD_KEYWORDS 命中即敏感）
  llm      交给大模型判断：读语义，更灵活，消耗 token
  hybrid   先用规则；规则拿不准（既非敏感、也非明确问句）时才问大模型，失败回退规则

**四种结果**
  REPLY    机器人代理回复
  FORWARD  转发给主人其他号，不自动回复（交给主人处理）
  BOTH     既回复又转发
  SILENT   不动，仅归档

**severity 闸门（关键安全设计）**
llm 模式下模型返回 `{"severity": 0-5, "action": ..., "reason": ...}`。
**severity < 3 时，FORWARD / BOTH 一律降级为 REPLY**——即"不够严重的事不许打扰主人"。
这是"只把真正重要的事转达"这条产品承诺在代码里的落点。

**与谁配合**
  agent.AgentBrain.decide 转调本模块；engine.handle_incoming 按结果分支；
  所有决策还会再看 settings.auto_reply / auto_forward 能力开关，关了就降级或静默。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class DecisionType(str, Enum):
    REPLY = "reply"
    FORWARD = "forward"
    BOTH = "both"
    SILENT = "silent"


@dataclass
class Decision:
    type: DecisionType
    reason: str = ""


# 默认"敏感/需主人处理"关键词：命中即倾向转发
DEFAULT_FORWARD_KEYWORDS = [
    "转账", "打钱", "汇款", "借钱", "还钱", "借我", "借点", "借款", "钱", "付款", "收款", "红包",
    "急", "紧急", "尽快", "马上", "立刻",
    "合同", "报价", "发票", "订单", "定金", "尾款",
    "会议", "开会", "见面", "地址", "电话", "联系电话",
    "身份证", "银行卡", "密码", "验证码", "账号",
    "住院", "医院", "生病", "发烧", "出事了", "报警",
    "转告", "通知主人", "告诉主人", "重要",
]

_QUESTION_MARKERS = ("?", "？", "吗", "呢", "怎么", "为什么", "什么", "哪", "几", "多少",
                     "是不是", "能不能", "可以吗", "好不好", "有没有")
_GREETINGS = ("你好", "在吗", "在么", "hi", "hello", "哈喽", "早上好", "晚安", "在不在")


def is_question(text: str) -> bool:
    t = text or ""
    if t.strip().endswith(("?", "？")):
        return True
    return any(k in t for k in _QUESTION_MARKERS)


def is_greeting(text: str) -> bool:
    t = (text or "").strip().lower()
    return len(t) <= 8 and any(g in t for g in _GREETINGS)


class DecisionEngine:
    def __init__(
        self,
        mode: str = "rule",
        forward_keywords: Optional[list] = None,
        llm=None,
    ):
        self.mode = (mode or "rule").lower()
        self.forward_keywords = forward_keywords or DEFAULT_FORWARD_KEYWORDS
        self.llm = llm

    # ------------------------------------------------------------- 规则
    def _rule(self, msg, settings) -> Decision:
        allow_reply = bool(settings.auto_reply)
        allow_forward = bool(settings.auto_forward)
        content = msg.content or ""

        if not allow_reply and not allow_forward:
            return Decision(DecisionType.SILENT, "自动回复与自动转发均关闭")

        sensitive = any(k in content for k in self.forward_keywords)

        if sensitive:
            if allow_forward:
                return Decision(DecisionType.FORWARD, "命中敏感/需主人处理关键词")
            if allow_reply:
                return Decision(DecisionType.REPLY, "敏感但未开启转发，退化为回复")
            return Decision(DecisionType.SILENT, "敏感且能力均关闭")

        # 非敏感：优先代理回复，其次转发
        if allow_reply:
            return Decision(DecisionType.REPLY, "普通消息，代理回复")
        if allow_forward:
            return Decision(DecisionType.FORWARD, "未开启回复，按转发处理")
        return Decision(DecisionType.SILENT, "无可用能力")

    # ------------------------------------------------------------- LLM
    def _llm_decide(self, msg, settings) -> Optional[Decision]:
        if not self.llm:
            return None
        caps = []
        if settings.auto_reply:
            caps.append("reply(机器人直接回复)")
        if settings.auto_forward:
            caps.append("forward(转发给主人其他号)")
        if not caps:
            return Decision(DecisionType.SILENT, "无可用能力")
        prompt = (
            "你是喵管家调度器。判断对方的这条消息对主人是否【严重/需要主人本人处理】——"
            "例如：涉及钱财转账借钱、合同报价发票、隐私证件、紧急求助、需要本人拍板的重要决策。\n"
            "可选动作：\n"
            "- reply：机器人正常闲聊回复（绝大多数情况）\n"
            "- forward：转发给主人其他号，由主人本人处理（仅当确实严重/紧急/需本人决策）\n"
            "- both：既回复又转发（既需要安抚又必须让主人知情）\n"
            "- silent：仅记录，不动作\n"
            "重要规则：普通寒暄、闲聊、一般提问一律用 reply，**不要随便转发**；只有明确严重时才 forward/both。\n"
            f"当前可用能力：{'、'.join(caps)}\n"
            f"对方（{msg.sender}）说：{msg.content}\n"
            '只输出 JSON：{"severity":0-5,"action":"reply|forward|both|silent","reason":"简短理由"}'
            "（severity 0=无关紧要 3=需要注意 5=非常严重/紧急）"
        )
        text = self.llm.chat(
            [{"role": "system", "content": "你只输出 JSON，不要多余文字。"},
             {"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=120,
        )
        if not text:
            return None
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        try:
            data = json.loads(m.group())
            action = str(data.get("action", "")).lower()
            try:
                severity = int(data.get("severity", 0) or 0)
            except Exception:
                severity = 0
            mapping = {
                "reply": DecisionType.REPLY,
                "forward": DecisionType.FORWARD,
                "both": DecisionType.BOTH,
                "silent": DecisionType.SILENT,
            }
            if action not in mapping:
                return None
            dt = mapping[action]
            # 严重度闸门：未达到"需要注意"级别，不允许转发（防止随便转发）
            if dt in (DecisionType.FORWARD, DecisionType.BOTH) and severity < 3:
                dt = DecisionType.REPLY if settings.auto_reply else DecisionType.SILENT
            # 能力闸门
            if dt in (DecisionType.FORWARD, DecisionType.BOTH) and not settings.auto_forward:
                dt = DecisionType.REPLY if settings.auto_reply else DecisionType.SILENT
            if dt in (DecisionType.REPLY, DecisionType.BOTH) and not settings.auto_reply:
                dt = DecisionType.FORWARD if settings.auto_forward else DecisionType.SILENT
            return Decision(dt, f"AI判定(severity={severity}): {data.get('reason', '')}")
        except Exception:
            return None

    # ------------------------------------------------------------- 入口
    def decide(self, msg, settings) -> Decision:
        if self.mode == "llm":
            return self._llm_decide(msg, settings) or self._rule(msg, settings)
        if self.mode == "hybrid":
            rule = self._rule(msg, settings)
            # 只有"普通消息且可回复"这种可左可右的情况，才额外问 LLM
            content = msg.content or ""
            if (rule.type == DecisionType.REPLY and not is_question(content)
                    and not is_greeting(content) and not any(k in content for k in self.forward_keywords)):
                return self._llm_decide(msg, settings) or rule
            return rule
        return self._rule(msg, settings)
