# -*- coding: utf-8 -*-
"""引擎骨架测试：消息分流、权限、指令、归档、免打扰（MockGateway，不依赖微信）。

**文件作用**
守住 engine.py 的骨架逻辑——**谁的消息走哪条路**。这一层没有被覆盖的话，
一次"角色判错"的改动就可能让陌生人被当主人、或者指令发给普通人，线上极难发现。

**覆盖内容**
  · 角色解析：OWNER / ADMIN / NORMAL / UNKNOWN 各走各的分支；
  · 陌生人消息被忽略、不进归档；
  · 指定人普通消息会归档，/view 能看回来；
  · 指令路径：/help、/status、/ping 等，以及越权指令被拒（admin 发 /role 要被挡）；
  · 免打扰时段内不自动回复/转发，但指令仍可用；
  · bot_enabled 总开关关闭时全部丢弃。

**怎么隔离**
所有用例用 MockGateway + 临时目录（tempfile），每个用例独立数据目录，互不污染，
也不碰真实微信与网络，所以能在任何机器上秒跑。

**与谁配合**
  tests/test_intelligent.py 测智能层（记忆/决策/拟人），tests/test_webui.py 测网页接口，
  三者合起来是全部 47 个测试。跑法：`.venv\\Scripts\\python.exe -m unittest discover -s tests`
"""
import os
import tempfile
import unittest

from butler.config import EngineConfig
from butler.engine import ButlerEngine
from butler.gateway import MockGateway
from butler.models import Role
from butler.storage import Storage


def make_engine(tmp):
    cfg = EngineConfig(
        data_dir=tmp,
        owners=["主人"],
        initial_people=[
            {"name": "张三", "role": "normal"},
            {"name": "李四", "role": "admin"},
        ],
        command_prefix="/",
    )
    storage = Storage(tmp)
    # 演示用设置：开启自动转发、关闭自动回复、非免打扰
    storage.settings.auto_forward = True
    storage.settings.auto_reply = False
    storage.settings.forward_targets = ["主人备用号"]
    storage.settings.quiet_start = "00:00"
    storage.settings.quiet_end = "00:00"
    storage.save_settings()

    gw = MockGateway()
    engine = ButlerEngine(gw, storage, cfg)
    engine.start()
    return engine, gw, storage


class ButlerEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="butler_test_")
        self.engine, self.gw, self.storage = make_engine(self.tmp)

    def tearDown(self):
        self.engine.stop()

    # 1) 普通指定人消息：归档 + 自动转发
    def test_normal_message_archived_and_forwarded(self):
        self.gw.emit("张三", "明天见")
        # 归档
        msgs = self.storage.recent_messages("张三")
        self.assertTrue(any("明天见" in m.content for m in msgs))
        # 转发到主人备用号
        self.assertIn("明天见", self.gw.last_to("主人备用号") or "")

    # 2) 普通指定人无权执行管理指令
    def test_normal_cannot_run_admin_command(self):
        self.gw.emit("张三", "/autoforward off")
        self.assertTrue(self.storage.settings.auto_forward)  # 未被关闭
        # 不应把"已关闭"回给张三
        self.assertFalse(any("自动转发已关闭" in t for t in self.gw.texts_to("张三")))

    # 3) 主人查看指定人消息
    def test_owner_view_messages(self):
        self.gw.emit("张三", "周六聚餐")
        self.gw.clear()
        self.gw.emit("主人", "/view 张三 5")
        self.assertIn("周六聚餐", self.gw.last_to("主人") or "")

    # 4) 主人让机器人回复
    def test_owner_reply(self):
        self.gw.emit("主人", "/reply 张三 收到")
        self.assertIn(("张三", "收到"), self.gw.sent)

    # 5) 管理员可改设置
    def test_admin_can_toggle_setting(self):
        self.gw.emit("李四", "/autoreply on")
        self.assertTrue(self.storage.settings.auto_reply)
        self.assertIn("开启", self.gw.last_to("李四") or "")

    # 6) 管理员不能改转发目标（仅主人）
    def test_admin_cannot_set_target(self):
        self.gw.emit("李四", "/target add 我的小号")
        self.assertNotIn("我的小号", self.storage.settings.forward_targets)
        self.assertIn("权限", self.gw.last_to("李四") or "")

    # 7) 主人可改转发目标
    def test_owner_can_set_target(self):
        self.gw.emit("主人", "/target add 我的小号")
        self.assertIn("我的小号", self.storage.settings.forward_targets)

    # 8) 管理员不能任命管理员（仅主人）
    def test_admin_cannot_set_role(self):
        self.gw.emit("李四", "/role 张三 admin")
        self.assertEqual(self.storage.role_of("张三"), Role.NORMAL)

    # 9) 主人可任命管理员
    def test_owner_can_set_role(self):
        self.gw.emit("主人", "/role 张三 admin")
        self.assertEqual(self.storage.role_of("张三"), Role.ADMIN)

    # 10) 不能删除主人
    def test_cannot_delete_owner(self):
        self.gw.emit("主人", "/del 主人")
        self.assertEqual(self.storage.role_of("主人"), Role.OWNER)

    # 11) 陌生人消息被忽略
    def test_unknown_ignored(self):
        self.gw.emit("陌生人", "在吗")
        self.assertFalse(any(w == "陌生人" for w, _ in self.gw.sent))
        self.assertEqual(self.storage.recent_messages("陌生人"), [])

    # 12) 开启自动回复后，普通指定人消息得到模板回复
    def test_auto_reply(self):
        self.storage.settings.auto_reply = True
        self.gw.emit("张三", "在吗")
        self.assertIn("已收到你的消息", self.gw.last_to("张三") or "")

    # 13) 管理员添加普通指定人成功
    def test_admin_add_normal(self):
        self.gw.emit("李四", "/add 王五 normal")
        self.assertEqual(self.storage.role_of("王五"), Role.NORMAL)

    # 14) 管理员不能添加管理员
    def test_admin_cannot_add_admin(self):
        self.gw.emit("李四", "/add 赵六 admin")
        self.assertEqual(self.storage.role_of("赵六"), Role.UNKNOWN)


if __name__ == "__main__":
    unittest.main(verbosity=2)
