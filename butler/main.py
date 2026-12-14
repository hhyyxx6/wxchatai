# -*- coding: utf-8 -*-
"""启动入口：解析命令行参数，选网关与模型，组装出引擎并跑起来。

**文件作用**
项目的「装配线」。真正把各个零件拼成一个能跑的机器人：
config 读配置 → 选 gateway（真实微信 / Mock）→ 选 LLM（真实 / Fake）
→ 建 Storage / MemoryStore / AgentBrain / DecisionEngine → 塞进 ButlerEngine。

**包含内容**
  build_engine(cfg, use_mock)      工厂函数，返回 (engine, gateway, storage)；
                                   app_entry.py 和 webui 也复用它，避免各处重复装配
  main(argv)                       命令行主入口
  --demo                           本地演示：Mock 网关 + FakeLLM + 内置示例对话，
                                   不连微信不联网，把「记忆 → 决策 → 拟人回复」全流程
                                   跑一遍，方便第一次跑起来就看到效果
  --mock                           用假网关（仍可用真模型）
  --config / --log-level           指定配置文件与日志级别

**为什么要有 build_engine 这个工厂**
真实启动（app_entry）、网页控制台（scripts/run_webui.py）、演示（--demo）都需要同一套
装配逻辑，但参数不同。收在一个函数里，三处行为就不会跑偏。

**用法**
    python -m butler.main --config butler_config.json          # 真实运行
    python -m butler.main --config butler_config.json --mock --demo   # 离线演示
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

from .agent import DEFAULT_PERSONA, AgentBrain
from .config import EngineConfig, load_config
from .decision import DecisionEngine
from .engine import ButlerEngine
from .gateway import MockGateway, WechatautoGateway
from .llm import FakeLLM, LLMClient
from .memory import MemoryStore
from .storage import Storage

# wxchatai-master 项目目录（用于自动复用其 DeepSeek 配置作为默认大模型）
MASTER_DIR = os.environ.get("WXCHATAI_MASTER_DIR", "")


def _load_master_llm_env():
    """若环境变量未设置，则从 wxchatai-master/config.py 读取 DeepSeek 配置（不打印密钥）。"""
    try:
        import importlib.util
        if not MASTER_DIR:
            return
        p = os.path.join(MASTER_DIR, "config.py")
        if not os.path.exists(p):
            return
        spec = importlib.util.spec_from_file_location("master_config", p)
        mc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mc)
        os.environ.setdefault("DEEPSEEK_API_KEY", getattr(mc, "DEEPSEEK_API_KEY", "") or "")
        os.environ.setdefault("DEEPSEEK_BASE_URL", getattr(mc, "DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
        os.environ.setdefault("MODEL", getattr(mc, "MODEL", "deepseek-flash"))
    except Exception:
        pass


def build_brain(config: EngineConfig, llm_override=None) -> AgentBrain:
    """按配置组装大脑：优先用注入模型，其次 config.llm，其次环境变量/master 配置。"""
    _load_master_llm_env()
    llm = llm_override
    if llm is None and config.enable_agent:
        cfg = config.llm or {}
        api_key = cfg.get("api_key") or os.environ.get("DEEPSEEK_API_KEY", "")
        if api_key:
            llm = LLMClient(
                api_key=api_key,
                base_url=cfg.get("base_url") or os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
                model=cfg.get("model") or os.environ.get("MODEL", "deepseek-flash"),
                temperature=float(cfg.get("temperature", 0.85)),
                max_tokens=int(cfg.get("max_tokens", 320)),
            )
    memory = MemoryStore(
        config.memory_dir,
        context_turns=config.context_turns,
        log_threshold=config.memory_log_threshold,
    )
    decider = DecisionEngine(mode=config.decision_mode, llm=llm)
    return AgentBrain(
        llm=llm,
        memory=memory,
        decider=decider,
        persona_dir=config.persona_dir,
        default_persona=config.default_persona or DEFAULT_PERSONA,
        fewshot_dir=(config.fewshot_dir or None),
        context_turns=config.context_turns,
    )


def build_engine(config: EngineConfig, use_mock: bool, demo_brain: bool = False):
    gateway = MockGateway() if use_mock else WechatautoGateway()

    settings_path = os.path.join(os.path.abspath(config.data_dir), "settings.json")
    first_run = not os.path.exists(settings_path)
    storage = Storage(config.data_dir)
    if first_run and config.seed_settings:
        for k, v in config.seed_settings.items():
            if hasattr(storage.settings, k):
                setattr(storage.settings, k, v)
        storage.save_settings()

    brain = None
    if config.enable_agent:
        brain = build_brain(config, llm_override=(FakeLLM() if demo_brain else None))

    engine = ButlerEngine(gateway, storage, config, brain=brain)
    return engine, gateway, storage


def run_demo(config: EngineConfig) -> None:
    """Mock 网关 + 假模型演示：记忆 / 决策（回复或转发）/ 拟人回复 / 指令。"""
    from .models import Role

    engine, gw, storage = build_engine(config, use_mock=True, demo_brain=True)

    # 干净的演示名单
    for owner in config.owners:
        storage.upsert_person(owner, Role.OWNER, "主人")
    for p in config.initial_people:
        if p.get("name"):
            storage.upsert_person(p["name"], Role(p.get("role", "normal")), p.get("remark", ""))

    # 演示设置：两种能力都开、非免打扰、不做概率不回、缩短打字延迟
    s = storage.settings
    s.auto_reply = True
    s.auto_forward = True
    s.reply_skip_prob = 0.0
    s.avg_typing_speed = 0.005
    s.rand_typing_min = 0.0
    s.rand_typing_max = 0.01
    if not s.forward_targets:
        s.forward_targets = ["主人备用号"]
    s.quiet_start = "00:00"
    s.quiet_end = "00:00"
    storage.save_settings()

    engine.start()
    print("\n===== 管家演示（记忆 + 决策 + 拟人回复）=====")
    print("名单:", engine.watched_names(), "｜ 决策模式:", config.decision_mode, "\n")

    def step(title, who, text):
        gw.clear()
        print(f"▶ {title}\n   [{who}] {text}")
        gw.emit(who, text, sender=who)
        for w, t in gw.sent:
            print(f"   ↳ 发往 {w}: {t}")
        if not gw.sent:
            print("   （无发送，仅记录）")
        print()

    normal = next((p["name"] for p in config.initial_people if p.get("role", "normal") == "normal"), "同事A")
    admin = next((p["name"] for p in config.initial_people if p.get("role") == "admin"), None)
    owner = config.owners[0] if config.owners else "主人"

    step("场景1：普通消息(含'开会'敏感词) → 决策为转发", normal, "明天下午三点开会，你来吗")
    step("场景2：普通寒暄 → 决策为代理拟人回复", normal, "在吗")
    step("场景3：主人查看该人消息", owner, f"/view {normal}")
    step("场景4：主人让机器人回复", owner, f"/reply {normal} 收到，我会准时参加")
    if admin:
        step("场景5：管理员查看状态", admin, "/status")
    step("场景6：普通指定人尝试管理指令（应无效）", normal, "/autoforward off")

    # 展示记忆
    ctx = engine.brain.memory.get_context(normal)
    print(f"【记忆】已为「{normal}」记录 {len(ctx)} 条短期上下文；长期记忆："
          f"{'已有' if engine.brain.memory.get_long_term(normal) else '（累计日志达阈值后自动生成）'}")
    print("\n演示结束。")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="微信聊天机器人管家框架")
    parser.add_argument("--config", default="butler_config.json", help="配置文件路径(JSON)")
    parser.add_argument("--mock", action="store_true", help="使用 Mock 网关（不连微信）")
    parser.add_argument("--demo", action="store_true", help="以 Mock 网关运行演示流程")
    parser.add_argument("--log-level", default=None, help="日志级别 DEBUG/INFO/...")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    level = (args.log_level or config.logger_level or "INFO").upper()
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    if args.demo:
        run_demo(config)
        return 0

    engine, gw, storage = build_engine(config, use_mock=args.mock)
    engine.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n收到中断，正在退出...")
    finally:
        engine.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
