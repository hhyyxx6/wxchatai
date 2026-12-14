# -*- coding: utf-8 -*-
"""管家引擎：主控。把网关、存储、权限、指令路由、智能体串成一条消息流水线。

**文件作用**
项目的中枢。所有进来的微信消息都先进 handle_incoming()，由它按角色和内容分流。
它本身不含业务细节——判权交给 permissions、存盘交给 storage、决策交给 agent/decision、
拟人化交给 persona，自己只负责"按正确顺序调正确的模块"。

**消息处理流程（handle_incoming）**
  1. 按发送者解析角色（OWNER / ADMIN / NORMAL / UNKNOWN）；
  2. bot_enabled 总开关关闭 → 全部丢弃（连归档都不做）；
  3. UNKNOWN（不在名单）→ 忽略；
  4. OWNER / ADMIN 且以指令前缀开头 → 走指令路由，把结果回给该会话；
  5. 指定人（NORMAL / ADMIN）的普通消息：
       a. 归档（供 /view 回看）；
       b. 决策 → FORWARD/BOTH 且非免打扰 → 转发给主人其他号（排除消息来源会话，避免回环）；
       c. 决策 → REPLY/BOTH 且非免打扰 → 生成回复 + 拟人化发送 + 记录助手侧记忆。
  指令任何时候都可用，不受免打扰影响。

**容错**
决策阶段抛异常时回退为 REPLY + "决策异常回退"，不让单条消息的异常打断整个监听循环。

**免打扰**
in_quiet_hours() 判断当前是否在 quiet_start–quiet_end 之间；两者相等表示不静音。

**与谁配合**
  gateway 收发、storage 落盘、commands 处理指令、agent 生成回复、
  decision 决定动作、persona 控制节奏；webui 持有 engine 实例对外提供网页接口。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Callable, Iterable, List, Optional

from .commands import CommandRouter
from .config import EngineConfig
from .decision import DecisionType
from .gateway import BaseGateway
from .models import IncomingMessage, Role, StoredMessage
from .storage import Storage

logger = logging.getLogger(__name__)


# ----------------------------------------------------------------- 回复生成器
class ReplyProvider:
    """自动回复生成器接口。generate 返回要发送的文本，返回 None 表示不回复。"""

    def generate(self, msg: IncomingMessage, engine: "ButlerEngine") -> Optional[str]:
        raise NotImplementedError


class TemplateReplyProvider(ReplyProvider):
    """默认实现：按模板固定回复（MVP）。"""

    def generate(self, msg: IncomingMessage, engine: "ButlerEngine") -> Optional[str]:
        tpl = engine.settings.reply_template
        try:
            return tpl.format(sender=msg.sender, content=msg.content)
        except Exception:
            return tpl


class LLMReplyProvider(ReplyProvider):
    """大模型回复扩展点。

    传入一个 chat_fn(text: str) -> str 即可接入 DeepSeek / OpenAI 等；
    chat_fn 的具体实现可参考 wxchatai-master/bot.py 中的 OpenAI 调用方式：

        from openai import OpenAI
        client = OpenAI(api_key=..., base_url=...)
        def chat_fn(text):
            r = client.chat.completions.create(model="deepseek-chat",
                    messages=[{"role": "user", "content": text}])
            return r.choices[0].message.content
    """

    def __init__(self, chat_fn: Callable[[str], str], system_prompt: str = ""):
        self.chat_fn = chat_fn
        self.system_prompt = system_prompt

    def generate(self, msg: IncomingMessage, engine: "ButlerEngine") -> Optional[str]:
        try:
            prompt = f"{self.system_prompt}\n对方（{msg.sender}）说：{msg.content}".strip()
            reply = self.chat_fn(prompt)
            return reply.strip() if reply else None
        except Exception as e:
            logger.error("LLM 回复生成失败: %s", e)
            return None


# ----------------------------------------------------------------- 主引擎
class ButlerEngine:
    def __init__(
        self,
        gateway: BaseGateway,
        storage: Storage,
        config: EngineConfig,
        router: Optional[CommandRouter] = None,
        reply_provider: Optional[object] = None,
        brain=None,
    ):
        self.gateway = gateway
        self.storage = storage
        self.config = config
        self.router = router or CommandRouter()
        self.reply_provider = reply_provider or config.reply_provider or TemplateReplyProvider()
        self.brain = brain
        self._running = False
        self._stop_event = threading.Event()
        if self.brain is not None:
            self.brain.persona_resolver = self._resolve_persona

    def _resolve_persona(self, name: str):
        """返回某监听对象被分配的人格提示词（无则 None，交由 AgentBrain 回退）。"""
        try:
            person = self.storage.get_person(name)
            pid = getattr(person, "persona", "") if person else ""
            if pid:
                pr = self.storage.get_persona(pid)
                if pr and pr.get("prompt"):
                    return pr["prompt"]
        except Exception:
            pass
        return None

    # ----------------------------------------------------------- 基础属性
    @property
    def settings(self):
        return self.storage.settings

    @property
    def prefix(self) -> str:
        return self.config.command_prefix or "/"

    def watched_names(self) -> List[str]:
        """需要监听的会话：主人 + 全部指定人（去重，保持稳定顺序）。"""
        names: List[str] = []
        for n in list(self.config.owners) + self.storage.names():
            if n not in names:
                names.append(n)
        return names

    # ----------------------------------------------------------- 生命周期
    def seed(self) -> None:
        """把配置里的主人与初始指定人写入名单（不覆盖已存在条目）。"""
        for owner in self.config.owners:
            if self.storage.get_person(owner) is None:
                self.storage.upsert_person(owner, Role.OWNER, remark="主人")
            else:
                # 配置中声明的主人强制为 OWNER
                self.storage.set_role(owner, Role.OWNER)
        for item in self.config.initial_people:
            name = item.get("name")
            if not name:
                continue
            if self.storage.get_person(name) is None:
                role = Role(item.get("role", "normal"))
                self.storage.upsert_person(name, role, remark=item.get("remark", ""))

    def start(self) -> None:
        self.seed()
        self.gateway.connect()
        self.gateway.listen(self.watched_names(), self.handle_incoming)
        self._running = True
        logger.info(
            "管家已启动。监听会话: %s ｜ 指令前缀: %s",
            self.watched_names(),
            self.prefix,
        )

    def stop(self) -> None:
        self._running = False
        self._stop_event.set()
        try:
            self.gateway.stop()
        except Exception:
            pass
        logger.info("管家已停止")

    # ----------------------------------------------------------- 消息处理
    def resolve_role(self, msg: IncomingMessage) -> Role:
        role = self.storage.role_of(msg.sender)
        if role == Role.UNKNOWN and msg.chat_name != msg.sender:
            role = self.storage.role_of(msg.chat_name)
        return role

    def handle_incoming(self, msg: IncomingMessage) -> None:
        """处理一条入站消息（由网关回调）。"""
        try:
            # 总开关关闭：一律不处理（不回复、不转发、不归档）
            if not getattr(self.settings, "bot_enabled", True):
                logger.debug("机器人总开关关闭，忽略消息: %s", msg.sender)
                return
            role = self.resolve_role(msg)

            if role == Role.UNKNOWN:
                logger.debug("忽略陌生人消息: %s", msg.sender)
                return

            # 1) 主人 / 管理员：指令优先
            if role in (Role.OWNER, Role.ADMIN) and self.router.is_command(msg.content, self.prefix):
                reply = self.router.route(msg.content, role, msg.sender, self, self.prefix)
                if reply:
                    self.gateway.send_text(reply, msg.chat_name)
                return

            # 2) 指定人的普通消息（管理员不带头发指令时也按普通消息处理）
            if role in (Role.NORMAL, Role.ADMIN):
                self.storage.append_message(msg)
                if self.brain is not None:
                    self._handle_designated_agent(msg)
                else:
                    self._handle_designated_basic(msg)
            else:
                logger.debug("未处理的消息来源角色: %s", role)
        except Exception as e:
            logger.error("处理入站消息失败: %s", e, exc_info=True)

    def _generate_reply(self, msg: IncomingMessage) -> Optional[str]:
        provider = self.reply_provider
        try:
            if hasattr(provider, "generate"):
                return provider.generate(msg, self)
            if callable(provider):
                return provider(msg, self)
        except Exception as e:
            logger.error("生成回复失败: %s", e)
        return None

    # ----------------------------------------------------------- 智能体分支
    def _handle_designated_basic(self, msg: IncomingMessage) -> None:
        """无 AgentBrain 时的基础自动逻辑（旧行为，保持兼容）。"""
        quiet = self.in_quiet_hours()
        if self.settings.auto_forward and not quiet:
            self.forward_incoming(msg)
        if self.settings.auto_reply and not quiet:
            text = self._generate_reply(msg)
            if text:
                self.gateway.send_text(text, msg.chat_name)

    def _handle_designated_agent(self, msg: IncomingMessage) -> None:
        """有 AgentBrain 时的智能分支：记忆 -> 决策 -> 转发 / 拟人回复。"""
        brain = self.brain
        quiet = self.in_quiet_hours()
        brain.remember_user(msg)
        try:
            decision = brain.decide(msg, self.settings)
        except Exception as e:
            logger.error("决策失败，回退回复: %s", e)
            from .decision import Decision, DecisionType as DT
            decision = Decision(DT.REPLY, "决策异常回退")
        logger.info("决策[%s]: %s —— %s", msg.sender, decision.type.value, decision.reason)

        do_forward = decision.type in (DecisionType.FORWARD, DecisionType.BOTH)
        do_reply = decision.type in (DecisionType.REPLY, DecisionType.BOTH)

        if do_forward and not quiet:
            self.forward_incoming(msg)

        if do_reply and not quiet:
            reply = brain.generate_reply(msg, self.settings)
            if reply:
                sent_text = self.send_humanized(reply, msg.chat_name)
                if sent_text:
                    brain.remember_assistant(msg.sender, sent_text)

    def send_humanized(self, text: str, who: str) -> Optional[str]:
        """拟人化发送：拆气泡、按字数延迟、按概率不回。返回实际发送文本（不回/为空为 None）。"""
        from .persona import bubble_delays, humanize_reply, should_stay_silent

        s = self.settings
        if should_stay_silent(s.reply_skip_prob):
            logger.info("按概率选择本次不回复")
            return None
        bubbles = humanize_reply(text, s.bubble_max_chars, s.max_bubbles)
        if not bubbles:
            return None
        delays = bubble_delays(bubbles, s.avg_typing_speed, s.rand_typing_min, s.rand_typing_max)
        for bubble, delay in zip(bubbles, delays):
            time.sleep(delay)
            self.gateway.send_text(bubble, who)
        return "\n".join(bubbles)

    # ----------------------------------------------------------- 转发
    def forward_incoming(self, msg: IncomingMessage) -> int:
        """把单条消息转发到全部转发目标。返回成功目标数。"""
        targets = [t for t in self.settings.forward_targets if t != msg.chat_name]
        if not targets:
            return 0
        body = self._format_forward(msg.sender, msg.content)
        ok = 0
        for t in targets:
            if self.gateway.send_text(body, t):
                ok += 1
        return ok

    def forward_batch(self, msgs: Iterable[StoredMessage], targets: List[str]) -> int:
        """把一批历史消息合并转发到给定目标。返回成功目标数。"""
        body = "\n".join(
            self._format_forward(m.sender, m.content) for m in msgs
        )
        ok = 0
        for t in targets:
            if self.gateway.send_text(body, t):
                ok += 1
        return ok

    def _format_forward(self, sender: str, content: str) -> str:
        try:
            return self.settings.forward_header.format(sender=sender, content=content)
        except Exception:
            return f"[管家转发] 来自 {sender}: {content}"

    # ----------------------------------------------------------- 免打扰
    def in_quiet_hours(self, now: Optional[datetime] = None) -> bool:
        s = self.settings
        try:
            start = datetime.strptime(s.quiet_start, "%H:%M").time()
            end = datetime.strptime(s.quiet_end, "%H:%M").time()
        except Exception:
            return False
        cur = (now or datetime.now()).time()
        if start == end:
            return False
        if start < end:
            return start <= cur < end
        # 跨午夜，如 23:00 ~ 08:00
        return cur >= start or cur < end
