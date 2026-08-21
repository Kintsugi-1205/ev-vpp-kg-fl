"""Phase 21B end-to-end MANUAL test: sglang + LLM layer verification.

NOTE: This is a manual diagnostic script, NOT collected by pytest
(requires a live sglang server; results are printed, not asserted).
Offline-safe coverage of ToolRegistry/IntentParser/Narrator lives in
tests/test_recsys_full.py.

This test requires a running sglang server with Qwen3.5-0.8B.
Start server first:
    python -m recsys.serving.sglang_server start

Then run:
    .venv/bin/python -m ev_charging.recsys.tests.manual_e2e_llm

Tests:
    1. sglang health check
    2. LLMClient chat completion
    3. IntentParser (LLM mode)
    4. Narrator (LLM mode + grounding validation)
    5. Orchestrator end-to-end
"""

from __future__ import annotations

import json
import sys
import time

# Add project root to path
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ev_charging.recsys.serving.llm_client import LLMClient
from ev_charging.recsys.serving.sglang_server import SGLangServer
from ev_charging.recsys.agents.intent_parser import IntentParser
from ev_charging.recsys.agents.narrator import Narrator, GroundingValidator
from ev_charging.recsys.agents.orchestrator import Orchestrator
from ev_charging.recsys.tools.registry import ToolRegistry


def test_health():
    """Test 1: sglang health check."""
    print("Test 1: sglang health check")
    server = SGLangServer()
    healthy = server.health()
    if healthy:
        print(f"  ✅ Server healthy at {server.base_url}")
    else:
        print(f"  ❌ Server not reachable at {server.base_url}")
        print("  → Start server: python -m recsys.serving.sglang_server start")
    return healthy


def test_llm_chat():
    """Test 2: LLMClient basic chat."""
    print("\nTest 2: LLMClient chat")
    client = LLMClient()
    try:
        resp = client.chat("用一句话介绍上海", max_tokens=64)
        print(f"  ✅ Response ({len(resp.content)} chars): {resp.content[:80]}...")
        print(f"     Model: {resp.model}, Tokens: {resp.usage}")
        return True
    except Exception as e:
        print(f"  ❌ Failed: {e}")
        return False


def test_intent_parser():
    """Test 3: IntentParser with LLM."""
    print("\nTest 3: IntentParser (LLM mode)")
    client = LLMClient()
    parser = IntentParser(client)

    test_cases = [
        "明早跑长途，今晚充满，别太贵，绿电多点",
        "下班顺路充个电，便宜点的，最好快充",
        "SOC只剩20%了急需充电，距离最近的快充站",
    ]

    all_ok = True
    for text in test_cases:
        try:
            intent = parser.parse(text)
            params = intent.to_optimizer_params()
            print(f"  ✅ '{text[:20]}...'")
            print(f"     → charge_to={intent.charge_to} pref_hour={intent.preferred_hour} "
                  f"green_w={intent.green_pref_weight} conf={intent.confidence:.2f}")
        except Exception as e:
            print(f"  ❌ '{text[:20]}...' failed: {e}")
            all_ok = False

    return all_ok


def test_narrator():
    """Test 4: Narrator with grounding validation."""
    print("\nTest 4: Narrator + GroundingValidator")
    client = LLMClient()
    narrator = Narrator(client)

    rec_data = {
        "recommendations": [{
            "station_name": "黄浦南京路充电站",
            "distance_km": 0.5,
            "hour": 2,
            "cost_cny": 9.75,
            "carbon_kg": 4.5,
            "grade": "A",
            "period": "valley",
            "green_ratio": 0.85,
        }]
    }

    try:
        text = narrator.narrate(rec_data, "今晚充满，省钱")
        grounding = narrator.validate(text, rec_data)
        print(f"  Narrative: {text[:100]}...")
        if grounding.is_grounded:
            print(f"  ✅ Grounding PASSED (all numbers verified)")
        else:
            print(f"  ⚠️  Grounding WARNING: ungrounded numbers {grounding.ungrounded}")
        return grounding.is_grounded
    except Exception as e:
        print(f"  ❌ Failed: {e}")
        return False


def test_tool_registry():
    """Test 5: ToolRegistry with LLM tool calling."""
    print("\nTest 5: ToolRegistry dispatch")
    reg = ToolRegistry()
    tools = reg.get_tool_definitions()
    print(f"  Registered tools: {len(tools)}")
    for t in tools:
        name = t["function"]["name"]
        desc = t["function"]["description"][:40]
        print(f"    - {name}: {desc}...")

    # Test each tool
    test_calls = [
        ("estimate_cost", {"kwh": 30, "hour": 2}),
        ("find_nearby_stations", {"latitude": 31.23, "longitude": 121.47}),
        ("get_ci_forecast", {"hour": 2}),
        ("grade_episode", {"ci_g_kwh": 150}),
    ]
    all_ok = True
    for name, args in test_calls:
        try:
            result = reg.dispatch(name, args)
            print(f"  ✅ {name}: {json.dumps(result, ensure_ascii=False)[:80]}")
        except Exception as e:
            print(f"  ❌ {name}: {e}")
            all_ok = False
    return all_ok


def test_orchestrator():
    """Test 6: Orchestrator end-to-end."""
    print("\nTest 6: Orchestrator end-to-end")
    orch = Orchestrator()

    start = time.time()
    result = orch.chat(
        "下班顺路充个电，便宜点的",
        location=(31.2304, 121.4737),
    )
    elapsed = time.time() - start

    print(f"  Narrative: {result.narrative[:100]}...")
    print(f"  Intent: charge_to={result.intent.charge_to if result.intent else None} "
          f"pref_hour={result.intent.preferred_hour if result.intent else None}")
    print(f"  Recommendations: {len(result.recommendations)} items")
    print(f"  Grounded: {result.grounded}")
    print(f"  Latency: {elapsed*1000:.0f}ms")
    if result.recommendations:
        top = result.recommendations[0]
        print(f"  Top pick: {top.get('station_name')} @ {top.get('hour')}:00 "
              f"¥{top.get('cost_cny', 0):.1f} {top.get('carbon_kg', 0):.1f}kg")
    return result.grounded


def main():
    print("=" * 60)
    print("Phase 21B End-to-End LLM Layer Test")
    print("=" * 60)

    results = {}

    # Test 1: Health check (gate)
    results["health"] = test_health()
    if not results["health"]:
        print("\n⚠️  sglang server not running. Only tool registry tests will pass.")
        print("   Start server: python -m recsys.serving.sglang_server start")

    # Test 2: LLM chat (requires server)
    if results["health"]:
        results["llm_chat"] = test_llm_chat()
    else:
        print("\nTest 2: LLMClient chat — SKIPPED (no server)")
        results["llm_chat"] = None

    # Test 3: Intent parser (requires server for LLM mode)
    if results["health"]:
        results["intent_parser"] = test_intent_parser()
    else:
        print("\nTest 3: IntentParser — SKIPPED (no server)")
        results["intent_parser"] = None

    # Test 4: Narrator (requires server)
    if results["health"]:
        results["narrator"] = test_narrator()
    else:
        print("\nTest 4: Narrator — SKIPPED (no server)")
        results["narrator"] = None

    # Test 5: Tool registry (no server needed)
    results["tool_registry"] = test_tool_registry()

    # Test 6: Orchestrator (requires server for full mode)
    if results["health"]:
        results["orchestrator"] = test_orchestrator()
    else:
        print("\nTest 6: Orchestrator — SKIPPED (no server)")
        results["orchestrator"] = None

    # Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for name, passed in results.items():
        if passed is None:
            status = "⏭️  SKIPPED"
        elif passed:
            status = "✅ PASS"
        else:
            status = "❌ FAIL"
        print(f"  {name:20s} {status}")

    total = sum(1 for v in results.values() if v is not None)
    passed = sum(1 for v in results.values() if v is True)
    print(f"\n  {passed}/{total} tests passed")

    return 0 if all(v is not False for v in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
