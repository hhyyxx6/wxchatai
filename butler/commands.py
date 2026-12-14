# -*- coding: utf-8 -*-
"""微信指令：解析 /xxx 文本、做权限校验、调用对应处理函数并返回回复文本。

**文件作用**
给主人和管员一个"不开电脑也能管机器人"的入口——直接在微信里发 /view、/forward 等。
每条指令都声明自己属于哪个 permissions.Action，路由时统一判权，越权统一回
「你没有执行该指令的权限。」，处理函数抛异常则包成「指令执行失败：…」返回，不中断监听。

**与 engine 的分工**
engine 只负责判断"这条是不是指令、该不该进路由"，具体解析与执行都在这里。
指令只对 OWNER / ADMIN 开放；普通指定人发以 / 开头的话也只会被当成普通消息归档。

**指令一览**（默认前缀 "/"，可改 command_prefix；括号内为中文别名）
  通用
    /help   (帮助)              查看可用指令
    /status (状态)              查看机器人状态与当前设置
    /list   (名单)              查看名单及角色
    /ping                       连通性测试
  消息查看与回复/转发
    /view    (查看) <昵称> [条数]     看某指定人最近消息，默认 settings.max_view 条
    /reply   (回复) <昵称> <内容>     以机器人身份向该指定人回话
    /forward (转发) <昵称> [条数]     把该人最近消息转发到主人其他号
  机器人设置
    /autoreply on|off           自动回复开关
    /autoforward on|off         自动转发开关
    /target add|del <账号> | list    维护转发目标（仅主人，Action.SET_TARGET）
    /set <键> <值>              改 reply_template / forward_header / quiet_start / quiet_end
  名单管理
    /add <昵称> [normal|admin]  添加指定人（升为 admin 仅主人）
    /del <昵称>                 删除指定人
    /role <昵称> normal|admin   调整角色（仅主人，Action.SET_ROLE）
  记忆管理（Action.VIEW_MEMORY，管理及以上）
    /memory (记忆) list | view <昵称> | search <词> | clear <昵称> | add <昵称> <内容>

**与谁配合**
  permissions.can 判权；storage 读写名单与设置；memory 处理 /memory；
  engine 负责把返回的字符串真正发回微信会话。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .models import Role
from .permissions import Action, can

Handler = Callable[..., str]


@dataclass
class Command:
    name: str
    action: Action
    handler: Handler
    usage: str
    desc: str
    aliases: List[str] = None


# --------------------------------------------------------------------- 工具
def _parse_role(token: str) -> Optional[Role]:
    token = (token or "").strip().lower()
    mapping = {
        "normal": Role.NORMAL, "普通": Role.NORMAL, "n": Role.NORMAL,
        "admin": Role.ADMIN, "管理": Role.ADMIN, "a": Role.ADMIN,
    }
    return mapping.get(token)


def _is_owner(role: Role) -> bool:
    return role == Role.OWNER


# --------------------------------------------------------------------- 处理器
def cmd_help(engine, sender, role, args) -> str:
    lines = ["【管家指令】"]
    for c in engine.router.all_commands():
        # 仅展示当前角色可用的指令
        if not can(role, c.action):
            continue
        lines.append(f"{c.usage}  —  {c.desc}")
    if len(lines) == 1:
        lines.append("你当前没有可用指令。")
    return "\n".join(lines)


def cmd_ping(engine, sender, role, args) -> str:
    return f"pong（机器人昵称：{engine.gateway.nickname or '未知'}）"


def cmd_status(engine, sender, role, args) -> str:
    s = engine.settings
    targets = "、".join(s.forward_targets) if s.forward_targets else "（未设置）"
    return (
        "【机器人状态】\n"
        f"自动回复：{'开' if s.auto_reply else '关'}\n"
        f"自动转发：{'开' if s.auto_forward else '关'}\n"
        f"转发目标：{targets}\n"
        f"免打扰：{s.quiet_start} ~ {s.quiet_end}\n"
        f"名单人数：{len(engine.storage.list_people())}"
    )


def cmd_list(engine, sender, role, args) -> str:
    people = engine.storage.list_people()
    if not people:
        return "名单为空。"
    label = {Role.OWNER: "主人", Role.ADMIN: "管理", Role.NORMAL: "普通"}
    lines = ["【名单】"]
    for p in people:
        remark = f"（{p.remark}）" if p.remark else ""
        lines.append(f"- {p.name} [{label.get(p.role, p.role.value)}]{remark}")
    return "\n".join(lines)


def cmd_view(engine, sender, role, args) -> str:
    if not args:
        return "用法：/view <昵称> [条数]"
    name = args[0]
    n = engine.settings.max_view
    if len(args) > 1:
        try:
            n = max(1, min(int(args[1]), 100))
        except ValueError:
            return "条数需为数字。"
    if engine.storage.role_of(name) == Role.UNKNOWN:
        return f"「{name}」不在名单中。"
    msgs = engine.storage.recent_messages(name, n)
    if not msgs:
        return f"「{name}」暂无归档消息。"
    body = "\n".join(m.display() for m in msgs)
    return f"【{name} 最近 {len(msgs)} 条】\n{body}"


def cmd_reply(engine, sender, role, args) -> str:
    if len(args) < 2:
        return "用法：/reply <昵称> <内容>"
    name, content = args[0], " ".join(args[1:])
    if engine.storage.role_of(name) == Role.UNKNOWN:
        return f"「{name}」不在名单中，不能回复。"
    ok = engine.gateway.send_text(content, name)
    return f"已向「{name}」发送：{content}" if ok else f"向「{name}」发送失败。"


def cmd_forward(engine, sender, role, args) -> str:
    if not args:
        return "用法：/forward <昵称> [条数]"
    name = args[0]
    n = 10
    if len(args) > 1:
        try:
            n = max(1, min(int(args[1]), 100))
        except ValueError:
            return "条数需为数字。"
    targets = engine.settings.forward_targets
    if not targets:
        return "尚未设置转发目标，请主人用 /target add <账号> 添加。"
    msgs = engine.storage.recent_messages(name, n)
    if not msgs:
        return f"「{name}」暂无归档消息可转发。"
    ok_count = engine.forward_batch(msgs, targets)
    return f"已将「{name}」最近 {len(msgs)} 条转发到 {len(targets)} 个目标（成功 {ok_count}）。"


def cmd_autoreply(engine, sender, role, args) -> str:
    if not args or args[0] not in ("on", "off", "开", "关"):
        return "用法：/autoreply on|off"
    engine.settings.auto_reply = args[0] in ("on", "开")
    engine.storage.save_settings()
    return f"自动回复已{'开启' if engine.settings.auto_reply else '关闭'}。"


def cmd_autoforward(engine, sender, role, args) -> str:
    if not args or args[0] not in ("on", "off", "开", "关"):
        return "用法：/autoforward on|off"
    engine.settings.auto_forward = args[0] in ("on", "开")
    engine.storage.save_settings()
    return f"自动转发已{'开启' if engine.settings.auto_forward else '关闭'}。"


def cmd_target(engine, sender, role, args) -> str:
    if not args:
        return "用法：/target add|del <账号> 或 /target list"
    sub = args[0].lower()
    targets = engine.settings.forward_targets
    if sub == "list":
        return "转发目标：" + ("、".join(targets) if targets else "（未设置）")
    if sub in ("add", "del") and len(args) >= 2:
        acct = args[1]
        if sub == "add":
            if acct in targets:
                return f"「{acct}」已在转发目标中。"
            targets.append(acct)
        else:
            if acct not in targets:
                return f"「{acct}」不在转发目标中。"
            targets.remove(acct)
        engine.storage.save_settings()
        return f"转发目标已更新：{'、'.join(targets) if targets else '（空）'}"
    return "用法：/target add|del <账号> 或 /target list"


def cmd_add(engine, sender, role, args) -> str:
    if not args:
        return "用法：/add <昵称> [normal|admin]"
    name = args[0]
    target_role = _parse_role(args[1]) if len(args) > 1 else Role.NORMAL
    if target_role is None:
        return "角色只能是 normal 或 admin。"
    if target_role == Role.ADMIN and not _is_owner(role):
        return "只有主人可以把指定人设为管理员。"
    existing = engine.storage.get_person(name)
    if existing:
        return f"「{name}」已在名单中（当前角色：{existing.role.value}）。"
    engine.storage.upsert_person(name, target_role, remark="")
    return f"已添加「{name}」为{('管理' if target_role == Role.ADMIN else '普通')}。"


def cmd_del(engine, sender, role, args) -> str:
    if not args:
        return "用法：/del <昵称>"
    name = args[0]
    person = engine.storage.get_person(name)
    if not person:
        return f"「{name}」不在名单中。"
    if person.role == Role.OWNER:
        return "不能删除主人账号。"
    if person.role == Role.ADMIN and not _is_owner(role):
        return "只有主人可以删除管理员。"
    engine.storage.remove_person(name)
    return f"已从名单移除「{name}」。"


def cmd_role(engine, sender, role, args) -> str:
    if len(args) < 2:
        return "用法：/role <昵称> normal|admin"
    name = args[0]
    new_role = _parse_role(args[1])
    if new_role is None:
        return "角色只能是 normal 或 admin。"
    person = engine.storage.get_person(name)
    if not person:
        return f"「{name}」不在名单中。"
    if person.role == Role.OWNER or new_role == Role.OWNER:
        return "不能调整主人的角色。"
    engine.storage.set_role(name, new_role)
    return f"已将「{name}」角色调整为{('管理' if new_role == Role.ADMIN else '普通')}。"


_SET_KEYS = {"reply_template", "forward_header", "quiet_start", "quiet_end"}


def cmd_set(engine, sender, role, args) -> str:
    if len(args) < 2:
        return "用法：/set <键> <值>\n可设：reply_template / forward_header / quiet_start / quiet_end"
    key, value = args[0], " ".join(args[1:])
    if key not in _SET_KEYS:
        return f"不支持设置「{key}」。可设：{' / '.join(sorted(_SET_KEYS))}"
    setattr(engine.settings, key, value)
    engine.storage.save_settings()
    return f"已设置 {key} = {value}"


def cmd_memory(engine, sender, role, args) -> str:
    """统一查看/检索/管理所有人记忆（私聊隔离，管理员可统一查看）。"""
    brain = getattr(engine, "brain", None)
    mem = getattr(brain, "memory", None) if brain else None
    if mem is None:
        return "记忆模块未启用。"
    names = [p.name for p in engine.storage.list_people()]
    sub = (args[0].lower() if args else "list")

    if sub in ("list", "列表"):
        if not names:
            return "名单为空。"
        lines = ["【记忆总览】（私聊隔离，管理员统一查看）"]
        for name in names:
            st = mem.stats(name)
            if st["blocks"] or st["context_turns"] or st["pending"]:
                lines.append(
                    f"- {name}: 长期{st['blocks']}段/{st['long_term_chars']}字，"
                    f"短期{st['context_turns']}轮，待总结{st['pending']}条"
                )
            else:
                lines.append(f"- {name}: （暂无记忆）")
        return "\n".join(lines)

    if sub in ("view", "查看", "get"):
        if len(args) < 2:
            return "用法：/memory view <昵称>"
        name = args[1]
        if engine.storage.role_of(name) == Role.UNKNOWN and name not in mem.people_with_memory():
            return f"「{name}」不在名单且无记忆。"
        st = mem.stats(name)
        lt = mem.get_long_term(name, max_chars=2000)
        head = f"【{name} 记忆】长期{st['blocks']}段，短期{st['context_turns']}轮，待总结{st['pending']}条"
        return head + ("\n" + lt if lt else "\n（暂无长期记忆，累计对话达阈值后自动生成）")

    if sub in ("search", "搜索", "find"):
        if len(args) < 2:
            return "用法：/memory search <关键词>"
        kw = " ".join(args[1:])
        hits = []
        for name in names:
            hits.extend(mem.search(name, kw))
        if not hits:
            return f"未找到含「{kw}」的记忆。"
        lines = [f"【记忆检索：{kw}】命中 {len(hits)} 条"]
        for h in hits[:40]:
            lines.append(f"- [{h['person']}·{h['where']}] {h['snippet']}")
        return "\n".join(lines)

    if sub in ("clear", "清空", "删除"):
        if len(args) < 2:
            return "用法：/memory clear <昵称>"
        name = args[1]
        mem.clear(name)
        return f"已清空「{name}」的全部记忆。"

    if sub in ("add", "添加", "记"):
        if len(args) < 3:
            return "用法：/memory add <昵称> <内容>"
        name, content = args[1], " ".join(args[2:])
        mem.add_memory_block(name, content, importance=3)
        return f"已为「{name}」添加一条记忆。"

    return "用法：/memory list | view <昵称> | search <词> | clear <昵称> | add <昵称> <内容>"


# --------------------------------------------------------------------- 路由
class CommandRouter:
    def __init__(self) -> None:
        self._commands: Dict[str, Command] = {}
        self._aliases: Dict[str, str] = {}
        self._register_defaults()

    def _register_defaults(self) -> None:
        specs = [
            Command("help", Action.HELP, cmd_help, "/help", "查看可用指令", ["帮助"]),
            Command("ping", Action.HELP, cmd_ping, "/ping", "连通性测试"),
            Command("status", Action.VIEW_STATUS, cmd_status, "/status", "查看机器人状态与设置", ["状态"]),
            Command("list", Action.LIST_ROSTER, cmd_list, "/list", "查看名单", ["名单"]),
            Command("view", Action.VIEW_MESSAGES, cmd_view, "/view <昵称> [条数]", "查看指定人消息", ["查看"]),
            Command("reply", Action.REPLY, cmd_reply, "/reply <昵称> <内容>", "向指定人回复", ["回复"]),
            Command("forward", Action.FORWARD, cmd_forward, "/forward <昵称> [条数]", "转发指定人消息到主人其他号", ["转发"]),
            Command("autoreply", Action.SET_SETTING, cmd_autoreply, "/autoreply on|off", "自动回复开关"),
            Command("autoforward", Action.SET_SETTING, cmd_autoforward, "/autoforward on|off", "自动转发开关"),
            Command("target", Action.SET_TARGET, cmd_target, "/target add|del <账号>|list", "维护转发目标（仅主人）"),
            Command("set", Action.SET_SETTING, cmd_set, "/set <键> <值>", "修改文本类设置"),
            Command("add", Action.ADD_PERSON, cmd_add, "/add <昵称> [normal|admin]", "添加指定人"),
            Command("del", Action.DEL_PERSON, cmd_del, "/del <昵称>", "删除指定人"),
            Command("role", Action.SET_ROLE, cmd_role, "/role <昵称> normal|admin", "调整角色（仅主人）"),
            Command("memory", Action.VIEW_MEMORY, cmd_memory,
                    "/memory list|view <昵称>|search <词>|clear <昵称>|add <昵称> <内容>",
                    "统一查看/管理所有人记忆（管理）", ["记忆"]),
        ]
        for c in specs:
            self._commands[c.name] = c
            for a in (c.aliases or []):
                self._aliases[a] = c.name

    def all_commands(self) -> List[Command]:
        return list(self._commands.values())

    def is_command(self, text: str, prefix: str = "/") -> bool:
        return bool(text) and text.lstrip().startswith(prefix)

    def route(self, text: str, role: Role, sender: str, engine, prefix: str = "/") -> str:
        raw = text.lstrip()
        if not raw.startswith(prefix):
            return ""
        body = raw[len(prefix):].strip()
        if not body:
            return cmd_help(engine, sender, role, [])
        parts = body.split()
        name = parts[0].lower()
        name = self._aliases.get(name, name)
        args = parts[1:]

        cmd = self._commands.get(name)
        if not cmd:
            return f"未知指令「{parts[0]}」，输入 {prefix}help 查看可用指令。"

        if not can(role, cmd.action):
            return "你没有执行该指令的权限。"

        try:
            return cmd.handler(engine, sender, role, args)
        except Exception as e:  # 单个指令异常不能影响整体
            return f"指令执行失败：{e}"
