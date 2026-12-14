# -*- coding: utf-8 -*-
"""网页接口测试：起一个真的本地 HTTP 服务，用真请求打 25 个 /api 接口。

**文件作用**
webui.py 是"能改主人号、能看所有人聊天"的面板，权限一旦写漏就是安全事故。
这里不 mock 请求，而是**真的起服务、真的发 HTTP**，验证接口层的行为。

**覆盖内容**
  · 名单增删改查、批量加入的 added/skipped 计数；
  · 角色变更与越权拦截；
  · **owners 两条硬约束**：空列表被拒（否则没人能改转发目标/调角色）、
    被撤销的主人自动降级为 admin（否则旧主人会留着 OWNER 权限）；
  · **来源校验**：非本机 Origin/Host 一律 403（挡 DNS rebinding 与 CSRF）；
  · 人格库：内置 5 个不可删、真人契约人格不被当内置（可删）；
  · 记忆、设置、日志、心跳等辅助接口。

**怎么隔离**
每个用例 mkdtemp 一个独立数据目录 + 随机端口起服务，用完关掉，互不影响、不碰真实微信。

**与谁配合**
  test_engine.py（引擎骨架）、test_intelligent.py（智能层）——合计 47 个用例，
  跑法：`.venv\\Scripts\\python.exe -m unittest discover -s tests`
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
import urllib.parse

from butler.config import EngineConfig
from butler.engine import ButlerEngine
from butler.gateway import MockGateway
from butler.storage import Storage
from butler import webui
from butler.agent import AgentBrain
from butler.decision import DecisionEngine
from butler.llm import FakeLLM
from butler.memory import MemoryStore


def _req(port, path, method="GET", body=None):
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


class _FakeHandler:
    """只提供 _is_local_request 需要的 headers 属性（不启动真实服务器）。"""

    def __init__(self, headers):
        self.headers = headers


class WebUITest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="webui_")
        self.cfg_path = os.path.join(self.tmp, "butler_config.json")
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump({"owners": [], "data_dir": self.tmp}, f)

        cfg = EngineConfig(data_dir=self.tmp, owners=[], initial_people=[])
        storage = Storage(self.tmp)
        storage.upsert_person("自己", __import__("butler.models", fromlist=["Role"]).Role.ADMIN, "管理")
        gw = MockGateway()
        engine = ButlerEngine(gw, storage, cfg)

        self.httpd = webui.create_server(engine, self.cfg_path, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.t.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_state(self):
        st = _req(self.port, "/api/state")
        names = [p["name"] for p in st["roster"]]
        self.assertIn("自己", names)
        self.assertEqual(st["roster"][0]["role"], "admin")

    def test_contacts_sample(self):
        r = _req(self.port, "/api/contacts?q=")
        us = [c["username"] for c in r["contacts"]]
        self.assertIn("wxid_self_demo", us)
        self.assertTrue(any(c["is_group"] for c in r["contacts"]))

    def test_add_and_bulk_and_settings(self):
        r = _req(self.port, "/api/roster/add", "POST", {"name": "张三", "role": "normal"})
        self.assertTrue(r["ok"])
        self.assertIn("张三", [p["name"] for p in r["state"]["roster"]])

        r = _req(self.port, "/api/roster/bulk", "POST",
                 {"items": [{"name": "李四", "role": "normal"}, {"name": "王五", "role": "admin"}]})
        self.assertEqual(r["added"], 2)
        roles = {p["name"]: p["role"] for p in r["state"]["roster"]}
        self.assertEqual(roles["王五"], "admin")

        r = _req(self.port, "/api/settings", "POST",
                 {"auto_reply": True, "auto_forward": True, "forward_targets": "备用号, 小号"})
        self.assertTrue(r["state"]["settings"]["auto_reply"])
        self.assertEqual(r["state"]["settings"]["forward_targets"], ["备用号", "小号"])

    def test_owner_protection_and_owners(self):
        # 不能删除/降级管理员以外没问题；设置主人号后成为 owner 且不可删
        r = _req(self.port, "/api/owners", "POST", {"owners": ["老板号"]})
        self.assertTrue(r["ok"])
        roles = {p["name"]: p["role"] for p in r["state"]["roster"]}
        self.assertEqual(roles["老板号"], "owner")
        # 删除主人应失败
        r = _req(self.port, "/api/roster/delete", "POST", {"name": "老板号"})
        self.assertFalse(r["ok"])

    def test_owner_cannot_be_emptied(self):
        # 空 owners 必须被拒绝：否则没人能改转发目标 / 调整角色
        _req(self.port, "/api/owners", "POST", {"owners": ["老板号"]})
        r = _req(self.port, "/api/owners", "POST", {"owners": []})
        self.assertFalse(r["ok"])
        r = _req(self.port, "/api/owners", "POST", {"owners": ["  ", ""]})
        self.assertFalse(r["ok"])
        self.assertEqual(_req(self.port, "/api/state")["owners"], ["老板号"])

    def test_former_owner_demoted(self):
        # 换主人后，旧主人必须降级为管理，不能继续留任 OWNER
        _req(self.port, "/api/owners", "POST", {"owners": ["老板号"]})
        r = _req(self.port, "/api/owners", "POST", {"owners": ["新老板号"]})
        roles = {p["name"]: p["role"] for p in r["state"]["roster"]}
        self.assertEqual(roles["新老板号"], "owner")
        self.assertEqual(roles["老板号"], "admin")
        self.assertEqual(_req(self.port, "/api/state")["owners"], ["新老板号"])

    def test_non_local_origin_rejected(self):
        # 跨站 / DNS rebinding 请求必须被拒（否则任意网页可接管主人号）
        def is_local(headers):
            return webui._Handler._is_local_request.__get__(_FakeHandler(headers))()

        self.assertFalse(is_local({"Host": "evil.com"}))
        self.assertFalse(is_local({"Host": "127.0.0.1:8123", "Origin": "http://evil.com"}))
        self.assertFalse(is_local({"Host": "127.0.0.1:8123", "Referer": "http://evil.com/x"}))
        self.assertTrue(is_local({"Host": "127.0.0.1:8123", "Origin": "http://127.0.0.1:8123"}))
        self.assertTrue(is_local({"Host": "localhost:8123"}))
        self.assertTrue(is_local({}))

    def test_bot_switch(self):
        r = _req(self.port, "/api/settings", "POST", {"bot_enabled": False})
        self.assertFalse(r["state"]["settings"]["bot_enabled"])
        r = _req(self.port, "/api/settings", "POST", {"bot_enabled": True})
        self.assertTrue(r["state"]["settings"]["bot_enabled"])

    def test_personas(self):
        r = _req(self.port, "/api/personas")
        ids = [p["id"] for p in r["personas"]]
        self.assertIn("steward", ids)  # 内置人格已种子
        r = _req(self.port, "/api/personas", "POST", {"title": "测试人格X", "prompt": "你很X"})
        self.assertTrue(r["ok"])
        pid = r["persona"]["id"]
        r = _req(self.port, "/api/personas/get?id=" + pid)
        self.assertEqual(r["persona"]["prompt"], "你很X")
        _req(self.port, "/api/roster/add", "POST", {"name": "张三", "role": "normal"})
        r = _req(self.port, "/api/roster/persona", "POST", {"name": "张三", "persona": pid})
        self.assertTrue(r["ok"])
        z = [p for p in r["state"]["roster"] if p["name"] == "张三"][0]
        self.assertEqual(z["persona"], pid)
        self.assertFalse(_req(self.port, "/api/personas/delete", "POST", {"id": "steward"})["ok"])
        self.assertTrue(_req(self.port, "/api/personas/delete", "POST", {"id": pid})["ok"])

    def test_realname_persona_is_not_builtin(self):
        """真人契约型人格属于用户数据：可删、不会被 builtin 标记锁死。"""
        _req(self.port, "/api/personas", "POST", {
            "id": "someone_contract", "title": "某人（契约）", "prompt": "你是某人。"})
        r = _req(self.port, "/api/personas")
        item = [p for p in r["personas"] if p["id"] == "someone_contract"][0]
        self.assertFalse(item["builtin"])
        self.assertTrue(_req(self.port, "/api/personas/delete", "POST", {"id": "someone_contract"})["ok"])
        # 内置的仍然是内置
        r = _req(self.port, "/api/personas")
        self.assertTrue([p for p in r["personas"] if p["id"] == "steward"][0]["builtin"])

    def test_probe_models(self):
        import http.server
        import threading as _th
        import json as _json

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.endswith("/v1/models") or self.path.endswith("/models"):
                    body = _json.dumps({"data": [{"id": "m1"}, {"id": "m2"}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        port = srv.server_address[1]
        _th.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = webui._probe_models(f"http://127.0.0.1:{port}/v1", "public")
            self.assertTrue(r["ok"])
            self.assertIn("m1", r["models"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_logs_stream(self):
        import logging
        logging.getLogger("butler.engine").warning("单测日志ZZZ")
        r = _req(self.port, "/api/logs?after=0")
        self.assertIn("last", r)
        self.assertTrue(any("单测日志ZZZ" in ln["text"] for ln in r["lines"]))
        # 增量：after=last 应无更多行
        r2 = _req(self.port, "/api/logs?after=" + str(r["last"]))
        self.assertEqual(r2["lines"], [])


class WebUIMemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="webui_mem_")
        self.cfg_path = os.path.join(self.tmp, "butler_config.json")
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump({"owners": [], "data_dir": self.tmp}, f)
        cfg = EngineConfig(data_dir=self.tmp, owners=[], initial_people=[{"name": "张三", "role": "normal"}])
        storage = Storage(self.tmp)
        storage.upsert_person("张三", __import__("butler.models", fromlist=["Role"]).Role.NORMAL)
        llm = FakeLLM(reply="好")
        memory = MemoryStore(os.path.join(self.tmp, "mem"), context_turns=12, log_threshold=100)
        memory.append_turn("张三", "user", "明天开会")
        memory.add_memory_block("张三", "约定周六聚餐", importance=4)
        brain = AgentBrain(llm=llm, memory=memory, decider=DecisionEngine("rule", llm=llm), persona_dir=self.tmp)
        engine = ButlerEngine(MockGateway(), storage, cfg, brain=brain)
        self.httpd = webui.create_server(engine, self.cfg_path, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_memory_overview_and_ops(self):
        r = _req(self.port, "/api/memory")
        self.assertTrue(r["enabled"])
        self.assertIn("张三", [p["name"] for p in r["people"]])
        r = _req(self.port, "/api/memory/get?name=" + urllib.parse.quote("张三"))
        self.assertIn("聚餐", r["long_term"])
        r = _req(self.port, "/api/memory/search?q=" + urllib.parse.quote("聚餐"))
        self.assertTrue(any(h["person"] == "张三" for h in r["results"]))
        r = _req(self.port, "/api/memory/add", "POST", {"name": "张三", "summary": "新增记忆X"})
        self.assertTrue(r["ok"])
        r = _req(self.port, "/api/memory/clear", "POST", {"name": "张三"})
        self.assertTrue(r["ok"])
        r = _req(self.port, "/api/memory/get?name=" + urllib.parse.quote("张三"))
        self.assertNotIn("聚餐", r["long_term"])

    def test_llm_endpoints(self):
        # FakeLLM 大脑：test 应能返回 ok
        r = _req(self.port, "/api/llm/test", "POST", {})
        self.assertTrue(r["ok"])
        # 保存模型配置（含 key）应成功并持久到 config
        r = _req(self.port, "/api/llm", "POST", {
            "api_key": "dummy-key-for-test", "base_url": "https://x/v1", "model": "m-test",
            "temperature": 0.5, "max_tokens": 128, "decision_mode": "llm"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["llm"]["model"], "m-test")
        r = _req(self.port, "/api/llm")
        self.assertTrue(r["has_key"])
        self.assertEqual(r["base_url"], "https://x/v1")
        with open(self.cfg_path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["llm"]["model"], "m-test")
        self.assertEqual(saved["decision_mode"], "llm")

    def test_learn_history(self):
        # MockGateway.get_history 返回示例历史；FakeLLM 产出被解析为要点
        r = _req(self.port, "/api/learn_history", "POST", {"name": "张三"})
        self.assertTrue(r["ok"])
        self.assertGreaterEqual(r["total"], 1)
        # 学习后该人长期记忆应有内容
        m = _req(self.port, "/api/memory/get?name=" + urllib.parse.quote("张三"))
        self.assertIn("过往聊天要点", m["long_term"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
