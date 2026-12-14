# -*- coding: utf-8 -*-
"""权限矩阵：定义每个动作所需的最低角色，以及仅主人可执行的动作。

设计要点：
- 角色优先级 OWNER > ADMIN > NORMAL > UNKNOWN。
- ADMIN 是"指定人中的最高权限"，可管理机器人设置（开关、转发、增删普通指定人、查看/回复/转发）。
- 两类动作仅限 OWNER，防止管理员越权把别人提成管理员、或改主人自己的转发账号：
    * SET_ROLE  调整他人角色（含升为 admin）
    * SET_TARGET 维护转发目标（即主人其他号）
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
