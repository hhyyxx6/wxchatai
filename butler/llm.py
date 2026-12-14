# -*- coding: utf-8 -*-
"""大模型客户端（OpenAI 兼容）。

默认复用 wxchatai-master 的 DeepSeek 配置（openai 客户端 + base_url）。
由于 DeepSeek / 硅基流动 / 第三方反代都提供 OpenAI 兼容接口，只需改 base_url 与 model 即可。

本模块对 openai 采用**延迟导入**：没有安装依赖时也能被 import（仅在实际调用时报错），
便于在无网络/无依赖环境下跑 Mock 测试。
"""
from __future__ import annotations

import logging
import re
from typing import List, Optional

logger = logging.getLogger(__name__)

SUMMARY_SYSTEM_PROMPT = (
    "你是对话记录整理器。任务：把聊天记录压缩成客观事实摘要。\n"
    "要求：\n"
    "1. 用第三人称陈述（他…/她…），只写事实：计划、状态、约定、情绪起因、未完成的事。\n"
    "2. 不评价、不抒情、不模仿任何人的说话风格，不用方言，不写表情符号。\n"
    "3. 输出 3-6 行纯文本，每行一个事实，句首不要编号、不要符号。"
)


class BaseLLM:
    """LLM 抽象接口。"""

    def chat(self, messages: List[dict], temperature: Optional[float] = None,
             max_tokens: Optional[int] = None) -> Optional[str]:
        raise NotImplementedError


class LLMClient(BaseLLM):
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-flash",
        temperature: float = 0.85,
        max_tokens: int = 320,
        timeout: int = 60,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self._client = None

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        from openai import OpenAI  # 延迟导入

        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
        return self._client

    def chat(self, messages, temperature=None, max_tokens=None) -> Optional[str]:
        try:
            client = self._ensure_client()
            mt = self.max_tokens if max_tokens is None else max_tokens
            temp = self.temperature if temperature is None else temperature

            def _call(budget):
                return client.chat.completions.create(
                    model=self.model, messages=messages,
                    temperature=temp, max_tokens=budget, stream=False,
                )

            def _content(resp):
                if not getattr(resp, "choices", None):
                    return "", None, None
                msg = resp.choices[0].message
                c = (getattr(msg, "content", None) or "").strip()
                fr = getattr(resp.choices[0], "finish_reason", None)
                rc = getattr(msg, "reasoning_content", None)
                return c, fr, rc

            resp = _call(mt)
            content, finish, reasoning = _content(resp)
            if content:
                return content

            # 空正文（常见于推理型模型：预算被思考耗光 / finish=length）→ 加大预算重试一次
            logger.warning(
                "LLM 空正文(finish=%s, reasoning_len=%s, max_tokens=%s)，加大预算重试",
                finish, len(reasoning or ""), mt,
            )
            bigger = min(4096, max(int(mt) * 3, 1024))
            if bigger > mt:
                try:
                    resp2 = _call(bigger)
                    content2, finish2, _ = _content(resp2)
                    if content2:
                        return content2
                    logger.error("LLM 重试后仍空正文(finish=%s, max_tokens=%s)", finish2, bigger)
                    return None
                except Exception as e:
                    logger.error("LLM 重试调用失败: %s", e)
                    return None
            logger.error("LLM 返回空内容")
            return None
        except Exception as e:
            logger.error("LLM 调用失败: %s", e)
            return None

    # ------------------------------------------------------------ 便捷方法
    def summarize(self, conversation_text: str) -> Optional[str]:
        if not conversation_text or not conversation_text.strip():
            return None
        text = self.chat(
            [
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": f"请总结以下对话，提取重要事实形成记忆：\n{conversation_text}"},
            ],
            temperature=0.3,
            max_tokens=400,
        )
        if not text:
            return None
        text = re.sub(
            r"\*{0,2}(重要度|摘要)\*{0,2}[\s:]*\d*[\.]?\d*[\s\\]*|## 记忆片段 \[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\]",
            "",
            text,
            flags=re.M,
        ).strip()
        return text or None

    def score_importance(self, summary: str) -> int:
        if not summary:
            return 3
        resp = self.chat(
            [
                {"role": "system", "content": "你只回答一个 1-5 的阿拉伯数字。"},
                {"role": "user", "content": f"为以下内容的重要性评分（1-5，直接回复数字）：\n{summary}"},
            ],
            temperature=0.0,
            max_tokens=8,
        )
        m = re.search(r"[1-5]", resp or "")
        return min(max(int(m.group()), 1), 5) if m else 3


class FakeLLM(BaseLLM):
    """离线演示/测试用假模型：固定回复，不发起任何网络调用。"""

    def __init__(self, reply: str = "收到啦，我记下了，回头跟主人说一声~"):
        self.reply = reply

    def chat(self, messages, temperature=None, max_tokens=None) -> Optional[str]:
        return self.reply

    def summarize(self, conversation_text: str) -> Optional[str]:
        if not conversation_text:
            return None
        return "对方近期与管家有过交流，提及了一些安排与问题。"

    def score_importance(self, summary: str) -> int:
        return 3

