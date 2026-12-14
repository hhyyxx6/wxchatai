# -*- coding: utf-8 -*-
"""基于 JSON 文件的持久化：名单、设置、消息归档。

- 原子写入（先写 .tmp 再 os.replace），避免进程中断导致文件损坏。
- 线程锁保护并发访问（微信回调可能来自多个聊天线程）。
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Dict, List, Optional

from .models import Person, RobotSettings, Role, StoredMessage
from .personas import BUILTIN_PERSONAS


class Storage:
    def __init__(self, data_dir: str):
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self._lock = threading.RLock()

        self.roster_path = os.path.join(self.data_dir, "roster.json")
        self.settings_path = os.path.join(self.data_dir, "settings.json")
        self.archive_path = os.path.join(self.data_dir, "archive.json")
        self.personas_path = os.path.join(self.data_dir, "personas.json")

        self._roster: Dict[str, Person] = {}
        self._settings = RobotSettings()
        self._archive: Dict[str, List[StoredMessage]] = {}
        self._personas: Dict[str, dict] = {}
        self.load()

    # ------------------------------------------------------------------ IO
    @staticmethod
    def _read_json(path: str, default):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except Exception:
            return default

    @staticmethod
    def _write_json(path: str, data) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        # Windows 上目标文件可能被杀软/索引短暂占用，重试替换
        last = None
        for _ in range(6):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as e:  # WinError 5
                last = e
                time.sleep(0.1)
        if last:
            raise last

    def load(self) -> None:
        with self._lock:
            roster = self._read_json(self.roster_path, {"people": []})
            self._roster = {p["name"]: Person.from_dict(p) for p in roster.get("people", [])}
            self._settings = RobotSettings.from_dict(self._read_json(self.settings_path, {}))
            archive = self._read_json(self.archive_path, {})
            self._archive = {
                k: [StoredMessage.from_dict(m) for m in v] for k, v in archive.items()
            }
            # 人格库：载入并补种内置人格
            pdata = self._read_json(self.personas_path, {"personas": {}})
            self._personas = dict(pdata.get("personas", {}))
            changed = False
            for pid, item in BUILTIN_PERSONAS.items():
                if pid not in self._personas:
                    self._personas[pid] = {"title": item["title"], "prompt": item["prompt"], "builtin": True}
                    changed = True
            if changed:
                self._write_json(self.personas_path, {"personas": self._personas})

    def save_roster(self) -> None:
        with self._lock:
            self._write_json(
                self.roster_path, {"people": [p.to_dict() for p in self._roster.values()]}
            )

    def save_settings(self) -> None:
        with self._lock:
            self._write_json(self.settings_path, self._settings.to_dict())

    def save_archive(self) -> None:
        with self._lock:
            self._write_json(
                self.archive_path,
                {k: [m.to_dict() for m in v] for k, v in self._archive.items()},
            )

    # -------------------------------------------------------------- 名单
    @property
    def settings(self) -> RobotSettings:
        return self._settings

    def role_of(self, name: str) -> Role:
        with self._lock:
            person = self._roster.get(name)
            return person.role if person else Role.UNKNOWN

    def get_person(self, name: str) -> Optional[Person]:
        with self._lock:
            return self._roster.get(name)

    def list_people(self) -> List[Person]:
        with self._lock:
            return sorted(self._roster.values(), key=lambda p: (ROLE_RANK_KEY(p.role), p.name))

    def names(self) -> List[str]:
        with self._lock:
            return list(self._roster.keys())

    def names_by_roles(self, roles) -> List[str]:
        with self._lock:
            return [p.name for p in self._roster.values() if p.role in roles]

    def upsert_person(self, name: str, role: Role, remark: str = "") -> Person:
        with self._lock:
            person = self._roster.get(name)
            if person:
                if role is not None:
                    person.role = role
                if remark:
                    person.remark = remark
            else:
                person = Person(name=name, role=role, remark=remark)
                self._roster[name] = person
            self.save_roster()
            return person

    def set_role(self, name: str, role: Role) -> bool:
        with self._lock:
            person = self._roster.get(name)
            if not person:
                return False
            person.role = role
            self.save_roster()
            return True

    def remove_person(self, name: str) -> bool:
        with self._lock:
            if name in self._roster:
                del self._roster[name]
                self.save_roster()
                return True
            return False

    def set_persona(self, name: str, persona_id: str) -> bool:
        with self._lock:
            person = self._roster.get(name)
            if not person:
                return False
            person.persona = persona_id or ""
            self.save_roster()
            return True

    # -------------------------------------------------------------- 人格库
    def get_personas(self) -> List[dict]:
        with self._lock:
            items = []
            for pid, item in self._personas.items():
                items.append({"id": pid, "title": item.get("title", pid),
                              "builtin": bool(item.get("builtin", False))})
            items.sort(key=lambda x: (not x["builtin"], x["title"]))
            return items

    def get_persona(self, persona_id: str) -> Optional[dict]:
        with self._lock:
            item = self._personas.get(persona_id)
            if not item:
                return None
            return {"id": persona_id, "title": item.get("title", persona_id),
                    "prompt": item.get("prompt", ""), "builtin": bool(item.get("builtin", False))}

    def upsert_persona(self, persona_id: str, title: str, prompt: str) -> dict:
        with self._lock:
            existing = self._personas.get(persona_id, {})
            builtin = bool(existing.get("builtin", False))
            self._personas[persona_id] = {"title": title or persona_id, "prompt": prompt or "", "builtin": builtin}
            self._write_json(self.personas_path, {"personas": self._personas})
            return {"id": persona_id, "title": title, "prompt": prompt, "builtin": builtin}

    def delete_persona(self, persona_id: str) -> bool:
        with self._lock:
            item = self._personas.get(persona_id)
            if not item or item.get("builtin"):
                return False
            del self._personas[persona_id]
            self._write_json(self.personas_path, {"personas": self._personas})
            return True

    # -------------------------------------------------------------- 归档
    def append_message(self, msg) -> None:
        """归档一条来自指定人的消息（msg 为 IncomingMessage）。"""
        with self._lock:
            bucket = self._archive.setdefault(msg.sender, [])
            bucket.append(
                StoredMessage(
                    person=msg.sender,
                    sender=msg.sender,
                    content=msg.content,
                    msg_type=msg.msg_type,
                    timestamp=msg.timestamp,
                )
            )
            limit = self._settings.archive_limit
            if len(bucket) > limit:
                del bucket[: len(bucket) - limit]
            self.save_archive()

    def recent_messages(self, name: str, limit: int = 20) -> List[StoredMessage]:
        with self._lock:
            bucket = self._archive.get(name, [])
            return bucket[-limit:]


def ROLE_RANK_KEY(role: Role) -> int:
    # 展示排序：主人 > 管理 > 普通
    from .models import ROLE_RANK

    return -ROLE_RANK.get(role, 0)
