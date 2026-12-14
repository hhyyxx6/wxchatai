# -*- coding: utf-8 -*-
"""权限矩阵：把「谁能干什么」集中成一张表，全项目只在这里判权。

**文件作用**
不在各处散写 `if role == "owner"`。这里声明 13 个 Action 各自需要的最低角色，
所有入口（commands.py 的指令路由、webui.py 的网页接口）都调 `can()` 做同一套判断。

**分级规则**
  角色优先级 OWNER > ADMIN > NORMAL > UNKNOWN（数值来自 models.ROLE_RANK）
  ACTION_MIN_ROLE  13 个动作的默认门槛都是 ADMIN——即「指定人」默认只能被看/被回/被转发，
                   管理动作只给管理员及以上
  OWNER_ONLY       仅主人可做的两个动作，防止管理员自我加冕：
      · SET_ROLE    调整他人角色（含把别人升成 admin）
      · SET_TARGET  维护转发目标（主人自己的其他号）
  `can(role, action)` = role 的数值 ≥ 该 action 的最低要求；OWNER_ONLY 直接要求 OWNER。

**为什么管理员权限要卡在 SET_ROLE 上**
否则一个 admin 就能把自己提成 owner，或者把同伙提成 admin，分级形同虚设。

**与谁配合**
  models.Role / ROLE_RANK 提供取值；
  commands.py 每条 Command 声明自己属于哪个 Action，路由时统一校验；
  webui.py 的 owners 相关接口另有「仅本机 + 至少保留一个主人」的额外约束（见 webui._save_owners）。
"""
from __future__ import annotations

from enum import Enum

from .models import Role, ROLE_RANK


class Action(str, Enum):
    HELP = "help"
    VIEW_MESSAGES = "view_messages"   # 查看指定人消息
    REPLY = "reply"                   # 向指定人回复
    FORWARD = "forward"               # 手动转发指定人消息
    VIEW_STATUS = "view_status"       # 查看机器人状态/设置
    LIST_ROSTER = "list_roster"       # 查看名单
    SET_SETTING = "set_setting"       # 修改机器人开关类设置
    SET_TARGET = "set_target"         # 管理转发目标（主人其他号）
    ADD_PERSON = "add_person"         # 添加指定人
    DEL_PERSON = "del_person"         # 删除指定人
    SET_ROLE = "set_role"             # 调整指定人角色
    VIEW_MEMORY = "view_memory"       # 查看/检索所有人的记忆（管理统一）
    MANAGE_MEMORY = "manage_memory"   # 清空/新增某人的记忆


# 每个动作允许的最低角色（命令只对 OWNER/ADMIN 开放）
ACTION_MIN_ROLE = {
    Action.HELP: Role.ADMIN,
    Action.VIEW_MESSAGES: Role.ADMIN,
    Action.REPLY: Role.ADMIN,
    Action.FORWARD: Role.ADMIN,
    Action.VIEW_STATUS: Role.ADMIN,
    Action.LIST_ROSTER: Role.ADMIN,
    Action.SET_SETTING: Role.ADMIN,
    Action.SET_TARGET: Role.ADMIN,
    Action.ADD_PERSON: Role.ADMIN,
    Action.DEL_PERSON: Role.ADMIN,
    Action.SET_ROLE: Role.ADMIN,
    Action.VIEW_MEMORY: Role.ADMIN,
    Action.MANAGE_MEMORY: Role.ADMIN,
}

# 仅主人可执行（管理员不可）
OWNER_ONLY = {Action.SET_ROLE, Action.SET_TARGET}


def can(role: Role, action: Action) -> bool:
    """判断某角色是否被允许执行某动作。"""
    if role == Role.OWNER:
        return True
    if action in OWNER_ONLY:
        return False
    return ROLE_RANK[role] >= ROLE_RANK.get(ACTION_MIN_ROLE[action], Role.OWNER)
