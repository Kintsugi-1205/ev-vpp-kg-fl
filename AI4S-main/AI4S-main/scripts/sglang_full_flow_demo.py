"""sglang + nanobot 全流程体验脚本。

把 LLMClient 显式指向给定 sglang 端点（默认避开 30000/30001），跑完整管线：
  health → 基础 chat → 多约束意图解析 → nanobot 编排(意图→工具→叙事→主动洞察)

用法：
    .venv/bin/python scripts/sglang_full_flow_demo.py --base-url http://127.0.0.1:38080
    .venv/bin/python scripts/sglang_full_flow_demo.py --base-url http://127.0.0.1:38080 --model /path/to/model
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from ev_charging.recsys.agents.orchestrator import Orchestrator
from ev_charging.recsys.agents.intent_parser import IntentParser
from ev_charging.recsys.serving.llm_client import LLMClient


def _rule(title: str) -> None:
    print(f"\n{'─' * 60}\n  {title}\n{'─' * 60}")


def main() -> int:
    parser = argparse.ArgumentParser(description="sglang + nanobot 全流程体验")
    # 优先级：--base-url > SGLANG_BASE_URL 环境变量 > 默认 38080（避开 30000/30001）
    parser.add_argument(
        "--base-url",
        default=os.environ.get("SGLANG_BASE_URL", "").strip() or "http://127.0.0.1:38080",
    )
    parser.add_argument("--model", default=None, help="覆盖 model id（默认用配置）")
    parser.add_argument("--user-id", default="demo_user")
    args = parser.parse_args()

    client = LLMClient(base_url=args.base_url, model=args.model)
    print(f"sglang 端点: {client.base_url}  model={client.model}")

    # --- 1. health ---
    _rule("① 健康检查")
    if not client.health_check():
        print("  ❌ 服务端不健康，退出"); return 1
    print(f"  ✅ 健康: {client.base_url}")

    # --- 2. 基础 chat ---
    _rule("② 基础对话（真实 LLM 推理）")
    t = time.time()
    resp = client.chat("用一句话介绍上海这座城市。", max_tokens=80, temperature=0.2)
    print(f"  ⏱ {time.time()-t:.1f}s | server model={resp.model}")
    print(f"  💬 {resp.content}")

    # --- 3. 多约束意图解析（价值点 #1）---
    _rule("③ 多约束意图解析（LLM 价值点 #1）")
    intent_parser = IntentParser(client)
    user_req = "明早跑长途，今晚充满，别太贵，绿电多点，家桩坏了"
    print(f"  用户原话: {user_req}")
    t = time.time()
    intent = intent_parser.parse(user_req)
    print(f"  ⏱ {time.time()-t:.1f}s 解析为结构化约束:")
    print(f"    充电目标: {intent.charge_to}{intent.charge_to_unit} | 预算偏好: {intent.budget}")
    print(f"    绿电偏好: {intent.green_pref} (权重 {intent.green_pref_weight}) | 时段: {intent.time_context}")
    print(f"    排除: {intent.exclude} | 置信度: {intent.confidence}")

    # --- 4. nanobot 全编排（意图→工具→叙事→主动洞察）---
    _rule("④ nanobot 全编排（意图→工具→跨域叙事→主动洞察）")
    orch = Orchestrator(llm_client=client)
    t = time.time()
    result = orch.chat(user_req, location=(31.2304, 121.4737), user_id=args.user_id)
    print(f"  ⏱ 端到端 {result.latency_ms:.0f}ms | grounded={result.grounded}")
    print(f"  📊 推荐站点数: {len(result.recommendations)}")
    for i, rec in enumerate(result.recommendations[:3], 1):
        name = rec.get("name") or rec.get("station_name", "?")
        print(f"    {i}. {name}  碳:{rec.get('carbon_kg','?')}kg 费:{rec.get('cost_cny','?')}元")
    print(f"  📣 主动洞察: {len(result.proactive)} 条")
    for s in result.proactive[:2]:
        print(f"    - [{s.severity}] {s.title}: {s.message}")
    _rule("💬 最终叙事（跨域推理，LLM 价值点 #2）")
    print(f"  {result.narrative}")

    print(f"\n{'═' * 60}\n  ✅ 全流程跑通：sglang 推理 + nanobot 编排 + 确定性引擎\n{'═' * 60}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
