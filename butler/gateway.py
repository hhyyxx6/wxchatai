# -*- coding: utf-8 -*-
"""微信收发网关：把底层 wechatauto 的 UIA 操作封装成统一的收发接口。

**文件作用**
全项目唯一直接驱动微信客户端的模块。上层（engine/agent/webui）只认
BaseGateway 的方法签名，不关心底下是真实微信还是假数据。

**包含内容**
  BaseGateway          抽象接口
  WechatautoGateway    真实微信：连接、注册监听、发文本、发文件、列会话/群、搜联系人、读历史
  MockGateway          离线假网关：给单元测试和 --mock 演示用，完全不碰微信

**底层依赖到的 wechatauto 能力**（方法名与官方示例一致）
  连接        WeChat()，读 .nickname 拿机器人昵称
  收信        AddListenChat(昵称, 回调) + StartListening()；回调签名 callback(msg, chat)，
              msg 提供 is_self / attr / type / content / sender
  发信        SendMsg(text, 昵称)
  发文件      SendFiles(filepath, 昵称)
  激活窗口    ChatWith(昵称)

**两个实现细节**
  · send_text 会检查底层返回 `status == "成功"`，失败向上抛，避免"以为发出去了其实没发"；
  · UIA 有线程亲和性——所有微信调用必须在同一线程，webui 因此用单线程 HTTPServer。

**与谁配合**
  engine.py 持有网关实例做收发；main.py 按 --mock 决定注入哪个；
  webui.py 用 list_sessions / search_contacts 填通讯录页面。
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Iterable, List, Optional, Tuple

from .models import IncomingMessage

logger = logging.getLogger(__name__)

MessageHandler = Callable[[IncomingMessage], None]


class BaseGateway:
    """网关接口。子类实现 connect / listen / send_text / send_file。"""

    nickname: str = ""

    def connect(self) -> str:
        raise NotImplementedError

    def listen(self, chat_names: Iterable[str], on_message: MessageHandler) -> None:
        raise NotImplementedError

    def send_text(self, text: str, who: str) -> bool:
        raise NotImplementedError

    def send_file(self, filepath: str, who: str) -> bool:
        raise NotImplementedError

    def list_candidates(self, q: str = "") -> List[dict]:
        """枚举可选联系人/会话/群（供 WebUI 选人）。默认空实现。"""
        return []

    def get_history(self, name: str, days: int = 30, max_count: int = 20000) -> List[dict]:
        """读取与某人/群最近 days 天的历史消息（升序）。默认空实现。"""
        return []

    def stop(self) -> None:  # 可选实现
        pass


class WechatautoGateway(BaseGateway):
    """真实网关：直接驱动 wechatauto（与 wxchatai-master/bot.py 用法一致）。"""

    def __init__(self) -> None:
        self._wx = None
        self.nickname = ""

    def connect(self) -> str:
        from wechatauto import WeChat  # 延迟导入，避免无微信环境下无法做单元测试

        self._wx = WeChat()
        self.nickname = getattr(self._wx, "nickname", "") or ""
        logger.info("微信连接成功，机器人昵称: %s", self.nickname)
        return self.nickname

    def listen(self, chat_names: Iterable[str], on_message: MessageHandler) -> None:
        assert self._wx is not None, "请先调用 connect()"

        def make_cb(name: str):
            def _cb(msg, chat):
                try:
                    # 跳过自己发出的消息
                    if getattr(msg, "is_self", False) or getattr(msg, "attr", "") == "self":
                        return
                    mtype = getattr(msg, "type", "text") or "text"
                    content = getattr(msg, "content", "") or ""
                    if not content and mtype not in ("image", "emotion"):
                        return
                    if mtype in ("system", "time"):
                        return
                    sender = getattr(msg, "sender", "") or name
                    is_group = str(getattr(chat, "_wxid", "")).endswith("@chatroom")
                    on_message(
                        IncomingMessage(
                            chat_name=name,
                            sender=sender,
                            content=content,
                            msg_type=mtype,
                            is_group=is_group,
                            raw=msg,
                        )
                    )
                except Exception as e:  # 单条消息异常不能中断监听
                    logger.error("消息回调处理失败: %s", e)

            return _cb

        for name in chat_names:
            try:
                self._wx.AddListenChat(name, make_cb(name))
                logger.info("已注册监听: %s", name)
            except Exception as e:
                logger.error("注册监听失败[%s]: %s", name, e)

        try:
            self._wx.StartListening()
            logger.info("已启动微信消息监听")
        except Exception as e:
            logger.error("启动监听失败: %s", e)

    def send_text(self, text: str, who: str) -> bool:
        try:
            result = self._wx.SendMsg(text, who)
            ok = True
            if isinstance(result, dict):
                ok = result.get("status") == "成功"
            elif isinstance(result, bool):
                ok = result
            logger.info("发送文本 -> %s: %s (ok=%s)", who, text, ok)
            return ok
        except Exception as e:
            logger.error("发送文本失败[%s]: %s", who, e)
            return False

    def send_file(self, filepath: str, who: str) -> bool:
        try:
            self._wx.SendFiles(filepath=filepath, who=who)
            logger.info("发送文件 -> %s: %s", who, filepath)
            return True
        except Exception as e:
            logger.error("发送文件失败[%s]: %s", who, e)
            return False

    # ----------------------------------------------------- 通讯录枚举（WebUI）
    def _ensure_connected(self):
        if self._wx is None:
            self.connect()
        return self._wx

    def _cand(self, username: str, name: str = "", is_group=None):
        is_group = str(username).endswith("@chatroom") if is_group is None else is_group
        return {"username": username, "name": name or username, "is_group": bool(is_group)}

    def list_sessions(self, limit: int = 50) -> List[dict]:
        wx = self._ensure_connected()
        out = {}
        try:
            for s in wx.GetSession():
                uname = getattr(s, "username", "") or getattr(s, "name", "")
                name = getattr(s, "name", "") or uname
                if uname:
                    out[uname] = self._cand(uname, name)
        except Exception as e:
            logger.error("枚举会话失败: %s", e)
        return list(out.values())

    def list_groups(self) -> List[dict]:
        wx = self._ensure_connected()
        groups = []
        try:
            db = getattr(wx, "_db", None)
            if db is not None:
                for g in db.get_groups():
                    groups.append({
                        "username": g.get("username", ""),
                        "name": g.get("name", "") or g.get("username", ""),
                        "is_group": True,
                        "member_count": g.get("member_count", 0),
                    })
        except Exception as e:
            logger.error("枚举群聊失败: %s", e)
        return groups

    def search_contacts(self, q: str = "") -> List[dict]:
        wx = self._ensure_connected()
        res = {}
        try:
            db = getattr(wx, "_db", None)
            if db is not None:
                for c in db.search_contact(q or ""):
                    u = c.get("username", "")
                    if not u:
                        continue
                    name = c.get("remark") or c.get("nick_name") or u
                    item = self._cand(u, name)
                    item["nick_name"] = c.get("nick_name")
                    item["remark"] = c.get("remark")
                    res[u] = item
        except Exception as e:
            logger.error("搜索联系人失败: %s", e)
        return list(res.values())

    def list_candidates(self, q: str = "") -> List[dict]:
        """合并：最近会话 + 全部群 + （有关键字时）联系人搜索结果。"""
        cand = {}
        for item in self.list_sessions():
            cand[item["username"]] = item
        for item in self.list_groups():
            cand[item["username"]] = item
        if q:
            for item in self.search_contacts(q):
                cand[item["username"]] = item
        return list(cand.values())

    def get_history(self, name: str, days: int = 30, max_count: int = 20000) -> List[dict]:
        """读取与 name 最近 days 天的历史消息（升序）。

        days<=0 表示尽量多读；max_count<=0 表示不设条数上限（读满时间窗）。
        name 可为显示名/备注/昵称/wxid；先反查 wxid，再读该会话消息。
        """
        wx = self._ensure_connected()
        db = getattr(wx, "_db", None)
        if db is None:
            return []
        uname = name
        try:
            hits = db.search_contact(name) or []
            for h in hits:
                if name in (h.get("nick_name"), h.get("remark")) or h.get("username") == name:
                    uname = h.get("username") or name
                    break
        except Exception as e:
            logger.error("反查会话失败[%s]: %s", name, e)
        self_wxid = ""
        try:
            self_wxid = (db.get_self_info() or {}).get("username", "")
        except Exception:
            pass
        cutoff = (time.time() - days * 86400) if (days and days > 0) else 0
        page = 2000
        offset = 0
        collected = []
        try:
            while True:
                rows = db.get_messages(uname, limit=page, offset=offset) or []
                if not rows:
                    break
                stop = False
                for r in rows:
                    ct = r.get("create_time", 0) or 0
                    if cutoff and ct and ct < cutoff:
                        stop = True
                        break
                    collected.append(r)
                offset += len(rows)
                if stop or (max_count and len(collected) >= max_count) or len(rows) < page:
                    break
        except Exception as e:
            logger.error("读取历史失败[%s]: %s", name, e)
            if not collected:
                return []
        if max_count and len(collected) > max_count:
            collected = collected[:max_count]
        collected.reverse()  # get_messages 为降序 → 升序（旧→新）
        out = []
        for r in collected:
            su = r.get("sender_username", "") or ""
            is_self = bool(self_wxid and su == self_wxid)
            out.append({
                "create_time": r.get("create_time", 0),
                "is_self": is_self,
                "type": r.get("type", ""),
                "text": r.get("content", "") or "",
            })
        return out


class MockGateway(BaseGateway):
    """开发/测试网关：不连接微信，记录所有发出的消息，可手动注入入站消息。"""

    def __init__(self, nickname: str = "管家Bot") -> None:
        self.nickname = nickname
        self.sent: List[Tuple[str, str]] = []   # [(who, text)]
        self._handler: Optional[MessageHandler] = None
        self.listening = False

    def connect(self) -> str:
        logger.info("[MOCK] 已连接，机器人昵称: %s", self.nickname)
        return self.nickname

    def listen(self, chat_names: Iterable[str], on_message: MessageHandler) -> None:
        self._handler = on_message
        self.listening = True
        logger.info("[MOCK] 开始监听: %s", list(chat_names))

    def send_text(self, text: str, who: str) -> bool:
        self.sent.append((who, text))
        logger.info("[MOCK] -> %s: %s", who, text)
        return True

    def send_file(self, filepath: str, who: str) -> bool:
        self.sent.append((who, f"<file>{filepath}"))
        return True

    def list_candidates(self, q: str = "") -> List[dict]:
        """演示用假通讯录。"""
        sample = [
            {"username": "wxid_self_demo", "name": "自己", "is_group": False, "remark": "自己"},
            {"username": "wxid_zhangsan", "name": "张三", "is_group": False},
            {"username": "wxid_lisi", "name": "李四", "is_group": False},
            {"username": "wxid_wangwu", "name": "王五", "is_group": False},
            {"username": "123@chatroom", "name": "项目讨论群", "is_group": True, "member_count": 8},
        ]
        if q:
            sample = [c for c in sample if q in (c.get("name") or "") or q in (c.get("username") or "")]
        return sample

    def get_history(self, name: str, days: int = 30, max_count: int = 20000) -> List[dict]:
        """演示用假历史。"""
        base = [
            ("对方", "在吗"),
            ("我", "在的 咋了"),
            ("对方", "明天下午三点开会 你来吗"),
            ("我", "要得"),
            ("对方", "记得带电脑"),
        ]
        return [{"create_time": i, "is_self": w == "我", "type": "文本", "text": t}
                for i, (w, t) in enumerate(base)]

    # ------------------------------ 测试辅助 ------------------------------
    def emit(self, chat_name: str, content: str, sender: Optional[str] = None,
             msg_type: str = "text") -> None:
        """向引擎注入一条"收到"的消息。"""
        if not self._handler:
            raise RuntimeError("尚未 listen()，无法注入消息")
        self._handler(
            IncomingMessage(
                chat_name=chat_name,
                sender=sender or chat_name,
                content=content,
                msg_type=msg_type,
            )
        )

    def last_to(self, who: str) -> Optional[str]:
        for w, t in reversed(self.sent):
            if w == who:
                return t
        return None

    def texts_to(self, who: str) -> List[str]:
        return [t for w, t in self.sent if w == who]

    def clear(self) -> None:
        self.sent.clear()
