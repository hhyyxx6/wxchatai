# -*- coding: utf-8 -*-
"""拟人化模块：让模型的输出像"人在发微信"，而不是一段 AI 文本。

**文件作用**
模型天然爱写长段落、爱列点、爱解释、爱用句号和表情。人发微信正好相反：
短、碎、没标点、偶尔不回。本模块就是这层"去 AI 腔"的过滤器，纯字符串处理、不联网。

**包含内容**
  humanize_reply()       主处理链：去 markdown → 去 AI 腔套话 → 去句末句号 → 拆气泡
  bubble_delays()        按每个气泡的字数算打字延迟（模拟真人边打边发）
  should_stay_silent()   按 reply_skip_prob 概率性地"故意不回"（真人不会条条秒回）
  compose_system()       把人格契约 + 记忆 + 当前时间拼成最终 system prompt
  load_persona()         三级兜底取人格：已分配人格 → prompts/<昵称>.md → 内置默认
  _clean_bubble / _AI_TELLS / _WRITTEN_TELLS / _OPENER_STRIP
                         具体的清洗词表与规则（"作为AI""希望对你有帮助"这类要删）

**核心思路**（沿用开源拟人方案 umaru/persona_runtime 的做法并裁剪适配）
  1. 人设 = 行为契约，组装时只取其中的规则；
  2. 记忆与人设分离，避免长记忆把人格稀释掉；
  3. 输出格式硬约束：分气泡、限字数、去 markdown、去句号、去 AI 腔；
  4. 真实感来自节奏：打字延迟、连发、偶尔不回。

**与谁配合**
  agent.py 调 compose_system / load_persona 组装 prompt，调 humanize_reply 后处理；
  engine.py 调 bubble_delays / should_stay_silent 控制发送节奏。
"""
from __future__ import annotations

import json
import os
import random
import re
from datetime import datetime

# ── 视觉模型输出清洗 ──────────────────────────────────────────────
_VISION_ASSISTANT_MARKERS = (
    "很抱歉", "抱歉，", "我无法", "无法看清", "无法辨认", "建议您", "请重新上传",
    "可以重新上传", "我很乐意", "如图所示", "从图片来看", "这张图片整体",
    "如果您方便", "以下是我", "我可以帮您",
)


def sanitize_vision_text(text, max_chars=40):
    if not text:
        return None
    t = str(text).strip()
    t = re.sub(r"\s+", " ", t)
    if any(m in t for m in _VISION_ASSISTANT_MARKERS):
        return None
    if len(t) > max_chars:
        t = t[:max_chars].rstrip("，,。.、 ")
    return t or None


_VISION_PREFIX_RE = re.compile(r"^发送了(?:图片|表情包)[：:]\s*")
_MD_INLINE_RE = re.compile(r"\*{1,3}|#{1,6}\s*|^\s*[-*+]\s+", re.M)


def compact_vision_text(text, max_chars=36):
    if not text:
        return None
    if any(m in str(text) for m in _VISION_ASSISTANT_MARKERS):
        return None
    t = str(text)
    t = _VISION_PREFIX_RE.sub("", t)
    t = _MD_INLINE_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return None
    m = re.search(r"[。！？!?]", t)
    if m and m.start() <= max_chars:
        t = t[: m.start()]
    if len(t) > max_chars:
        t = t[:max_chars].rstrip("，,、 ")
    return t.strip("，,。.、 ") or None


# ── 时间戳 ────────────────────────────────────────────────────────
_TS_RE = re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?\]\s*")


def strip_ts_prefix(text):
    return _TS_RE.sub("", str(text or "")).strip()


def strip_ts_anywhere(text):
    return re.sub(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?\]", " ", str(text or "")).strip()


# ── 人设 / 记忆 / few-shot ────────────────────────────────────────
def load_persona(path):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    return text.strip()


def load_memory(path, max_chars=1200):
    if not path or not os.path.exists(path):
        return ""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read().strip()
    return text[-max_chars:] if len(text) > max_chars else text


def compose_system(persona_text, memory_text="", now=None, extra_rules=""):
    now = now or datetime.now()
    week = "一二三四五六日"[now.weekday()]
    parts = [str(persona_text).strip()]
    if extra_rules:
        parts.append(extra_rules.strip())
    if memory_text:
        parts.append(
            "【以下是真实发生过的事，作为事实使用；它不是你的说话风格，"
            "不要模仿它的书面语，也不要主动复述它】\n" + memory_text.strip()
        )
    parts.append(
        f"【当前时间】{now:%Y-%m-%d %H:%M} 周{week}。你的回复不需要带时间，也不要写日期。"
    )
    return "\n\n".join(parts)


def load_fewshot(path, limit=40):
    if not path or not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            user = strip_ts_prefix(row.get("user", ""))
            reply = row.get("assistant") or []
            if isinstance(reply, str):
                reply = [reply]
            reply = [strip_ts_anywhere(r) for r in reply if r and strip_ts_anywhere(r)]
            if not user or not reply:
                continue
            out.append({"role": "user", "content": user})
            out.append({"role": "assistant", "content": "\n".join(reply)})
            if len(out) >= limit * 2:
                break
    return out


# ── 回复后处理 ────────────────────────────────────────────────────
_MD_PATTERNS = [
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"__(.+?)__"), r"\1"),
    (re.compile(r"`{1,3}([^`]*)`{1,3}"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.M), ""),
    (re.compile(r"^\s*[-*+]\s+", re.M), ""),
    (re.compile(r"^\s*>\s?", re.M), ""),
    (re.compile(r"\[(.+?)\]\((?:https?://)?[^)]+\)"), r"\1"),
    (re.compile(r"https?://\S+"), ""),
]

_AI_TELLS = (
    "作为ai", "作为人工智能", "我是一个ai", "语言模型", "很高兴为你", "希望这个回答",
    "总结一下", "需要我帮你", "如果你想的话我可以", "以下是我的建议", "总的来说",
    "另外", "顺便说一句", "值得一提的是", "如果你愿意", "我可以陪你", "我很乐意",
    "不过我可以", "希望对你有帮助", "希望这些", "如你所见",
)

_OPENER_STRIP = re.compile(
    r"^(好的|好|明白了|我明白了|当然|没问题|收到|了解|确实|嗯嗯)[，,。.!！\s]+", re.M
)

_WRITTEN_TELLS = (
    ("其实我认为", "我觉得"), ("此外", "还有"), ("然而", "但是"), ("因此", "所以"),
    ("总的来说", "反正"), ("首先", "先"), ("其次", "然后"), ("需要注意的是", "注意"),
    ("非常", "很"), ("十分", "很"), ("不禁", ""), ("颇", "挺"),
    ("如果你愿意的话", ""), ("如果你愿意", ""), ("的话，", "，"),
)

_TRAIL_PERIOD = re.compile(r"[。．.]+$")


def _clean_bubble(t):
    t = strip_ts_anywhere(t)
    for pat, rep in _MD_PATTERNS:
        t = pat.sub(rep, t)
    t = t.replace("\u3000", " ").strip()
    t = re.sub(r"^[\s:：\-—]+", "", t)
    t = t.strip("\"“”‘’' ")
    low = t.lower()
    if any(x in low for x in _AI_TELLS):
        return ""
    for a, b in _WRITTEN_TELLS:
        t = t.replace(a, b)
    for _ in range(3):
        stripped = _OPENER_STRIP.sub("", t).strip()
        if stripped and len(stripped) >= 2 and stripped != t:
            t = stripped
        else:
            break
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = _TRAIL_PERIOD.sub("", t)
    if t.count("！") and len(t) > 12:
        t = t.replace("！", "")
    return t.strip()


def _hard_split(t, max_chars):
    if len(t) <= max_chars:
        return [t]
    out, buf = [], ""
    for ch in t:
        buf += ch
        if ch in "，,、。？?！!…~ \n" and len(buf) >= max_chars * 0.6:
            out.append(buf.rstrip("，,、 "))
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    final = []
    for seg in out:
        while len(seg) > max_chars * 1.6:
            final.append(seg[:max_chars])
            seg = seg[max_chars:]
        if seg:
            final.append(seg)
    return [s for s in final if s.strip()]


def humanize_reply(reply, max_chars=18, max_bubbles=4, drop_period=True):
    """把模型输出变成"人发微信"的样子：分条、短句、无句号、无 markdown。"""
    if not reply:
        return []
    text = strip_ts_anywhere(reply)
    raw = [p for p in re.split(r"[\\\r\n]+", text) if p and p.strip()]
    bubbles = []
    for part in raw:
        for seg in _hard_split(part, max_chars):
            cleaned = _clean_bubble(seg)
            if not cleaned:
                continue
            if drop_period:
                cleaned = _TRAIL_PERIOD.sub("", cleaned).strip()
            if cleaned:
                bubbles.append(cleaned)
    if not bubbles:
        return []
    return bubbles[:max_bubbles]


# ── 节奏 ──────────────────────────────────────────────────────────
def bubble_delays(bubbles, avg=0.3, rmin=0.1, rmax=0.6, floor=1.2, ceiling=9.0):
    delays = []
    for i, b in enumerate(bubbles):
        if i == 0:
            d = random.uniform(floor, floor + 2.0)
        else:
            d = len(b) * (avg + random.uniform(rmin, rmax))
            d = max(floor * 0.6, min(ceiling, d))
        delays.append(round(d, 2))
    return delays


def should_stay_silent(prob=0.0):
    return random.random() < prob


# ── self-test ─────────────────────────────────────────────────────
if __name__ == "__main__":
    assert strip_ts_prefix("[2026-12-11 18:40:32] 你吃完了") == "你吃完了"
    assert sanitize_vision_text("很抱歉，这张图片整体非常暗，建议您重新上传") is None
    demo = "**来了来了**\n刚吃完安。\n\n其实我认为你可以先上号，我队都建好了，你紧斗不来我很难办啊兄弟"
    b = humanize_reply(demo, max_chars=18, max_bubbles=4)
    print("bubbles:", b)
    assert all(len(x) <= 30 for x in b), b
    assert not any("**" in x for x in b)
    assert not any(x.endswith("。") for x in b)
    print("delays:", bubble_delays(b))
    print("persona self-test ok")
