# -*- coding: utf-8 -*-
"""记忆模块：每个联系人一套「短期上下文 + 待总结日志 + 长期记忆片段」的两层记忆。

**文件作用**
让机器人真的"记得住"对方：不是把全部聊天塞进 prompt（很快撑爆），而是近的原文、远的摘要。
每个联系人在 memory_dir 下拥有 3 个文件，互不串味：

  <安全名>_context.json   短期记忆：最近 N 轮对话，直接当模型上下文
  <安全名>_log.jsonl      待总结日志：还没被压缩的原始对话，总结后清空
  <安全名>.md             长期记忆：markdown 记忆片段，每块带 `## 记忆片段 [时间]` +
                          `**重要度**` + `**摘要**`

**容量淘汰**
长期记忆不是无限增长的。块数超过上限（默认 300）时按 `0.6 × 重要度 − 0.4 × 小时数`
打分，分低的先丢——即「既重要又新鲜」的留下，「不重要又陈旧」的淘汰。

**为什么分两层**
  · 短期保证多轮对话的连贯（「他刚才说的那个」能指代得上）；
  · 长期保证跨天不失忆（几天后再聊还记得他的工作、称呼、忌讳）。

**本模块不联网**
总结动作由 agent.AgentBrain 调大模型后注入结果，这里只管存取与淘汰，所以能离线单测。

**与谁配合**
  agent.py 调 get_context / pending_log / add_memory_block / should_summarize；
  webui.py 的 /api/memory* 用 people_with_memory / stats / search / clear 做管理页；
  commands.py 的 /memory 指令让管理员在微信里直接查改。
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime
from typing import Dict, List, Optional


def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", str(name))


_MEMORY_SEGMENT_RE = re.compile(
    r"## 记忆片段 \[(.*?)\]\n(?:\*{2}重要度\*{2}: (\d*)\n)?\*{2}摘要\*{2}:(.*?)(?=\n## 记忆片段 |\Z)",
    re.S,
)


class MemoryStore:
    def __init__(
        self,
        memory_dir: str,
        context_turns: int = 12,
        memory_max_chars: int = 1200,
        max_memory_blocks: int = 300,
        log_threshold: int = 40,
    ):
        self.memory_dir = os.path.abspath(memory_dir)
        os.makedirs(self.memory_dir, exist_ok=True)
        self.context_turns = context_turns
        self.memory_max_chars = memory_max_chars
        self.max_memory_blocks = max_memory_blocks
        self.log_threshold = log_threshold
        self._lock = threading.RLock()
        self._short: Dict[str, List[dict]] = {}

    # -------------------------------------------------------------- 路径
    def _ctx_path(self, person: str) -> str:
        return os.path.join(self.memory_dir, f"{safe_name(person)}_context.json")

    def _log_path(self, person: str) -> str:
        return os.path.join(self.memory_dir, f"{safe_name(person)}_log.jsonl")

    def _memory_path(self, person: str) -> str:
        return os.path.join(self.memory_dir, f"{safe_name(person)}.md")

    # -------------------------------------------------------------- 短期
    def _load_short(self, person: str) -> List[dict]:
        if person in self._short:
            return self._short[person]
        data = []
        try:
            with open(self._ctx_path(person), "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = []
        self._short[person] = data
        return data

    def _save_short(self, person: str) -> None:
        tmp = self._ctx_path(person) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._short.get(person, []), f, ensure_ascii=False, indent=2)
        os.replace(tmp, self._ctx_path(person))

    def append_turn(self, person: str, role: str, content: str) -> None:
        """记录一轮对话（role: user / assistant）。同时写入短期上下文与总结日志。"""
        if not content:
            return
        with self._lock:
            short = self._load_short(person)
            short.append({"role": role, "content": content})
            # 滚动保留最近 context_turns 轮（*2 条）
            limit = self.context_turns * 2
            if len(short) > limit:
                del short[: len(short) - limit]
            self._save_short(person)

            # 追加原始日志（待总结）
            entry = {
                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "role": role,
                "content": content,
            }
            with open(self._log_path(person), "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def get_context(self, person: str, turns: Optional[int] = None) -> List[dict]:
        """返回短期上下文（OpenAI messages 片段）。"""
        with self._lock:
            short = self._load_short(person)
            limit = (turns or self.context_turns) * 2
            return [dict(m) for m in short[-limit:]]

    # -------------------------------------------------------------- 长期
    def get_long_term(self, person: str, max_chars: Optional[int] = None) -> str:
        path = self._memory_path(person)
        if not os.path.exists(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read().strip()
        except Exception:
            return ""
        mc = max_chars or self.memory_max_chars
        if len(text) > mc:
            text = text[-mc:]
            cut = text.find("## 记忆片段")
            if cut > 0:
                text = text[cut:]
        return text

    def add_memory_block(self, person: str, summary: str, importance: int = 3) -> None:
        summary = (summary or "").strip()
        if not summary:
            return
        importance = max(1, min(int(importance or 3), 5))
        entry = (
            f"## 记忆片段 [{datetime.now():%Y-%m-%d %H:%M}]\n"
            f"**重要度**: {importance}\n"
            f"**摘要**: {summary}\n\n"
        )
        path = self._memory_path(person)
        with self._lock:
            already = os.path.exists(path) and os.path.getsize(path) > 0
            with open(path, "a", encoding="utf-8") as f:
                if already:
                    f.write("\n")
                f.write(entry)
            self.manage_capacity(person)

    # -------------------------------------------------------------- 日志/总结
    def pending_log(self, person: str) -> List[dict]:
        path = self._log_path(person)
        out = []
        if not os.path.exists(path):
            return out
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
        except Exception:
            return out
        return out

    def pending_count(self, person: str) -> int:
        return len(self.pending_log(person))

    def should_summarize(self, person: str) -> bool:
        return self.pending_count(person) >= self.log_threshold

    def clear_log(self, person: str) -> None:
        path = self._log_path(person)
        with self._lock:
            if os.path.exists(path):
                open(path, "w", encoding="utf-8").close()

    def log_text(self, person: str) -> str:
        lines = []
        for e in self.pending_log(person):
            lines.append(f"{e.get('ts','')} | [{e.get('role','')}] {e.get('content','')}")
        return "\n".join(lines)

    # -------------------------------------------------------------- 跨人管理（管理统一）
    def people_with_memory(self) -> List[str]:
        """扫描记忆目录，返回有任意记忆产物的联系人名（文件名主干）。"""
        names = set()
        try:
            for fn in os.listdir(self.memory_dir):
                if fn.endswith("_context.json"):
                    names.add(fn[: -len("_context.json")])
                elif fn.endswith("_log.jsonl"):
                    names.add(fn[: -len("_log.jsonl")])
                elif fn.endswith(".md"):
                    names.add(fn[:-3])
        except Exception:
            pass
        return sorted(names)

    def stats(self, person: str) -> dict:
        lt = self.get_long_term(person, max_chars=10 ** 9)
        blocks = len(_MEMORY_SEGMENT_RE.findall(lt))
        ctx = self.get_context(person)
        return {
            "blocks": blocks,
            "long_term_chars": len(lt),
            "context_turns": len(ctx) // 2,
            "pending": self.pending_count(person),
        }

    def clear(self, person: str) -> None:
        """清空某人的全部记忆（长期片段 + 短期上下文 + 待总结日志）。"""
        with self._lock:
            self._short.pop(person, None)
            for p in (self._ctx_path(person), self._log_path(person), self._memory_path(person)):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass

    def search(self, person: str, keyword: str) -> List[dict]:
        """在某个人的长期记忆与短期上下文中搜索关键词。"""
        kw = (keyword or "").lower()
        if not kw:
            return []
        hits = []
        lt = self.get_long_term(person, max_chars=10 ** 9)
        for block in re.split(r"(?=## 记忆片段 \[)", lt):
            if block.strip() and kw in block.lower():
                hits.append({"person": person, "where": "长期记忆", "snippet": block.strip()[:220]})
        for m in self.get_context(person):
            content = m.get("content") or ""
            if kw in content.lower():
                hits.append({"person": person, "where": "短期上下文",
                             "snippet": f"{m.get('role')}: {content[:140]}"})
        return hits

    # -------------------------------------------------------------- 容量淘汰
    def manage_capacity(self, person: str) -> None:
        path = self._memory_path(person)
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            segments = _MEMORY_SEGMENT_RE.findall(content)
            if len(segments) <= self.max_memory_blocks:
                return
            now = datetime.now()
            scores = []
            for ts, imp, _ in segments:
                try:
                    dt = (now - datetime.strptime(ts, "%Y-%m-%d %H:%M")).total_seconds()
                except ValueError:
                    dt = 0
                imp_v = int(imp) if imp else 3
                scores.append(0.6 * imp_v - 0.4 * (dt / 3600))
            keep = set(sorted(range(len(scores)), key=lambda k: -scores[k])[: self.max_memory_blocks])
            blocks = re.split(r"(?=## 记忆片段 \[)", content)
            rebuilt = []
            for idx, block in enumerate(blocks):
                if idx == 0:
                    rebuilt.append(block)
                elif (idx - 1) in keep:
                    rebuilt.append(block)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("".join(rebuilt).strip())
            os.replace(tmp, path)
        except Exception:
            pass
