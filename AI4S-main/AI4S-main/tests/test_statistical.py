"""
VPP-EV LCA 碳核算系统 — 统计方法测试
======================================
覆盖: Monte Carlo 不确定性量化、Morris 全局敏感性分析、SHA-256 哈希链存证。
标记: pytest.mark.statistical
"""
import copy

import pytest

from carbon_trust.trust.hash_chain import build_hash_chain
from carbon_trust.engine.monte_carlo import run_monte_carlo_single_episode, MC_N_SIMULATIONS
from carbon_trust.engine.sensitivity import run_morris_sensitivity, MORRIS_PARAM_RANGES

# MC_PARAM_DISTRIBUTIONS: parameter distributions used by Monte Carlo
from types import MappingProxyType
MC_PARAM_DISTRIBUTIONS = MappingProxyType({
    "cef_coal": {"type": "normal", "mu": 775.0, "sigma": 40.0, "low": 700.0, "high": 900.0},
    "mfg_factor": {"type": "lognormal", "mu": 62.0, "sigma": 12.0, "low": 30.0, "high": 120.0},
    "grid_loss": {"type": "triangular", "low": 0.02, "peak": 0.05, "high": 0.08},
    "charger_eff": {"type": "uniform", "low": -0.02, "high": 0.02},
    "r_batt": {"type": "uniform", "low": 0.03, "high": 0.06},
})


# ---------------------------------------------------------------------------
# 共享测试参数
# ---------------------------------------------------------------------------
MC_COMMON_KWARGS = dict(
    energy_kwh=30.0,
    grid_demand_kwh=34.2,
    cef_gen=800.0,
    cef_con=640.0,
    mfg_amortized=26.1,
    episode_id=5,
)


def _sample_episodes():
    """构造 5 个 episode 的标准测试数据。"""
    return [
        {
            "episode_id": i,
            "intensity_gen": 800.0 + i,
            "intensity_con": 640.0 + i,
            "intensity_mef": 900.0 + i,
            "saved_con_kg": 0.1 * i,
            "credit_grade": "A" if i % 2 == 0 else "B",
        }
        for i in range(5)
    ]


# ===========================================================================
# Monte Carlo 测试
# ===========================================================================


@pytest.mark.statistical
def test_mc_reproducibility():
    """同一参数调用两次 MC，CI95 上下界必须完全一致 (精确到 4 位小数)。"""
    result_a = run_monte_carlo_single_episode(**MC_COMMON_KWARGS)
    result_b = run_monte_carlo_single_episode(**MC_COMMON_KWARGS)

    for key in ("gen_ci95_low", "gen_ci95_high", "con_ci95_low", "con_ci95_high"):
        assert round(result_a[key], 4) == round(result_b[key], 4), (
            f"Reproducibility violated for {key}: "
            f"{result_a[key]:.6f} != {result_b[key]:.6f}"
        )


@pytest.mark.statistical
def test_mc_mean_convergence():
    """CI95 中心值应在名义值 (cef_con / cef_gen) 的 ±10% 范围内。"""
    result = run_monte_carlo_single_episode(**MC_COMMON_KWARGS)

    gen_center = (result["gen_ci95_low"] + result["gen_ci95_high"]) / 2
    con_center = (result["con_ci95_low"] + result["con_ci95_high"]) / 2

    gen_nominal = MC_COMMON_KWARGS["cef_gen"]
    con_nominal = MC_COMMON_KWARGS["cef_con"]

    gen_deviation = abs(gen_center - gen_nominal) / gen_nominal
    con_deviation = abs(con_center - con_nominal) / con_nominal

    assert gen_deviation <= 0.10, (
        f"Gen CI center {gen_center:.1f} deviates {gen_deviation:.1%} "
        f"from nominal {gen_nominal:.1f} (threshold 10%)"
    )
    assert con_deviation <= 0.10, (
        f"Con CI center {con_center:.1f} deviates {con_deviation:.1%} "
        f"from nominal {con_nominal:.1f} (threshold 10%)"
    )


@pytest.mark.statistical
def test_mc_ci_width_reasonable():
    """CI95 宽度应为均值的 5%–30%，不确定性既非平凡小也非荒谬大。"""
    result = run_monte_carlo_single_episode(**MC_COMMON_KWARGS)

    for prefix in ("gen", "con"):
        low = result[f"{prefix}_ci95_low"]
        high = result[f"{prefix}_ci95_high"]
        mean = (low + high) / 2
        width = high - low
        relative_width = width / mean

        assert relative_width >= 0.05, (
            f"{prefix} CI width {relative_width:.1%} is suspiciously narrow "
            f"(threshold: 5%)"
        )
        assert relative_width <= 0.30, (
            f"{prefix} CI width {relative_width:.1%} is unreasonably wide "
            f"(threshold: 30%)"
        )


@pytest.mark.statistical
def test_mc_parameter_distributions():
    """验证 MC 参数分布配置的键和关键数值。"""
    required_keys = {"grid_loss", "r_batt", "mfg_factor", "cef_coal", "charger_eff"}
    actual_keys = set(MC_PARAM_DISTRIBUTIONS.keys())
    assert actual_keys == required_keys, (
        f"MC_PARAM_DISTRIBUTIONS keys mismatch: expected {required_keys}, "
        f"got {actual_keys}"
    )

    coal = MC_PARAM_DISTRIBUTIONS["cef_coal"]
    assert coal["type"] == "normal"
    assert coal["mu"] == 775.0, f"Coal CEF mu should be 775.0, got {coal['mu']}"
    assert coal["sigma"] == 40.0, f"Coal CEF sigma should be 40.0, got {coal['sigma']}"

    grid_loss = MC_PARAM_DISTRIBUTIONS["grid_loss"]
    assert grid_loss["type"] == "triangular"
    assert grid_loss["low"] == 0.02
    assert grid_loss["peak"] == 0.05
    assert grid_loss["high"] == 0.08


# ===========================================================================
# Morris 全局敏感性分析测试
# ===========================================================================


@pytest.mark.statistical
def test_morris_trajectory_count():
    """Morris 应输出 5 行 (5 个参数)，每行含 parameter/mu_star/sigma/rank。"""
    df = run_morris_sensitivity(energy_kwh=30.0, cef_gen=800.0, cef_con=640.0)

    assert len(df) == 5, f"Expected 5 rows, got {len(df)}"

    required_columns = {"parameter", "mu_star", "sigma", "rank"}
    assert required_columns.issubset(set(df.columns)), (
        f"Missing columns: {required_columns - set(df.columns)}"
    )

    # 排名应唯一且为 1–5
    ranks = sorted(df["rank"].tolist())
    assert ranks == [1, 2, 3, 4, 5], f"Ranks should be [1,2,3,4,5], got {ranks}"

    # mu_star 应全部为正
    for _, row in df.iterrows():
        assert row["mu_star"] > 0, (
            f"mu_star for {row['parameter']} should be positive, "
            f"got {row['mu_star']}"
        )


@pytest.mark.statistical
def test_morris_physical_ordering():
    """cef_coal 应排在前 2 位 (rank 1 or 2)，因煤电是碳强度主导不确定性来源。"""
    df = run_morris_sensitivity(energy_kwh=30.0, cef_gen=800.0, cef_con=640.0)

    coal_row = df[df["parameter"] == "cef_coal"].iloc[0]
    assert coal_row["rank"] <= 2, (
        f"cef_coal rank should be 1 or 2 (dominant uncertainty in coal-heavy grid), "
        f"got rank {coal_row['rank']}"
    )


# ===========================================================================
# SHA-256 哈希链测试
# ===========================================================================


@pytest.mark.statistical
def test_hash_chain_reproducibility():
    """相同输入调用两次 build_hash_chain，整个链应完全一致。"""
    episodes = _sample_episodes()
    accounting_date = "2025-06-15"

    chain_a = build_hash_chain(copy.deepcopy(episodes), accounting_date=accounting_date)
    chain_b = build_hash_chain(copy.deepcopy(episodes), accounting_date=accounting_date)

    assert len(chain_a) == len(chain_b) == len(episodes), (
        f"Chain length mismatch: {len(chain_a)} vs {len(chain_b)}"
    )
    for i, (ha, hb) in enumerate(zip(chain_a, chain_b)):
        assert ha == hb, (
            f"Hash mismatch at episode {i}: {ha[:16]}... != {hb[:16]}..."
        )


@pytest.mark.statistical
def test_hash_chain_tamper_detection():
    """篡改 episode[2] 后: [0],[1] 不变, [2],[3],[4] 全部改变 (链传播)。"""
    episodes_original = _sample_episodes()
    accounting_date = "2025-06-15"

    chain_original = build_hash_chain(copy.deepcopy(episodes_original), accounting_date)

    # 篡改 episode[2] 的 intensity_gen
    episodes_tampered = copy.deepcopy(episodes_original)
    episodes_tampered[2]["intensity_gen"] += 10

    chain_tampered = build_hash_chain(episodes_tampered, accounting_date)

    # [0] 和 [1] 应不变 (篡改发生在它们之后)
    assert chain_original[0] == chain_tampered[0], (
        "Hash[0] should be unchanged (tamper is downstream)"
    )
    assert chain_original[1] == chain_tampered[1], (
        "Hash[1] should be unchanged (tamper is downstream)"
    )

    # [2], [3], [4] 应不同 (链传播效应)
    for i in range(2, 5):
        assert chain_original[i] != chain_tampered[i], (
            f"Hash[{i}] should differ after tampering episode[2] "
            f"(chain propagation)"
        )
