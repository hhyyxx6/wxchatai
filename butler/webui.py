# -*- coding: utf-8 -*-
"""本地网页控制台（Web UI）：在浏览器里管理名单、设置、人格、记忆与大模型。

**文件作用**
微信里发指令适合应急，日常管理还是在电脑上点点更顺手。本模块是一个
**零额外依赖**的本地 HTTP 服务：内置 `http.server` + 一段内联 HTML/JS，
不用 Flask/FastAPI，装好就能开。

**能做什么**（25 个 REST 接口，挂 /api/*）
  · 名单：查看 / 改角色 / 删除 / 手工添加 / 批量加入
  · 从微信通讯录添加：列会话与群、按关键词搜联系人，
    支持「全选 / 清空 / 排除群聊 / 排除已在名单 / 排除已有管理 / 关键词筛选」后批量加入
  · 机器人设置：自动回复、自动转发、转发目标、免打扰时段、气泡字数、跳过概率
  · 主人号 owners：最高权限名单（改动后立即持久化到 butler_config.json）
  · 人格库：看内置 5 个通用人格，增删改自定义人格，给某人指定人格
  · 记忆：列出有记忆的人、看某个人的记忆、检索、清空、手动补一条
  · 大模型：填 api_key / base_url / model，探模型列表，做连通性测试
  · 运行状态：日志环形缓冲、心跳（120 秒）、今日收发统计

**四个关键设计**
  1. **单线程 HTTPServer**：wechatauto 基于 UIA，有线程亲和性——所有微信调用必须待在
     同一个线程里。用多线程 Web 框架会在别的线程碰微信，直接崩。
  2. **只监听 127.0.0.1**：这是个能改主人号、能看所有人聊天的面板，不能暴露到局域网。
  3. **来源校验**：所有请求都验 Host 与 Origin/Referer，非本机来源返回 403，
     挡住 DNS rebinding 与跨站请求伪造（CSRF）——否则你随便打开个网页，
     它就能悄悄 POST 到 127.0.0.1:8123 把你主人号改掉。
  4. **owners 的额外约束**：至少保留一个主人（否则没人能改转发目标或调角色）；
     被撤销的主人自动降级为 admin，不会留下"名义上还是主人"的幽灵账号。

**推荐启动方式**
  用 scripts/run_all.py 在同一进程里同时起 Bot 和本网页。
  单独起 scripts/run_webui.py 只适合调名单、不跑收发，否则会双开微信驱动。

**与谁配合**
  持有 engine 实例（读状态、改设置、触发发送）；
  storage 落盘、personas 提供内置人格、memory 提供记忆管理、llm 做模型探测。
"""
from __future__ import annotations

import collections
import json
import logging
import os
import re
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

from .models import Role

_STATE = {}

# 网页只服务本机：允许的 Host / Origin 主机名（挡 DNS rebinding 与跨站表单提交）
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- 实时日志缓冲
_LOG_BUFFER = collections.deque(maxlen=800)   # (seq, ts, level, text)
_LOG_LOCK = threading.Lock()
_LOG_SEQ = 0
_LOG_INSTALLED = {"done": False}


class _BufferHandler(logging.Handler):
    def emit(self, record):
        global _LOG_SEQ
        try:
            ts = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
            name = record.name.replace("butler.", "")
            text = f"{ts} [{record.levelname}] {name}: {record.getMessage()}"
            with _LOG_LOCK:
                _LOG_SEQ += 1
                _LOG_BUFFER.append((_LOG_SEQ, ts, record.levelname, text))
        except Exception:
            pass


def _install_log_handler():
    if _LOG_INSTALLED["done"]:
        return
    _LOG_INSTALLED["done"] = True
    h = _BufferHandler()
    h.setLevel(logging.INFO)
    # 直接挂到命名空间 logger（wechatauto 初始化会重置 root 的 handler，挂 root 会丢）
    for name in ("butler", "wechatauto"):
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        lg.addHandler(h)
    # 兜底：root 也设 INFO，保证 console 能看到
    root = logging.getLogger()
    if root.level > logging.INFO or root.level == 0:
        root.setLevel(logging.INFO)


def _log_snapshot(after: int = 0):
    with _LOG_LOCK:
        last = _LOG_SEQ
        lines = [
            {"seq": s, "ts": ts, "level": lv, "text": tx}
            for (s, ts, lv, tx) in _LOG_BUFFER if s > after
        ]
    return {"lines": lines[-500:], "last": last}


_install_log_handler()



# ---------------------------------------------------------------- 数据操作
def _engine():
    return _STATE["engine"]


def _state_payload():
    engine = _engine()
    s = engine.storage.settings
    return {
        "roster": [
            {"name": p.name, "role": p.role.value, "remark": p.remark,
             "persona": getattr(p, "persona", "")}
            for p in engine.storage.list_people()
        ],
        "personas": engine.storage.get_personas(),
        "settings": {
            "auto_reply": s.auto_reply,
            "auto_forward": s.auto_forward,
            "bot_enabled": getattr(s, "bot_enabled", True),
            "forward_targets": list(s.forward_targets),
        },
        "owners": list(engine.config.owners),
        "data_dir": engine.storage.data_dir,
    }


def _upsert(name, role_str, remark=""):
    engine = _engine()
    if not name:
        return False, "昵称不能为空"
    role = Role(role_str)
    if role == Role.OWNER:
        return False, "不能通过名单接口设为主人，请用 owners 设置"
    engine.storage.upsert_person(name, role, remark or "")
    return True, "已保存"


def _delete(name):
    engine = _engine()
    p = engine.storage.get_person(name)
    if not p:
        return False, "不在名单"
    if p.role == Role.OWNER:
        return False, "不能删除主人"
    engine.storage.remove_person(name)
    return True, "已删除"


def _set_role(name, role_str):
    engine = _engine()
    p = engine.storage.get_person(name)
    if not p:
        return False, "不在名单"
    if p.role == Role.OWNER:
        return False, "不能修改主人角色"
    role = Role(role_str)
    if role == Role.OWNER:
        return False, "不能改为主人"
    engine.storage.set_role(name, role)
    return True, "已更新"


def _save_settings(data):
    engine = _engine()
    s = engine.storage.settings
    if "bot_enabled" in data:
        s.bot_enabled = bool(data["bot_enabled"])
    if "auto_reply" in data:
        s.auto_reply = bool(data["auto_reply"])
    if "auto_forward" in data:
        s.auto_forward = bool(data["auto_forward"])
    if "forward_targets" in data:
        ft = data["forward_targets"]
        if isinstance(ft, str):
            ft = [x.strip() for x in ft.replace("，", ",").split(",") if x.strip()]
        s.forward_targets = list(ft)
    engine.storage.save_settings()
    return True


def _save_owners(owners):
    """设置主人号（最高权限）。

    安全约束：
      · 至少保留一个主人——否则没有任何人能改转发目标 / 调整角色（SET_ROLE/SET_TARGET 仅 OWNER）；
      · 被撤销的主人**降级为管理**而不是留在 OWNER，避免"换主人后旧主人仍是主人"；
      · 只改配置文件里的 owners 字段，其它字段原样保留。
    """
    engine = _engine()
    path = _STATE["config_path"]
    if isinstance(owners, str):
        owners = owners.replace("，", ",").split(",")
    cleaned = []
    seen = set()
    for o in (owners or []):
        s = str(o).strip()
        if s and s not in seen:
            seen.add(s)
            cleaned.append(s)
    owners = cleaned
    if not owners:
        return False, "至少保留一个主人号（否则没人能改转发目标或调整角色）"

    old_owners = list(getattr(engine.config, "owners", []) or [])

    cfg = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    cfg["owners"] = owners
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

    # 更新内存配置，落名单：新主人 -> OWNER，被撤下的旧主人 -> ADMIN
    engine.config.owners = owners
    for o in owners:
        engine.storage.upsert_person(o, Role.OWNER, remark="主人")
        engine.storage.set_role(o, Role.OWNER)
    for o in old_owners:
        if o in seen:
            continue
        p = engine.storage.get_person(o)
        if p and p.role == Role.OWNER:
            engine.storage.set_role(o, Role.ADMIN)
            logger.info("主人号已撤销，降级为管理: %s", o)
    return True, "主人号已保存（%d 个）" % len(owners)


# ---------------------------------------------------------------- 记忆管理
def _memory_store():
    engine = _engine()
    brain = getattr(engine, "brain", None)
    return getattr(brain, "memory", None) if brain else None


def _memory_overview():
    mem = _memory_store()
    if mem is None:
        return {"enabled": False, "people": []}
    engine = _engine()
    people, seen = [], set()
    for p in engine.storage.list_people():
        seen.add(p.name)
        st = mem.stats(p.name)
        people.append({"name": p.name, "role": p.role.value, **st})
    for name in mem.people_with_memory():
        if name in seen:
            continue
        st = mem.stats(name)
        people.append({"name": name, "role": "unknown", **st})
    return {"enabled": True, "people": people}


# ---------------------------------------------------------------- 大模型设置
def _mask(key):
    if not key:
        return ""
    return (key[:4] + "****" + key[-2:]) if len(key) > 8 else "****"


def _effective_key(cfg):
    return (cfg or {}).get("api_key") or os.environ.get("DEEPSEEK_API_KEY", "")


def _llm_payload():
    engine = _engine()
    cfg = engine.config.llm or {}
    api_key = _effective_key(cfg)
    decider = getattr(getattr(engine, "brain", None), "decider", None)
    mode = getattr(decider, "mode", None) or engine.config.decision_mode or "llm"
    return {
        "base_url": cfg.get("base_url") or os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        "model": cfg.get("model") or os.environ.get("MODEL", "deepseek-flash"),
        "temperature": cfg.get("temperature", 0.85),
        "max_tokens": cfg.get("max_tokens", 320),
        "decision_mode": mode,
        "has_key": bool(api_key),
        "key_masked": _mask(api_key),
        "llm_ready": bool(getattr(getattr(engine, "brain", None), "llm", None)),
    }


def _apply_llm(d):
    engine = _engine()
    cfg = dict(engine.config.llm or {})
    newkey = (d.get("api_key") or "").strip()
    if newkey:
        cfg["api_key"] = newkey
    for k in ("base_url", "model"):
        if d.get(k):
            cfg[k] = d[k]
    if d.get("temperature") not in (None, ""):
        cfg["temperature"] = float(d["temperature"])
    if d.get("max_tokens") not in (None, ""):
        cfg["max_tokens"] = int(d["max_tokens"])
    mode = d.get("decision_mode") or engine.config.decision_mode or "llm"

    engine.config.llm = cfg
    engine.config.decision_mode = mode
    engine.settings.decision_mode = mode
    engine.storage.save_settings()

    client = None
    api_key = _effective_key(cfg)
    # 本机反代（如 dsh-our-free-model）有时可无 Key：给个占位 key 让客户端能构造
    if not api_key and cfg.get("base_url") and ("127.0.0.1" in cfg["base_url"] or "localhost" in cfg["base_url"]):
        api_key = "public"
        cfg["api_key"] = "public"
    if api_key:
        from .llm import LLMClient
        client = LLMClient(api_key=api_key,
                           base_url=cfg.get("base_url", "https://api.deepseek.com"),
                           model=cfg.get("model", "deepseek-flash"),
                           temperature=float(cfg.get("temperature", 0.85)),
                           max_tokens=int(cfg.get("max_tokens", 320)))
    if engine.brain is not None:
        engine.brain.llm = client
        engine.brain.decider.llm = client
        engine.brain.decider.mode = mode

    # 写回配置文件
    path = _STATE["config_path"]
    file_cfg = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            file_cfg = json.load(f)
    file_cfg["llm"] = cfg
    file_cfg["decision_mode"] = mode
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(file_cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return _llm_payload()


def _llm_test():
    engine = _engine()
    llm = getattr(getattr(engine, "brain", None), "llm", None)
    if llm is None:
        return {"ok": False, "msg": "未配置可用大模型（请填写 API Key / 反代，或点“复用 master 配置”）"}
    try:
        text = llm.chat([{"role": "user", "content": "只回复两个字：正常"}],
                        temperature=0.0, max_tokens=64)
        return {"ok": bool(text), "msg": text or "无响应（若为推理型模型请调大最大Token）"}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


def _reuse_master():
    try:
        from .main import MASTER_DIR
        import importlib.util
        p = os.path.join(MASTER_DIR, "config.py")
        if not os.path.exists(p):
            return {"ok": False, "msg": "未配置 WXCHATAI_MASTER_DIR 或未找到 config.py"}
        spec = importlib.util.spec_from_file_location("mc_reuse", p)
        mc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mc)
        d = {
            "api_key": getattr(mc, "DEEPSEEK_API_KEY", ""),
            "base_url": getattr(mc, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            "model": getattr(mc, "MODEL", "deepseek-flash"),
        }
        _apply_llm(d)
        return {"ok": True, "payload": _llm_payload()}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


# ------------------------------------------------ 反代网关探测（dsh-our-free-model / OpenAI 兼容）
def _probe_models(base_url, api_key="", timeout=6):
    import urllib.request
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return {"ok": False, "error": "请填写 base_url", "base_url": base}
    url = base + "/models"
    key = api_key or "public"
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
        data = json.loads(raw)
        ids = []
        for m in (data.get("data") or data.get("models") or []):
            mid = m.get("id") or m.get("name") if isinstance(m, dict) else str(m)
            if mid:
                ids.append(mid)
        return {"ok": True, "models": ids, "count": len(ids), "base_url": base}
    except Exception as e:
        return {"ok": False, "error": str(e), "base_url": base}


def _autodetect_dsh():
    """探测本机常见的 dsh-our-free-model 本地网关端口（channels 8326 / standalone 18900）。"""
    cands = [
        "http://127.0.0.1:8326/v1", "http://127.0.0.1:18900/v1",
        "http://localhost:8326/v1", "http://localhost:18900/v1",
    ]
    found, seen = [], set()
    for b in cands:
        if b in seen:
            continue
        seen.add(b)
        r = _probe_models(b, "public", timeout=2)
        if r.get("ok") and r.get("count"):
            found.append(r)
    return {"found": found}


# ---------------------------------------------------------------- 学习历史（选中监听对象时，先读历史总结记忆+语气）
def _parse_ft(out):
    data = {}
    mm = re.search(r"\{.*\}", out or "", re.S)
    if mm:
        try:
            data = json.loads(mm.group())
        except Exception:
            data = {}
    facts = data.get("facts") or []
    if isinstance(facts, str):
        facts = [facts]
    facts = [str(f).strip() for f in facts if str(f).strip()]
    tone = (data.get("tone") or "").strip()
    return facts, tone


def _summary_prompt(text):
    return ("下面是【我(主人)】和【对方】的微信聊天记录。只输出 JSON：\n"
            '{"facts":["要点1","..."],"tone":"一句话概括对方与我的聊天语气风格(称呼/口头禅/语气词/句子长短)"}\n'
            "要求：facts 只写客观事实、约定、关系背景、未完成的事，最多 12 条，不评价不抒情；tone 描述语气特征。\n\n"
            "【聊天记录】\n" + text)


def _chunk_prompt(text):
    return ("下面是【我】与【对方】的一段聊天片段。只输出 JSON：\n"
            '{"facts":["本片段客观要点，最多8条"],"tone":"本片段体现的语气风格(一句话)"}\n\n'
            "【片段】\n" + text)


def _merge_prompt(text):
    return ("下面是同一段对话按片段总结出的要点与语气。请合并去重，只输出 JSON：\n"
            '{"facts":["最终要点，最多12条"],"tone":"最终一句话语气画像"}\n\n' + text)


def _summarize_transcript(llm, transcript, chunk_size=22000):
    """长文本分块总结→合并；短文本一次总结。返回 (facts, tone, chunks)。"""
    sys_msg = {"role": "system", "content": "你只输出 JSON，不要多余文字。"}
    if len(transcript) <= chunk_size:
        out = llm.chat([sys_msg, {"role": "user", "content": _summary_prompt(transcript)}],
                       temperature=0.3, max_tokens=900)
        f, t = _parse_ft(out)
        if not f and not t and out:
            f = [out.strip()[:800]]
        return f, t, 1

    chunks = [transcript[i:i + chunk_size] for i in range(0, len(transcript), chunk_size)]
    pfacts, tones = [], []
    for ch in chunks:
        out = llm.chat([sys_msg, {"role": "user", "content": _chunk_prompt(ch)}],
                       temperature=0.3, max_tokens=700)
        f, t = _parse_ft(out)
        if not f and out:
            f = [out.strip()[:400]]
        pfacts.extend(f)
        if t:
            tones.append(t)
    merge_input = ("【各片段要点】\n" + "\n".join("- " + x for x in pfacts)
                   + "\n\n【各片段语气】\n" + "；".join(dict.fromkeys(tones)))
    out = llm.chat([sys_msg, {"role": "user", "content": _merge_prompt(merge_input)}],
                   temperature=0.3, max_tokens=900)
    f, t = _parse_ft(out)
    if not f:
        f = pfacts[:12]
    if not t:
        t = ("；".join(dict.fromkeys(tones)))[:200]
    return f, t, len(chunks)


def _learn_history(name, days=30):
    engine = _engine()
    brain = getattr(engine, "brain", None)
    llm = getattr(brain, "llm", None) if brain else None
    mem = getattr(brain, "memory", None) if brain else None
    if not name:
        return {"ok": False, "msg": "缺少昵称"}
    if not (llm and mem):
        return {"ok": False, "msg": "记忆或大模型未就绪（请先在 ⑤ 配置模型）"}
    try:
        hist = engine.gateway.get_history(name, days=days) or []
    except Exception as e:
        return {"ok": False, "msg": "读取历史失败: %s" % e}
    if not hist:
        return {"ok": False, "msg": "最近 %d 天没有读到历史消息（该会话可能无记录或未同步到电脑）" % days, "total": 0}

    total = len(hist)
    SAMPLE = 500  # 总结用的均匀抽样条数（读取仍为整月全部）
    used = hist
    if total > SAMPLE:
        step = total / float(SAMPLE)
        used = [hist[min(total - 1, int(i * step))] for i in range(SAMPLE)]

    lines = []
    for m in used:
        t = (m.get("text") or "").strip()
        if not t:
            continue
        typ = m.get("type") or ""
        if typ and typ not in ("文本", "text"):
            t = "[%s]%s" % (typ, t)
        who = "我" if m.get("is_self") else "对方"
        lines.append("%s: %s" % (who, t))
    transcript = "\n".join(lines)
    if not transcript.strip():
        return {"ok": False, "msg": "历史消息无可读文本", "total": total}
    facts, tone, chunks = _summarize_transcript(llm, transcript)
    if not facts and not tone:
        return {"ok": False, "msg": "大模型未产出摘要", "total": total}

    if facts:
        mem.add_memory_block(name, "【过往聊天要点】" + "；".join(facts[:12]), importance=4)
    if tone:
        mem.add_memory_block(name, "【你们的聊天语气】" + tone, importance=4)
    logger.info("学习历史完成: %s（整月 %d 条, 抽样 %d, 分块 %d, 要点 %d）",
                name, total, len(used), chunks, len(facts))
    return {
        "ok": True, "total": total, "used": len(used), "facts_count": len(facts),
        "tone": tone, "chunks": chunks,
        "preview": ("；".join(facts[:3]))[:200],
    }


# ---------------------------------------------------------------- HTTP
class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 静音访问日志
        pass

    def _send(self, obj=None, code=200, content_type="application/json; charset=utf-8", raw=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if raw is not None:
            self.wfile.write(raw)
        elif obj is not None:
            self.wfile.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    # ------------------------------------------------------------ 本地校验
    def _is_local_request(self):
        """只接受来自本机的请求：校验 Host 与 Origin/Referer。

        目的：挡住 DNS rebinding 与跨站表单提交——否则任意网页都能 POST
        /api/owners 把"主人号"改成攻击者指定的昵称，从而接管最高权限。
        """
        host = (self.headers.get("Host") or "").strip()
        hostname = host
        if hostname.startswith("["):                       # [::1]:8123
            hostname = hostname.split("]")[0] + "]"
        elif ":" in hostname:
            hostname = hostname.split(":")[0]
        if hostname and hostname.lower() not in _LOCAL_HOSTS:
            return False
        for hdr in ("Origin", "Referer"):
            v = (self.headers.get(hdr) or "").strip()
            if not v:
                continue
            try:
                h = (urlparse(v).hostname or "").lower()
            except Exception:
                return False
            if h and h not in _LOCAL_HOSTS:
                return False
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if not self._is_local_request():
            self._send({"error": "forbidden: 只允许本机访问"}, 403)
            return
        try:
            if path == "/" or path == "/index.html":
                self._send(raw=INDEX_HTML.encode("utf-8"),
                           content_type="text/html; charset=utf-8")
            elif path == "/api/state":
                self._send(_state_payload())
            elif path == "/api/contacts":
                q = (parse_qs(parsed.query).get("q", [""])[0] or "").strip()
                contacts = _engine().gateway.list_candidates(q)
                self._send({"contacts": contacts})
            elif path == "/api/memory":
                self._send(_memory_overview())
            elif path == "/api/memory/get":
                name = (parse_qs(parsed.query).get("name", [""])[0] or "").strip()
                mem = _memory_store()
                if mem is None:
                    self._send({"enabled": False})
                else:
                    self._send({
                        "name": name,
                        "long_term": mem.get_long_term(name, max_chars=100000),
                        "context": mem.get_context(name),
                        "stats": mem.stats(name),
                    })
            elif path == "/api/llm":
                self._send(_llm_payload())
            elif path == "/api/logs":
                after = parse_qs(parsed.query).get("after", ["0"])[0]
                try:
                    after = int(after)
                except Exception:
                    after = 0
                self._send(_log_snapshot(after))
            elif path == "/api/llm/autodetect":
                self._send(_autodetect_dsh())
            elif path == "/api/personas":
                self._send({"personas": _engine().storage.get_personas()})
            elif path == "/api/personas/get":
                pid = (parse_qs(parsed.query).get("id", [""])[0] or "").strip()
                self._send({"persona": _engine().storage.get_persona(pid)})
            elif path == "/api/memory/search":
                q = (parse_qs(parsed.query).get("q", [""])[0] or "").strip()
                mem = _memory_store()
                if mem is None:
                    self._send({"enabled": False, "results": []})
                else:
                    names = [p.name for p in _engine().storage.list_people()] + mem.people_with_memory()
                    seen, results = set(), []
                    for n in names:
                        if n in seen:
                            continue
                        seen.add(n)
                        results.extend(mem.search(n, q))
                    self._send({"enabled": True, "results": results[:100]})
            elif path == "/api/ping":
                self._send({"ok": True})
            else:
                self._send({"error": "not found"}, 404)
        except Exception as e:
            self._send({"error": str(e)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._is_local_request():
            self._send({"error": "forbidden: 只允许本机访问"}, 403)
            return
        data = self._body()
        try:
            if path == "/api/roster/add":
                ok, msg = _upsert(data.get("name", "").strip(), data.get("role", "normal"), data.get("remark", ""))
                self._send({"ok": ok, "msg": msg, "state": _state_payload()})
            elif path == "/api/roster/delete":
                ok, msg = _delete(data.get("name", "").strip())
                self._send({"ok": ok, "msg": msg, "state": _state_payload()})
            elif path == "/api/roster/role":
                ok, msg = _set_role(data.get("name", "").strip(), data.get("role", "normal"))
                self._send({"ok": ok, "msg": msg, "state": _state_payload()})
            elif path == "/api/roster/bulk":
                items = data.get("items", [])
                added = 0
                skipped = 0
                for it in items:
                    name = (it.get("name") or "").strip()
                    if not name:
                        continue
                    ok, _msg = _upsert(name, it.get("role", "normal"), it.get("remark", ""))
                    if ok:
                        added += 1
                    else:
                        skipped += 1
                self._send({"ok": True, "added": added, "skipped": skipped, "state": _state_payload()})
            elif path == "/api/settings":
                _save_settings(data)
                self._send({"ok": True, "state": _state_payload()})
            elif path == "/api/owners":
                ok, msg = _save_owners(data.get("owners", []))
                self._send({"ok": ok, "msg": msg, "state": _state_payload()})
            elif path == "/api/memory/clear":
                mem = _memory_store()
                if mem is not None:
                    mem.clear((data.get("name") or "").strip())
                self._send({"ok": True})
            elif path == "/api/memory/add":
                mem = _memory_store()
                if mem is not None:
                    name = (data.get("name") or "").strip()
                    if name:
                        mem.add_memory_block(name, data.get("summary", ""),
                                             int(data.get("importance", 3)))
                self._send({"ok": True})
            elif path == "/api/llm":
                payload = _apply_llm(data)
                self._send({"ok": True, "llm": payload})
            elif path == "/api/llm/test":
                self._send(_llm_test())
            elif path == "/api/llm/reuse_master":
                self._send(_reuse_master())
            elif path == "/api/llm/probe":
                self._send(_probe_models(data.get("base_url", ""), data.get("api_key", "")))
            elif path == "/api/learn_history":
                self._send(_learn_history((data.get("name") or "").strip(), int(data.get("days", 30))))
            elif path == "/api/roster/persona":
                ok = _engine().storage.set_persona((data.get("name") or "").strip(),
                                                   (data.get("persona") or "").strip())
                self._send({"ok": ok, "state": _state_payload()})
            elif path == "/api/personas":
                pid = (data.get("id") or "").strip()
                title = (data.get("title") or "").strip()
                prompt = data.get("prompt") or ""
                if not pid:
                    pid = "custom_%d" % int(time.time())
                pr = _engine().storage.upsert_persona(pid, title or pid, prompt)
                self._send({"ok": True, "persona": pr, "personas": _engine().storage.get_personas()})
            elif path == "/api/personas/delete":
                ok = _engine().storage.delete_persona((data.get("id") or "").strip())
                self._send({"ok": ok, "personas": _engine().storage.get_personas()})
            else:
                self._send({"error": "not found"}, 404)
        except Exception as e:
            self._send({"error": str(e)}, 500)


def create_server(engine, config_path, host="127.0.0.1", port=8123):
    _STATE["engine"] = engine
    _STATE["config_path"] = config_path
    _install_log_handler()
    httpd = HTTPServer((host, port), _Handler)  # 单线程，保证 UIA 线程亲和
    return httpd


def _heartbeat(engine):
    while True:
        time.sleep(120)
        try:
            n = len(engine.watched_names())
            logging.getLogger("butler.webui").info("心跳：服务运行中，监听 %d 个会话", n)
        except Exception:
            pass


def serve(engine, config_path, host="127.0.0.1", port=8123, open_browser=True):
    httpd = create_server(engine, config_path, host, port)
    url = f"http://{host}:{port}/"
    print(f"[webui] 已启动：{url}")
    threading.Thread(target=_heartbeat, args=(engine,), daemon=True).start()
    if open_browser:
        threading.Timer(1.0, lambda: _safe_open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[webui] 关闭中...")
    finally:
        httpd.server_close()


def _safe_open(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass


# ---------------------------------------------------------------- 页面
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>喵管家 · 控制台</title>
<style>
  :root{
    --bg:#fbf6ee; --bg2:#f4ede0;
    --card:#ffffff; --ink:#3f3a33; --ink-soft:#6b6459; --muted:#a49a8c;
    --line:#efe7da; --line-strong:#e6dcc9;
    --mint:#5fc0a0; --mint-deep:#3ea883; --mint-soft:#e7f6ef;
    --coral:#ff9f7a; --coral-deep:#f4825a; --coral-soft:#ffece3;
    --radius:18px;
  }
  *{box-sizing:border-box}
  html,body{margin:0}
  body{
    font-family:"PingFang SC","Microsoft YaHei",-apple-system,system-ui,"Segoe UI",sans-serif;
    background:
      radial-gradient(1200px 620px at 8% -12%, #eafaf2 0%, transparent 55%),
      radial-gradient(1000px 520px at 102% -2%, #fff0e6 0%, transparent 52%),
      linear-gradient(180deg,var(--bg),var(--bg2));
    background-attachment:fixed;
    color:var(--ink); line-height:1.55; -webkit-font-smoothing:antialiased;
  }
  header{
    position:sticky; top:0; z-index:50;
    display:flex; align-items:center; gap:12px;
    padding:13px 26px;
    background:linear-gradient(135deg,#b8ecd6 0%,#ffe0c7 100%);
    color:#2f4a3e; font-size:19px; font-weight:800; letter-spacing:.4px;
    box-shadow:0 6px 22px rgba(150,120,80,.14);
    border-bottom:1px solid rgba(255,255,255,.6);
    backdrop-filter:blur(6px);
  }
  header .logo{
    width:40px; height:40px; border-radius:14px; flex:0 0 auto;
    display:grid; place-items:center; font-size:22px;
    background:linear-gradient(135deg,#ffffff,#f1fff8);
    box-shadow:0 3px 10px rgba(120,100,70,.18), inset 0 0 0 2px rgba(255,255,255,.85);
  }
  header .brand-sub{font-size:12.5px; font-weight:500; color:#5a7a6b; opacity:.92}
  /* ===== 布局：侧边栏 + 主内容区 ===== */
  .app{display:flex; min-height:100vh}
  .sidebar{
    width:236px; flex:0 0 236px; position:sticky; top:0; align-self:flex-start;
    height:100vh; padding:20px 14px; display:flex; flex-direction:column; gap:16px;
    background:linear-gradient(180deg,#ffffff,#fdf7ee);
    border-right:1px solid var(--line);
    box-shadow:6px 0 26px rgba(150,120,80,.06);
  }
  .brand{display:flex; align-items:center; gap:11px; padding:4px 8px 8px}
  .brand .logo{
    width:44px; height:44px; border-radius:14px; flex:0 0 auto;
    display:grid; place-items:center; font-size:23px;
    background:linear-gradient(135deg,#b8ecd6,#ffe0c7);
    box-shadow:0 4px 12px rgba(120,100,70,.16), inset 0 0 0 2px rgba(255,255,255,.85);
  }
  .brand .b-name{font-size:18px; font-weight:800; color:var(--ink); letter-spacing:.5px}
  .brand .b-sub{font-size:11.5px; color:var(--muted); margin-top:1px}
  .nav{display:flex; flex-direction:column; gap:4px}
  .navitem{
    display:flex; align-items:center; gap:11px; width:100%;
    padding:10px 13px; border-radius:12px; border:none; cursor:pointer;
    background:transparent; color:var(--ink-soft); font-size:14px; font-weight:600;
    box-shadow:none; transition:.16s; text-align:left;
  }
  .navitem .ni-ico{font-size:17px; line-height:1}
  .navitem:hover{background:#f5f9f6; color:var(--ink); transform:none; box-shadow:none}
  .navitem.active{background:linear-gradient(135deg,var(--mint-soft),#fff3ea); color:#2f7d63; box-shadow:inset 0 0 0 1.5px rgba(95,192,160,.35)}
  .side-foot{margin-top:auto; padding:11px 13px; border-radius:12px; background:#f7fbf8; font-size:13px; color:var(--ink-soft)}
  .main{flex:1; min-width:0; display:flex; flex-direction:column}
  .topbar{
    position:sticky; top:0; z-index:40;
    display:flex; align-items:center; gap:18px; flex-wrap:wrap;
    padding:14px 26px;
    background:rgba(255,255,255,.84); backdrop-filter:blur(10px);
    border-bottom:1px solid var(--line);
    box-shadow:0 4px 18px rgba(150,120,80,.05);
  }
  .tb-title{font-size:16px; font-weight:800; color:var(--ink)}
  .tb-title .tb-sub{font-size:12.5px; font-weight:500; color:var(--muted)}
  .tb-switch{display:flex; gap:16px; align-items:center; flex-wrap:wrap}
  .tb-dd{margin-left:auto}
  .content{padding:24px 26px 60px; width:100%; max-width:1080px; margin:0 auto}
  .panel{display:none}
  .panel.active{display:block; animation:fade .25s ease}
  @keyframes fade{from{opacity:0; transform:translateY(6px)} to{opacity:1; transform:none}}
  .card{
    background:var(--card); border:1px solid var(--line); border-radius:var(--radius);
    box-shadow:0 8px 28px rgba(150,120,80,.10);
    padding:22px; margin-bottom:20px;
    transition:box-shadow .25s ease, transform .25s ease;
  }
  .card:hover{box-shadow:0 13px 36px rgba(150,120,80,.15)}
  .card h2{
    margin:0 0 16px; font-size:17px; font-weight:800; color:var(--ink);
    display:flex; align-items:center; gap:10px;
  }
  .card h2::before{
    content:""; width:6px; height:20px; border-radius:6px; flex:0 0 auto;
    background:linear-gradient(180deg,var(--mint),var(--coral));
  }
  .row{display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:12px}
  input[type=text],input[type=password],select,textarea{
    padding:9px 12px; border:1.5px solid var(--line-strong); border-radius:11px;
    font-size:14px; color:var(--ink); background:#fffdf9; transition:.18s; font-family:inherit;
  }
  input::placeholder,textarea::placeholder{color:#c2b8a9}
  input[type=text]:focus,input[type=password]:focus,select:focus,textarea:focus{
    outline:none; border-color:var(--mint); box-shadow:0 0 0 4px rgba(95,192,160,.15); background:#fff;
  }
  button{
    padding:9px 16px; border:none; border-radius:11px; cursor:pointer;
    font-size:14px; font-weight:600; font-family:inherit;
    background:linear-gradient(135deg,#6fd0ae,#3ea883); color:#fff;
    box-shadow:0 4px 12px rgba(62,168,131,.28);
    transition:transform .12s ease, box-shadow .18s ease, opacity .18s ease;
  }
  button:hover{transform:translateY(-1px); box-shadow:0 7px 18px rgba(62,168,131,.34)}
  button:active{transform:translateY(0) scale(.98)}
  button.sec{background:#fbf6ee; color:#5b5348; border:1.5px solid var(--line-strong); box-shadow:none}
  button.sec:hover{background:#fff; border-color:#d8cdb8}
  button.danger{background:linear-gradient(135deg,#ffab8c,#f4825a); box-shadow:0 4px 12px rgba(244,130,90,.30)}
  button.danger:hover{box-shadow:0 7px 18px rgba(244,130,90,.36)}
  table{width:100%; border-collapse:collapse; font-size:14px}
  th,td{text-align:left; padding:11px 10px; border-bottom:1px solid var(--line)}
  thead th{font-size:12.5px; color:var(--muted); font-weight:700; letter-spacing:.3px; background:#fdf9f2}
  tbody tr{transition:background .15s}
  tbody tr:hover{background:#fdf9f2}
  .badge{padding:3px 10px; border-radius:999px; font-size:12px; font-weight:700}
  .b-owner{background:#ffe1d8;color:#c0472a} .b-admin{background:#fdf0cf;color:#a9772a} .b-normal{background:#e6f6ef;color:#2f8a6b}
  .clist{max-height:360px; overflow:auto; border:1.5px solid var(--line); border-radius:14px; background:#fffdf9}
  .crow{display:flex; align-items:center; gap:10px; padding:10px 12px; border-bottom:1px solid #f5efe6}
  .crow:last-child{border-bottom:none}
  .crow:hover{background:#f7fbf8}
  .crow .u{color:var(--muted); font-size:12px}
  .tag{font-size:12px; padding:2px 9px; border-radius:999px; background:#f1eee7; color:#6b6358}
  .tag.grp{background:var(--mint-soft); color:#2f8a6b}
  .toast{
    position:fixed; top:18px; right:18px; z-index:99;
    background:linear-gradient(135deg,#4a4a4a,#2b2b2b); color:#fff;
    padding:12px 18px; border-radius:12px; font-size:14px;
    opacity:0; transform:translateY(-8px); transition:.3s; box-shadow:0 10px 30px rgba(0,0,0,.2);
  }
  .toast.show{opacity:.97; transform:translateY(0)}
  label.chk{display:flex; align-items:center; gap:7px; font-size:14px; cursor:pointer; color:var(--ink-soft)}
  input[type=checkbox]{accent-color:var(--mint); width:16px; height:16px; cursor:pointer}
  .muted{color:var(--muted); font-size:13px}
  .grow{flex:1; min-width:160px}
  .logbox{
    background:linear-gradient(180deg,#1f2937,#111827); color:#d7e0ea;
    font-family:"Cascadia Code",Consolas,"Courier New",monospace; font-size:12.5px; line-height:1.6;
    height:340px; overflow:auto; border-radius:14px; padding:14px;
    box-shadow:inset 0 2px 10px rgba(0,0,0,.30);
  }
  .logline{white-space:pre-wrap; word-break:break-all}
  .logline.ERROR{color:#ff8a80}.logline.WARNING{color:#ffca6b}.logline.INFO{color:#8fd3ff}.logline.DEBUG{color:#9aa4af}
  hr{border:none; border-top:1px dashed var(--line-strong); margin:16px 0}
  #masterDot,#logDot{font-weight:700}
  @media(max-width:820px){
    .app{flex-direction:column}
    .sidebar{position:static; width:auto; height:auto; flex-direction:row; align-items:center; gap:10px; padding:10px 14px; overflow-x:auto; border-right:none; border-bottom:1px solid var(--line)}
    .brand{padding:0 6px 0 0; flex:0 0 auto}
    .brand .b-sub{display:none}
    .nav{flex-direction:row; gap:6px; flex:1 1 auto}
    .navitem{white-space:nowrap; padding:8px 12px; width:auto}
    .side-foot{display:none}
    .topbar{padding:12px 16px}
    .content{padding:16px 12px 40px}
  }
  @media(max-width:640px){
    .card{padding:16px; border-radius:15px}
    th,td{padding:9px 7px}
    .tb-title .tb-sub{display:none}
  }
</style>
</head>
<body>
<div class="app">
  <aside class="sidebar">
    <div class="brand"><span class="logo">🐱</span><div class="btext"><div class="b-name">喵管家</div><div class="b-sub">本地控制台</div></div></div>
    <nav class="nav" id="nav">
      <button class="navitem active" data-panel="roster"><span class="ni-ico">📋</span><span>名单</span></button>
      <button class="navitem" data-panel="contacts"><span class="ni-ico">👥</span><span>通讯录</span></button>
      <button class="navitem" data-panel="settings"><span class="ni-ico">⚙️</span><span>机器人设置</span></button>
      <button class="navitem" data-panel="memory"><span class="ni-ico">🧠</span><span>记忆管理</span></button>
      <button class="navitem" data-panel="llm"><span class="ni-ico">🔌</span><span>大模型</span></button>
      <button class="navitem" data-panel="logs"><span class="ni-ico">📜</span><span>实时日志</span></button>
      <button class="navitem" data-panel="persona"><span class="ni-ico">🎭</span><span>人格设定</span></button>
    </nav>
    <div class="side-foot"><span id="masterDot" style="font-weight:700;color:#3ea883">● 运行中</span></div>
  </aside>
  <div class="main">
    <div class="topbar">
      <div class="tb-title">喵管家 <span class="tb-sub">· 本地控制台</span></div>
      <div class="tb-switch">
        <label class="chk"><input type="checkbox" id="swMaster" onchange="quickToggle('bot_enabled',this.checked)"> 总开关</label>
        <label class="chk"><input type="checkbox" id="swReply" onchange="quickToggle('auto_reply',this.checked)"> 自动回复</label>
        <label class="chk"><input type="checkbox" id="swForward" onchange="quickToggle('auto_forward',this.checked)"> 自动转发</label>
      </div>
      <span class="muted tb-dd" id="dd"></span>
    </div>
    <div class="content">
      <section class="panel active" data-panel="roster">
  <div class="card">
    <h2>① 当前名单</h2>
    <div class="row">
      <input type="text" id="addName" placeholder="昵称(微信显示名)">
      <select id="addRole"><option value="normal">普通</option><option value="admin">管理</option></select>
      <input type="text" id="addRemark" placeholder="备注(可选)">
      <button onclick="addOne()">+ 手工添加</button>
      <span class="muted">提示：主人(OWNER)请在下方"机器人设置 → 主人号"里设置</span>
    </div>
    <table><thead><tr><th>昵称</th><th>角色</th><th>人格</th><th>备注</th><th style="width:90px">操作</th></tr></thead>
      <tbody id="rosterBody"></tbody></table>
  </div>

      </section>
      <section class="panel" data-panel="contacts">
  <div class="card">
    <h2>② 从微信通讯录添加</h2>
    <div class="row">
      <input type="text" id="kw" class="grow" placeholder="搜索昵称/备注/微信号，回车搜索">
      <button class="sec" onclick="loadContacts()">🔍 搜索/刷新</button>
    </div>
    <div class="row">
      <label class="chk"><input type="checkbox" id="fExGroup" onchange="renderContacts()"> 排除群聊</label>
      <label class="chk"><input type="checkbox" id="fOnlyFriend" onchange="renderContacts()"> 仅好友(非群)</label>
      <label class="chk"><input type="checkbox" id="fExExist" onchange="renderContacts()"> 排除已在名单</label>
      <label class="chk"><input type="checkbox" id="fExAdmin" onchange="renderContacts()"> 排除已有管理</label>
      <button class="sec" onclick="selectAll(true)">全选可见</button>
      <button class="sec" onclick="selectAll(false)">清空选择</button>
      <span class="muted" id="cnt"></span>
    </div>
    <div class="clist" id="clist"><div class="muted" style="padding:12px">点击"搜索/刷新"加载微信通讯录（默认显示最近会话+全部群）</div></div>
    <div class="row" style="margin-top:12px">
      <span>选中项设为：</span>
      <select id="bulkRole"><option value="normal">普通</option><option value="admin">管理</option></select>
      <button onclick="addSelected()">加入名单</button>
      <label class="chk"><input type="checkbox" id="autoLearn" checked> 添加后自动学习历史</label>
    </div>
  </div>

      </section>
      <section class="panel" data-panel="settings">
  <div class="card">
    <h2>③ 机器人设置</h2>
    <div class="row">
      <label class="chk"><input type="checkbox" id="autoReply"> 开启自动回复（代理回复）</label>
      <label class="chk"><input type="checkbox" id="autoForward"> 开启自动转发（转给主人其他号）</label>
    </div>
    <div class="row">
      <span>转发目标(逗号分隔)：</span>
      <input type="text" id="ftargets" class="grow" placeholder="我的备用号, 我的小号">
    </div>
    <div class="row">
      <span>主人号(最高权限，逗号分隔)：</span>
      <input type="text" id="owners" class="grow" placeholder="你的主号昵称">
    </div>
    <div class="row">
      <button onclick="saveSettings()">保存设置</button>
      <button class="sec" onclick="saveOwners()">保存主人号</button>
    </div>
  </div>

      </section>
      <section class="panel" data-panel="memory">
  <div class="card">
    <h2>④ 记忆管理（管理员统一查看）</h2>
    <div class="row">
      <button class="sec" onclick="memOverview()">🔄 刷新记忆</button>
      <input type="text" id="memKw" placeholder="搜索记忆关键词，回车">
      <button class="sec" onclick="memSearch()">🔍 检索</button>
      <span class="muted">私聊记忆按人隔离，此处供管理员统一查看/清理</span>
    </div>
    <div id="memSummary" class="muted"></div>
    <table><thead><tr><th>昵称</th><th>角色</th><th>长期段</th><th>字数</th><th>短期轮</th><th>待总结</th><th>操作</th></tr></thead>
      <tbody id="memBody"></tbody></table>
    <div id="memView" style="display:none;margin-top:10px">
      <div class="row"><b id="memViewTitle"></b>
        <button class="sec" onclick="document.getElementById('memView').style.display='none'">关闭</button></div>
      <pre id="memViewBody" style="white-space:pre-wrap;background:#f8fafc;border:1px solid #eee;border-radius:8px;padding:10px;max-height:300px;overflow:auto;font-size:13px"></pre>
    </div>
    <div id="memResults"></div>
    <div class="row" style="margin-top:10px">
      <input type="text" id="memAddName" placeholder="昵称">
      <input type="text" id="memAddText" class="grow" placeholder="手工追加一条记忆内容">
      <button onclick="memAdd()">+ 添加记忆</button>
    </div>
  </div>

      </section>
      <section class="panel" data-panel="llm">
  <div class="card">
    <h2>⑤ 大模型设置（AI 聊天与"严重度"转发判定）</h2>
    <div class="row">
      <span style="width:150px">API Key：</span>
      <input type="password" id="llmKey" class="grow" placeholder="sk-...（未配置）">
    </div>
    <div class="row">
      <span style="width:150px">Base URL(反代/官方)：</span>
      <input type="text" id="llmBase" class="grow" placeholder="https://api.deepseek.com">
    </div>
    <div class="row">
      <span>模型：</span><input type="text" id="llmModel" style="width:180px">
      <span>温度：</span><input type="text" id="llmTemp" style="width:70px">
      <span>最大Token：</span><input type="text" id="llmMax" style="width:80px">
      <span>决策模式：</span>
      <select id="llmMode">
        <option value="llm">llm（AI判严重度·推荐）</option>
        <option value="hybrid">hybrid（规则+AI）</option>
        <option value="rule">rule（仅关键词）</option>
      </select>
    </div>
    <div class="row">
      <button onclick="llmSave()">保存</button>
      <button class="sec" onclick="llmTest()">测试连接</button>
      <button class="sec" onclick="llmReuse()">复用 master 配置</button>
      <span id="llmStatus" class="muted"></span>
    </div>
    <div class="muted">Key 保存后不回显（留空=不修改）。转发由 AI 判断严重度：只有"严重/需本人处理"才转发，其余为 AI 正常回复（不再随便转发）。</div>
    <hr style="border:none;border-top:1px solid #eee;margin:12px 0">
    <div class="muted" style="font-weight:600;color:#374151">接入 dsh-our-free-model 本地反代（登录第三方账号用免费模型）</div>
    <div class="row">
      <span style="width:150px">反代 Base URL：</span>
      <input type="text" id="pxBase" class="grow" placeholder="http://127.0.0.1:8326/v1（dsh 面板复制）">
    </div>
    <div class="row">
      <span style="width:150px">反代 Key：</span>
      <input type="password" id="pxKey" class="grow" placeholder="dsh「本地转发」里的 Key（可留空试 public）">
    </div>
    <div class="row">
      <button class="sec" onclick="dshAuto()">自动探测本机 dsh 网关</button>
      <button class="sec" onclick="dshProbe()">探测/刷新模型</button>
      <span>模型：</span>
      <select id="pxModel" style="min-width:220px"><option value="">（先探测）</option></select>
      <button onclick="dshApply()">应用为当前大模型</button>
      <span id="pxStat" class="muted"></span>
    </div>
    <div class="muted">在 dsh-our-free-model 的「设置 → 本地转发」启用后，复制 base URL 与 Key 填这里；先在 dsh 里登录 CodeArts/Qoder/TRAE/Cline/Gemini 等账号，模型清单会随之出现。</div>
  </div>

      </section>
      <section class="panel" data-panel="logs">
  <div class="card">
    <h2>⑥ 实时日志 <span id="logDot" style="color:#22c55e;font-size:13px">● 运行中</span></h2>
    <div class="row">
      <button id="logBtn" class="sec" onclick="logToggle()">暂停</button>
      <label class="chk"><input type="checkbox" id="logAuto" checked> 自动滚动</label>
      <button class="sec" onclick="logClear()">清屏</button>
      <span id="logStat" class="muted"></span>
    </div>
    <div id="logBox" class="logbox"></div>
    <div class="muted">每 1.5 秒自动刷新；显示最近日志（接收/决策/AI 回复/转发/错误/心跳）。用于确认服务是否在运行。</div>
  </div>

      </section>
      <section class="panel" data-panel="persona">
  <div class="card">
    <h2>⑦ 人格设定</h2>
    <div class="muted" style="margin-bottom:8px">在「① 当前名单」的"人格"列为每个监听对象选择；下面可新建/编辑人格文本（内置人格也可改文案）。</div>
    <table><thead><tr><th>人格</th><th>来源</th><th>操作</th></tr></thead><tbody id="personaBody"></tbody></table>
    <div class="row" style="margin-top:12px">
      <input type="text" id="pTitle" placeholder="人格标题（如：贴心闺蜜）" style="width:260px">
      <button class="sec" onclick="personaNew()">清空 / 新建</button>
      <span id="pEditHint" class="muted"></span>
    </div>
    <div class="muted" style="margin:8px 0 4px">人格提示词（描述这个 AI 该如何说话/性格/称呼/边界）：</div>
    <textarea id="pPrompt" style="width:100%;height:130px;padding:8px;border:1px solid #d1d5db;border-radius:7px;font-size:13px;font-family:inherit" placeholder="例如：你是一个贴心、话不多的助理，说话口语化、一句一条，不擅自替主人答应钱财类的事，遇到重要的事说会转告主人……"></textarea>
    <div class="row" style="margin-top:8px">
      <button onclick="personaSave()">保存人格</button>
    </div>
  </div>
      </section>
    </div>
  </div>
</div>
<div class="toast" id="toast"></div>
<script>
let STATE = {roster:[], settings:{}, owners:[]};
let ALL = []; // contacts
let SELECTED = new Set(); // usernames

function toast(msg){ const t=document.getElementById('toast'); t.textContent=msg; t.classList.add('show'); setTimeout(()=>t.classList.remove('show'),1800); }

async function api(path, opt){
  const r = await fetch(path, opt);
  if(!r.ok) throw new Error('HTTP '+r.status);
  return await r.json();
}

async function refresh(){
  STATE = await api('/api/state');
  document.getElementById('dd').textContent = '· '+ (STATE.data_dir||'');
  renderRoster();
  renderPersonaList();
  document.getElementById('autoReply').checked = !!STATE.settings.auto_reply;
  document.getElementById('autoForward').checked = !!STATE.settings.auto_forward;
  const _on = (STATE.settings.bot_enabled !== false);
  document.getElementById('swMaster').checked = _on;
  document.getElementById('swReply').checked = !!STATE.settings.auto_reply;
  document.getElementById('swForward').checked = !!STATE.settings.auto_forward;
  const _dot = document.getElementById('masterDot');
  _dot.textContent = _on ? '● 运行中' : '● 已暂停';
  _dot.style.color = _on ? '#16a34a' : '#ef4444';
  document.getElementById('ftargets').value = (STATE.settings.forward_targets||[]).join(', ');
  document.getElementById('owners').value = (STATE.owners||[]).join(', ');
  renderContacts();
  await llmLoad();
}

function roleBadge(r){
  const map={owner:['主人','b-owner'],admin:['管理','b-admin'],normal:['普通','b-normal']};
  const [t,c]=map[r]||[r,'b-normal']; return `<span class="badge ${c}">${t}</span>`;
}

function personaOptions(sel){
  const ps=STATE.personas||[];
  return '<option value="">默认</option>'+ps.map(x=>`<option value="${escAttr(x.id)}" ${sel===x.id?'selected':''}>${esc(x.title)}</option>`).join('');
}
function renderRoster(){
  const tb=document.getElementById('rosterBody'); tb.innerHTML='';
  if(!STATE.roster.length){ tb.innerHTML='<tr><td colspan=5 class="muted">名单为空</td></tr>'; return; }
  for(const p of STATE.roster){
    const tr=document.createElement('tr');
    const isOwner = p.role==='owner';
    tr.innerHTML=`<td>${esc(p.name)}</td>
      <td>${isOwner? roleBadge('owner') : `<select onchange="changeRole('${escAttr(p.name)}',this.value)">
          <option value="normal" ${p.role==='normal'?'selected':''}>普通</option>
          <option value="admin" ${p.role==='admin'?'selected':''}>管理</option></select>`}</td>
      <td><select onchange="setPersona('${escAttr(p.name)}',this.value)">${personaOptions(p.persona)}</select></td>
      <td class="muted">${esc(p.remark||'')}</td>
      <td>${isOwner?'<span class="muted">—</span>':`<button class="sec" onclick="learnHistory('${escAttr(p.name)}')">📖学习</button> <button class="danger" onclick="delPerson('${escAttr(p.name)}')">删除</button>`}</td>`;
    tb.appendChild(tr);
  }
}

function existingNames(){ return new Set(STATE.roster.map(p=>p.name)); }
function existingAdmins(){ return new Set(STATE.roster.filter(p=>p.role==='admin').map(p=>p.name)); }

function filtered(){
  const exGroup=document.getElementById('fExGroup').checked;
  const onlyFriend=document.getElementById('fOnlyFriend').checked;
  const exExist=document.getElementById('fExExist').checked;
  const exAdmin=document.getElementById('fExAdmin').checked;
  const en=existingNames(), ea=existingAdmins();
  return ALL.filter(c=>{
    if(exGroup && c.is_group) return false;
    if(onlyFriend && c.is_group) return false;
    if(exExist && en.has(c.name)) return false;
    if(exAdmin && ea.has(c.name)) return false;
    return true;
  });
}

function renderContacts(){
  const box=document.getElementById('clist');
  const list=filtered();
  document.getElementById('cnt').textContent = `共 ${list.length} 项`;
  if(!list.length){ box.innerHTML='<div class="muted" style="padding:12px">没有匹配的联系人</div>'; return; }
  box.innerHTML='';
  for(const c of list){
    const row=document.createElement('div'); row.className='crow';
    const checked = SELECTED.has(c.username)?'checked':'';
    row.innerHTML=`<input type="checkbox" ${checked} onchange="toggleSel('${escAttr(c.username)}',this.checked)">
      <span>${esc(c.name)}</span>
      <span class="u">${esc(c.username)}</span>
      ${c.is_group?'<span class="tag grp">群</span>':''}
      ${c.member_count?`<span class="tag">${c.member_count}人</span>`:''}`;
    box.appendChild(row);
  }
}

function toggleSel(u,on){ if(on) SELECTED.add(u); else SELECTED.delete(u); }
function selectAll(on){
  const list=filtered(); if(on){ list.forEach(c=>SELECTED.add(c.username)); } else { SELECTED.clear(); }
  renderContacts();
}

async function loadContacts(){
  const q=document.getElementById('kw').value.trim();
  document.getElementById('clist').innerHTML='<div class="muted" style="padding:12px">加载中…（首次连接微信可能需数秒）</div>';
  try{
    const r=await api('/api/contacts?q='+encodeURIComponent(q));
    ALL=r.contacts||[];
    if(q) ALL.forEach(c=>{ if(!SELECTED.has(c.username)) {} });
    renderContacts();
    toast('已加载 '+ALL.length+' 项');
  }catch(e){ document.getElementById('clist').innerHTML='<div class="muted" style="padding:12px">加载失败：'+e+'</div>'; }
}

async function addOne(){
  const name=document.getElementById('addName').value.trim();
  if(!name){ toast('请输入昵称'); return; }
  const role=document.getElementById('addRole').value;
  const remark=document.getElementById('addRemark').value.trim();
  const r=await api('/api/roster/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,role,remark})});
  if(r.ok){ document.getElementById('addName').value=''; document.getElementById('addRemark').value=''; toast('已添加'); await refresh();
    const al=document.getElementById('autoLearn'); if(al && al.checked) await learnHistory(name); }
}

async function addSelected(){
  const role=document.getElementById('bulkRole').value;
  const items=[];
  for(const u of SELECTED){
    const c=ALL.find(x=>x.username===u); if(!c) continue;
    items.push({name:c.name, role, remark: c.username});
  }
  if(!items.length){ toast('请先勾选联系人'); return; }
  const r=await api('/api/roster/bulk',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items})});
  toast('已加入 '+r.added+' 个'+(r.skipped?('，跳过 '+r.skipped+' 个'):''));
  SELECTED.clear(); await refresh();
  const al=document.getElementById('autoLearn');
  if(al && al.checked){ for(const it of items){ await learnHistory(it.name); } }
}

async function changeRole(name,role){
  const r=await api('/api/roster/role',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,role})});
  if(!r.ok) toast(r.msg||'失败'); await refresh();
}
async function delPerson(name){
  const r=await api('/api/roster/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
  if(!r.ok) toast(r.msg||'失败'); await refresh();
}

async function saveSettings(){
  const body={auto_reply:document.getElementById('autoReply').checked,
              auto_forward:document.getElementById('autoForward').checked,
              forward_targets:document.getElementById('ftargets').value};
  const r=await api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.ok){ toast('设置已保存'); await refresh(); }
}
async function saveOwners(){
  const owners=document.getElementById('owners').value.split(/[,，]/).map(s=>s.trim()).filter(Boolean);
  const r=await api('/api/owners',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({owners})});
  if(r.ok){ toast(r.msg||'主人号已保存'); await refresh(); }
  else { toast(r.msg||'保存失败'); }
}

function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function escAttr(s){ return esc(s).replace(/'/g,'&#39;'); }
document.getElementById('kw').addEventListener('keydown', e=>{ if(e.key==='Enter') loadContacts(); });

async function memOverview(){
  const r=await api('/api/memory');
  const tb=document.getElementById('memBody'); tb.innerHTML='';
  if(!r.enabled){ document.getElementById('memSummary').textContent='记忆模块未启用'; return; }
  document.getElementById('memSummary').textContent='共 '+r.people.length+' 人';
  if(!r.people.length){ tb.innerHTML='<tr><td colspan=7 class="muted">暂无记忆</td></tr>'; return; }
  for(const p of r.people){
    const tr=document.createElement('tr');
    tr.innerHTML=`<td>${esc(p.name)}</td><td>${esc(p.role)}</td><td>${p.blocks}</td><td>${p.long_term_chars}</td><td>${p.context_turns}</td><td>${p.pending}</td>
      <td><button class="sec" onclick="memView('${escAttr(p.name)}')">查看</button> <button class="danger" onclick="memClear('${escAttr(p.name)}')">清空</button></td>`;
    tb.appendChild(tr);
  }
}
async function memView(name){
  const r=await api('/api/memory/get?name='+encodeURIComponent(name));
  document.getElementById('memView').style.display='block';
  document.getElementById('memViewTitle').textContent='【'+name+'】记忆';
  const txt = r.long_term || '（暂无长期记忆）';
  const ctx = (r.context||[]).map(m=>`${m.role}: ${m.content}`).join('\n');
  document.getElementById('memViewBody').textContent = txt + (ctx?('\n\n--- 最近上下文 ---\n'+ctx):'');
}
async function memSearch(){
  const q=document.getElementById('memKw').value.trim(); if(!q){toast('输入关键词');return;}
  const r=await api('/api/memory/search?q='+encodeURIComponent(q));
  const box=document.getElementById('memResults');
  if(!r.enabled){ box.innerHTML='<div class="muted">未启用</div>'; return; }
  if(!r.results.length){ box.innerHTML='<div class="muted" style="margin-top:8px">无匹配</div>'; return; }
  box.innerHTML='<div class="muted" style="margin-top:8px">命中 '+r.results.length+' 条：</div>'+
    r.results.map(h=>`<div class="crow"><span>[${esc(h.person)}·${esc(h.where)}]</span><span class="u">${esc(h.snippet)}</span></div>`).join('');
}
async function memClear(name){
  if(!confirm('确定清空「'+name+'」的全部记忆？')) return;
  await api('/api/memory/clear',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
  toast('已清空'); memOverview();
}
async function memAdd(){
  const name=document.getElementById('memAddName').value.trim();
  const summary=document.getElementById('memAddText').value.trim();
  if(!name||!summary){toast('填写昵称和内容');return;}
  await api('/api/memory/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,summary})});
  document.getElementById('memAddText').value=''; toast('已添加'); memOverview();
}
document.getElementById('memKw').addEventListener('keydown', e=>{ if(e.key==='Enter') memSearch(); });

async function llmLoad(){
  try{
    const r=await api('/api/llm');
    document.getElementById('llmKey').placeholder = r.has_key ? ('已配置：'+r.key_masked+'（留空不改）') : 'sk-...（未配置）';
    document.getElementById('llmBase').value = r.base_url||'';
    document.getElementById('llmModel').value = r.model||'';
    document.getElementById('llmTemp').value = r.temperature;
    document.getElementById('llmMax').value = r.max_tokens;
    document.getElementById('llmMode').value = r.decision_mode||'llm';
    document.getElementById('llmStatus').textContent = r.llm_ready ? '✅ 大模型已就绪' : '⚠️ 未就绪：请填 Key 或点“复用 master 配置”';
  }catch(e){}
}
async function llmSave(){
  const body={api_key:document.getElementById('llmKey').value.trim(),
    base_url:document.getElementById('llmBase').value.trim(),
    model:document.getElementById('llmModel').value.trim(),
    temperature:document.getElementById('llmTemp').value,
    max_tokens:document.getElementById('llmMax').value,
    decision_mode:document.getElementById('llmMode').value};
  const r=await api('/api/llm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.ok){ document.getElementById('llmKey').value=''; toast('大模型设置已保存'); await llmLoad(); }
}
async function llmTest(){
  document.getElementById('llmStatus').textContent='测试中…';
  const r=await api('/api/llm/test',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  document.getElementById('llmStatus').textContent=(r.ok?'✅ ':'❌ ')+(r.msg||'');
}
async function llmReuse(){
  const r=await api('/api/llm/reuse_master',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  if(r.ok){ toast('已复用 master 配置'); await llmLoad(); } else { toast(r.msg||'失败'); }
}

let logSeq=0, logPaused=false, logTimer=null;
async function logPoll(){
  if(logPaused) return;
  try{
    const r=await api('/api/logs?after='+logSeq);
    const box=document.getElementById('logBox');
    if(r.lines && r.lines.length){
      const atBottom = box.scrollTop+box.clientHeight >= box.scrollHeight-40;
      for(const ln of r.lines){
        const d=document.createElement('div');
        d.className='logline '+(ln.level||'INFO');
        d.textContent=ln.text;
        box.appendChild(d);
      }
      while(box.childElementCount>800) box.removeChild(box.firstChild);
      logSeq=r.last;
      if(document.getElementById('logAuto').checked && atBottom) box.scrollTop=box.scrollHeight;
    }
    document.getElementById('logStat').textContent='更新 '+new Date().toLocaleTimeString()+' · 共'+box.childElementCount+'行';
    document.getElementById('logDot').style.color='#22c55e';
  }catch(e){
    document.getElementById('logDot').style.color='#ef4444';
    document.getElementById('logStat').textContent='日志接口异常：'+e;
  }
  logTimer=setTimeout(logPoll,1500);
}
function logToggle(){
  logPaused=!logPaused;
  document.getElementById('logBtn').textContent = logPaused?'继续':'暂停';
  document.getElementById('logDot').style.color = logPaused?'#f0b429':'#22c55e';
  document.getElementById('logDot').textContent = logPaused?'● 已暂停':'● 运行中';
  if(!logPaused) logPoll();
}
function logClear(){ document.getElementById('logBox').innerHTML=''; }

let editingPersona=null;
async function setPersona(name, persona){
  const r=await api('/api/roster/persona',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,persona})});
  if(r.ok){ toast('人格已更新'); await refresh(); }
}
async function learnHistory(name){
  toast('正在读取并学习「'+name+'」的历史聊天…（约数秒）');
  try{
    const r=await api('/api/learn_history',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
    if(r.ok){ toast('已学习「'+name+'」：历史 '+r.total+' 条 / 记忆 '+r.facts_count+' 条'); await refresh(); }
    else { toast('学习失败：'+(r.msg||'')); }
  }catch(e){ toast('学习失败：'+e); }
}
function renderPersonaList(){
  const tb=document.getElementById('personaBody'); if(!tb) return; tb.innerHTML='';
  const ps=STATE.personas||[];
  if(!ps.length){ tb.innerHTML='<tr><td colspan=3 class="muted">暂无</td></tr>'; return; }
  for(const x of ps){
    const tr=document.createElement('tr');
    tr.innerHTML=`<td>${esc(x.title)}</td><td>${x.builtin?'内置':'自定义'}</td>
      <td><button class="sec" onclick="personaEdit('${escAttr(x.id)}')">编辑</button>
      ${x.builtin?'':`<button class="danger" onclick="personaDel('${escAttr(x.id)}')">删除</button>`}</td>`;
    tb.appendChild(tr);
  }
}
function personaNew(){ editingPersona=null; document.getElementById('pTitle').value=''; document.getElementById('pPrompt').value=''; document.getElementById('pEditHint').textContent='新建模式'; }
async function personaEdit(id){
  const r=await api('/api/personas/get?id='+encodeURIComponent(id)); if(!r.persona) return;
  editingPersona=id;
  document.getElementById('pTitle').value=r.persona.title;
  document.getElementById('pPrompt').value=r.persona.prompt;
  document.getElementById('pEditHint').textContent='编辑中：'+r.persona.title;
}
async function personaSave(){
  const title=document.getElementById('pTitle').value.trim();
  const prompt=document.getElementById('pPrompt').value.trim();
  if(!title||!prompt){ toast('请填写标题和提示词'); return; }
  const body={title,prompt}; if(editingPersona) body.id=editingPersona;
  const r=await api('/api/personas',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.ok){ toast('人格已保存'); editingPersona=r.persona.id; document.getElementById('pEditHint').textContent='编辑中：'+r.persona.title; await refresh(); }
}
async function personaDel(id){
  if(!confirm('删除该人格？')) return;
  const r=await api('/api/personas/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
  if(r.ok){ toast('已删除'); await refresh(); } else { toast('内置人格不可删除'); }
}

async function dshAuto(){
  document.getElementById('pxStat').textContent='探测中…';
  try{
    const r=await api('/api/llm/autodetect');
    if(r.found && r.found.length){
      const f=r.found[0];
      document.getElementById('pxBase').value=f.base_url;
      fillPxModels(f.models);
      document.getElementById('pxStat').textContent='已发现 '+r.found.length+' 个网关（'+f.base_url+'）';
    } else {
      document.getElementById('pxStat').textContent='未发现本机 dsh 网关（请确认 dsh「本地转发」已开启）';
    }
  }catch(e){ document.getElementById('pxStat').textContent='探测失败：'+e; }
}
async function dshProbe(){
  const base=document.getElementById('pxBase').value.trim();
  const key=document.getElementById('pxKey').value.trim();
  if(!base){ toast('先填/自动探测 base URL'); return; }
  document.getElementById('pxStat').textContent='拉取模型…';
  const r=await api('/api/llm/probe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({base_url:base,api_key:key})});
  if(r.ok){ fillPxModels(r.models); document.getElementById('pxStat').textContent='共 '+r.count+' 个模型'; }
  else { document.getElementById('pxStat').textContent='失败：'+r.error; }
}
function fillPxModels(list){
  const sel=document.getElementById('pxModel'); sel.innerHTML='';
  (list||[]).forEach(m=>{ const o=document.createElement('option'); o.value=m; o.textContent=m; sel.appendChild(o); });
  if(!list||!list.length) sel.innerHTML='<option value="">（无模型）</option>';
}
async function dshApply(){
  const base=document.getElementById('pxBase').value.trim();
  const key=document.getElementById('pxKey').value.trim();
  const model=document.getElementById('pxModel').value;
  if(!base||!model){ toast('先探测并选择模型'); return; }
  const body={base_url:base, model, decision_mode:document.getElementById('llmMode').value};
  if(key) body.api_key=key;
  const r=await api('/api/llm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if(r.ok){ toast('已应用反代大模型'); await llmLoad(); }
  else { toast('应用失败'); }
}

async function quickToggle(key, val){
  const r=await api('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({[key]:val})});
  if(r.ok){
    const name = key==='bot_enabled'?'总开关':(key==='auto_reply'?'自动回复':'自动转发');
    toast(name+(val?'已开启':'已关闭'));
    await refresh();
  }
}

refresh();
logPoll();
</script>
<script>
(function(){
  var nav=document.getElementById('nav');
  if(nav){ nav.addEventListener('click', function(e){
    var b = e.target.closest ? e.target.closest('.navitem') : null;
    if(!b) return;
    var p = b.getAttribute('data-panel');
    var items = nav.querySelectorAll('.navitem');
    for(var i=0;i<items.length;i++){ items[i].classList.toggle('active', items[i]===b); }
    var ps = document.querySelectorAll('.panel');
    for(var j=0;j<ps.length;j++){ ps[j].classList.toggle('active', ps[j].getAttribute('data-panel')===p); }
  }); }
})();
</script>
</body>
</html>"""
