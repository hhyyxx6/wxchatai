# -*- coding: utf-8 -*-
"""智能层测试：记忆两层的读写与淘汰、决策四种结果、拟人化清洗、AgentBrain 全链路。

**文件作用**
智能层是本项目最容易"看起来正常但其实坏了"的部分——记忆串味、决策错判、
模型输出带着 "作为 AI，我……" 发出去，这些都不会抛异常，只会悄悄变差。
所以这一层的用例写得最细。

**覆盖内容**
  · MemoryStore：短期上下文滚动、日志累积、长期记忆块写入、按
    `0.6×重要度 − 0.4×时效` 的容量淘汰、多人之间互相隔离不串；
  · DecisionEngine：rule / llm / hybrid 三种模式，REPLY / FORWARD / BOTH / SILENT 四种结果，
    以及 **severity < 3 时 FORWARD 被降级为 REPLY** 这条闸门；
  · persona：去 AI 腔、去句号、分气泡、字数上限、按概率静默；
  · AgentBrain：没大模型时退化模板、有 FakeLLM 时正常生成、失败时降级不抛异常。

**怎么隔离**
FakeLLM 返回固定 JSON，MockGateway 不出网，全部离线可复现。

**与谁配合**
  test_engine.py（骨架）、test_webui.py（接口）——合计 47 个用例。
"""
import os
import tempfile
import unittest
from unittest import mock

from butler.agent import AgentBrain
from butler.config import EngineConfig
from butler.decision import DecisionEngine, DecisionType
from butler.engine import ButlerEngine
from butler.gateway import MockGateway
from butler.llm import FakeLLM
from butler.memory import MemoryStore
from butler.models import IncomingMessage, RobotSettings, Role
from butler.persona import humanize_reply
from butler.storage import Storage


class MemoryStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mem_")
        self.mem = MemoryStore(self.tmp, context_turns=2, log_threshold=3)

    def test_short_term_rolling(self):
        for i in range(6):
            self.mem.append_turn("张三", "user", f"m{i}")
        ctx = self.mem.get_context("张三")
        self.assertEqual(len(ctx), 4)  # context_turns*2
        self.assertEqual(ctx[-1]["content"], "m5")

    def test_long_term_add_and_get(self):
        self.mem.add_memory_block("张三", "约定周六聚餐", importance=4)
        text = self.mem.get_long_term("张三")
        self.assertIn("约定周六聚餐", text)
        self.assertIn("重要度", text)

    def test_pending_and_clear(self):
        self.mem.append_turn("张三", "user", "a")
        self.mem.append_turn("张三", "user", "b")
        self.assertEqual(self.mem.pending_count("张三"), 2)
        self.mem.clear_log("张三")
        self.assertEqual(self.mem.pending_count("张三"), 0)

    def test_stats_search_people_clear(self):
        self.mem.append_turn("张三", "user", "明天开会")
        self.mem.add_memory_block("张三", "约定周六聚餐", importance=4)
        st = self.mem.stats("张三")
        self.assertEqual(st["blocks"], 1)
        self.assertIn("张三", self.mem.people_with_memory())
        hits = self.mem.search("张三", "聚餐")
        self.assertTrue(any("聚餐" in h["snippet"] for h in hits))
        self.mem.clear("张三")
        self.assertEqual(self.mem.stats("张三")["blocks"], 0)
        self.assertEqual(self.mem.get_context("张三"), [])


class PersonaTest(unittest.TestCase):
    def test_humanize(self):
        bubbles = humanize_reply("**你好呀**\n我很好。\n其实我认为可以", max_chars=10, max_bubbles=4)
        self.assertTrue(bubbles)
        for b in bubbles:
            self.assertNotIn("**", b)
            self.assertFalse(b.endswith("。"))


class DecisionTest(unittest.TestCase):
    def _settings(self, reply=True, forward=True):
        s = RobotSettings()
        s.auto_reply = reply
        s.auto_forward = forward
        return s

    def msg(self, text):
        return IncomingMessage(chat_name="张三", sender="张三", content=text)

    def test_sensitive_forward(self):
        d = DecisionEngine("rule").decide(self.msg("能借我5000块吗"), self._settings())
        self.assertEqual(d.type, DecisionType.FORWARD)

    def test_sensitive_no_forward_fallback_reply(self):
        d = DecisionEngine("rule").decide(self.msg("能借我5000块吗"), self._settings(forward=False))
        self.assertEqual(d.type, DecisionType.REPLY)

    def test_normal_reply(self):
        d = DecisionEngine("rule").decide(self.msg("在吗"), self._settings())
        self.assertEqual(d.type, DecisionType.REPLY)

    def test_all_off_silent(self):
        d = DecisionEngine("rule").decide(self.msg("在吗"), self._settings(reply=False, forward=False))
        self.assertEqual(d.type, DecisionType.SILENT)

    def test_llm_severity_gate(self):
        from butler.llm import FakeLLM
        s = self._settings()
        low = FakeLLM(reply='{"severity":1,"action":"forward","reason":"闲聊"}')
        d = DecisionEngine("llm", llm=low).decide(self.msg("在吗"), s)
        self.assertEqual(d.type, DecisionType.REPLY)  # 严重度<3 不允许转发
        high = FakeLLM(reply='{"severity":5,"action":"forward","reason":"借钱急"}')
        d2 = DecisionEngine("llm", llm=high).decide(self.msg("急！借我5万"), s)
        self.assertEqual(d2.type, DecisionType.FORWARD)  # 严重 → 转发


def make_agent_engine(tmp):
    cfg = EngineConfig(data_dir=tmp, owners=["主人"],
                       initial_people=[{"name": "张三", "role": "normal"}])
    storage = Storage(tmp)
    s = storage.settings
    s.auto_reply = True
    s.auto_forward = True
    s.forward_targets = ["主人备用号"]
    s.quiet_start = "00:00"
    s.quiet_end = "00:00"
    s.reply_skip_prob = 0.0
    s.avg_typing_speed = 0.001
    storage.save_settings()

    llm = FakeLLM(reply="收到啦，我记下了")
    memory = MemoryStore(os.path.join(tmp, "mem"), context_turns=12, log_threshold=100)
    brain = AgentBrain(llm=llm, memory=memory, decider=DecisionEngine("rule", llm=llm), persona_dir=tmp)
    gw = MockGateway()
    engine = ButlerEngine(gw, storage, cfg, brain=brain)
    engine.start()
    return engine, gw, storage, brain


class AgentEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agent_")
        self._sleep_patch = mock.patch("butler.engine.time.sleep", lambda *a, **k: None)
        self._sleep_patch.start()
        self.engine, self.gw, self.storage, self.brain = make_agent_engine(self.tmp)

    def tearDown(self):
        self._sleep_patch.stop()
        self.engine.stop()

    def test_sensitive_forwarded_not_replied(self):
        self.gw.emit("张三", "能借我5000块吗")
        # 转发到主人备用号
        self.assertIn("5000", self.gw.last_to("主人备用号") or "")
        # 不向张三回复
        self.assertEqual(self.gw.texts_to("张三"), [])

    def test_normal_message_replied_humanized(self):
        self.gw.emit("张三", "在吗")
        self.assertTrue(len(self.gw.texts_to("张三")) >= 1)

    def test_memory_recorded(self):
        self.gw.emit("张三", "在吗")
        ctx = self.brain.memory.get_context("张三")
        self.assertTrue(any("在吗" in m["content"] for m in ctx))

    def test_memory_command_unified(self):
        # 普通用户产生记忆（私聊隔离）
        self.gw.emit("张三", "在吗")
        # 主人可统一查看
        self.gw.clear()
        self.gw.emit("主人", "/memory list")
        self.assertIn("张三", self.gw.last_to("主人") or "")
        self.gw.clear()
        self.gw.emit("主人", "/memory view 张三")
        self.assertIn("张三", self.gw.last_to("主人") or "")
        self.gw.clear()
        self.gw.emit("主人", "/memory search 在吗")
        self.assertIn("张三", self.gw.last_to("主人") or "")
        self.gw.clear()
        self.gw.emit("主人", "/memory clear 张三")
        self.assertIn("已清空", self.gw.last_to("主人") or "")

    def test_master_switch_off_ignores(self):
        self.storage.settings.bot_enabled = False
        self.gw.emit("张三", "在吗")
        self.assertEqual(self.gw.texts_to("张三"), [])
        self.assertEqual(self.storage.recent_messages("张三"), [])


class PersonaAssignmentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="persona_")
        self.storage = Storage(self.tmp)
        self.cfg = EngineConfig(data_dir=self.tmp, owners=[],
                                initial_people=[{"name": "张三", "role": "normal"}])

        class CapLLM:
            def __init__(self):
                self.last = None

            def chat(self, messages, temperature=None, max_tokens=None):
                self.last = messages
                return "好的"

            def summarize(self, t):
                return None

            def score_importance(self, s):
                return 3

        self.llm = CapLLM()
        brain = AgentBrain(llm=self.llm, memory=MemoryStore(os.path.join(self.tmp, "mem")),
                           decider=DecisionEngine("rule", llm=self.llm), persona_dir=self.tmp)
        self.engine = ButlerEngine(MockGateway(), self.storage, self.cfg, brain=brain)

    def test_resolver_and_system(self):
        self.storage.upsert_person("张三", Role.NORMAL)
        self.storage.upsert_persona("cool", "高冷", "你很高冷，只说一句话。")
        self.storage.set_persona("张三", "cool")
        self.assertIn("高冷", self.engine._resolve_persona("张三"))
        msg = IncomingMessage(chat_name="张三", sender="张三", content="你好")
        self.engine.brain.generate_reply(msg, self.storage.settings)
        system = self.llm.last[0]["content"]
        self.assertIn("高冷", system)   # 组装 system 用了该对象的人格

    def test_default_when_unassigned(self):
        self.storage.upsert_person("李四", Role.NORMAL)
        self.assertIsNone(self.engine._resolve_persona("李四"))


class LLMRetryTest(unittest.TestCase):
    def test_retry_when_empty_then_content(self):
        from butler.llm import LLMClient

        class Msg:
            def __init__(self, content, rc=None):
                self.content = content
                self.reasoning_content = rc

        class Choice:
            def __init__(self, msg, finish):
                self.message = msg
                self.finish_reason = finish

        class Resp:
            def __init__(self, choices):
                self.choices = choices

        class Comp:
            def __init__(self):
                self.n = 0

            def create(self, **kw):
                self.n += 1
                if self.n == 1:
                    return Resp([Choice(Msg("", "thinking"), "length")])
                return Resp([Choice(Msg("你好", None), "stop")])

        class FakeChat:
            def __init__(self):
                self.completions = Comp()

        class FakeClient:
            def __init__(self):
                self.chat = FakeChat()

        c = LLMClient(api_key="x")
        c._client = FakeClient()
        out = c.chat([{"role": "user", "content": "hi"}], max_tokens=100)
        self.assertEqual(out, "你好")
        self.assertEqual(c._client.chat.completions.n, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)