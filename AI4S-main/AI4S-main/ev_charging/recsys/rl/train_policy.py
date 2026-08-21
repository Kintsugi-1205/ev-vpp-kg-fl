"""离线策略训练 — CEM 训练线性 / 轻量 SAC 兼容策略（Phase 23D, T4-2 / T4-4）。

零外部 RL 库依赖：用交叉熵方法（CEM）在合成/历史充电会话上训练策略，
最大化平均回报（-碳-费-距-可用-满意）。产物保存为 JSON（不用 pickle，避免反序列化风险）。

运行：
    PYTHONPATH=/workspace/AI4S python -m ev_charging.recsys.rl.train_policy
    PYTHONPATH=/workspace/AI4S python -m ev_charging.recsys.rl.train_policy --policy-type linear_softmax --out recsys/rl/policy.json
    PYTHONPATH=/workspace/AI4S python -m ev_charging.recsys.rl.train_policy --policy-type sac_compat --out recsys/rl/policy.json
"""
from __future__ import annotations

import argparse
import json
from typing import Protocol

import numpy as np

from ev_charging.recsys.rl.charging_env import ChargingEnv
from ev_charging.recsys.rl.sac_compat import SoftActorCriticCompatPolicy

_DIMS = ("carbon", "cost", "distance", "availability", "time", "satisfaction")
_STATE_DIM = 6
_ACTION_DIM = 6


class PolicyLike(Protocol):
    def predict(self, state) -> dict:
        ...

    def to_json(self) -> dict:
        ...


class LinearPolicy:
    """weights = softmax(W · state)；W: (6, 6)。"""

    def __init__(self, W):
        self.W = np.asarray(W, dtype=np.float64).reshape(_ACTION_DIM, _STATE_DIM)

    def weight_vector(self, state) -> np.ndarray:
        logits = self.W @ np.asarray(state, dtype=np.float64)
        logits -= logits.max()
        e = np.exp(logits)
        return e / e.sum()

    def predict(self, state) -> dict:
        w = self.weight_vector(state)
        return {
            "weights": {d: float(w[i]) for i, d in enumerate(_DIMS)},
            "confidence": float(w.max()),
        }

    def to_json(self) -> dict:
        return {"type": "linear_softmax", "W": self.W.tolist(), "dims": list(_DIMS)}


def _predict_weight_vector(policy: PolicyLike, state) -> np.ndarray:
    out = policy.predict(state)
    weights = out.get("weights", {}) if out else {}
    vec = np.array([max(0.0, float(weights.get(d, 0.0))) for d in _DIMS], dtype=np.float64)
    total = vec.sum()
    if total <= 0:
        return np.full(_ACTION_DIM, 1.0 / _ACTION_DIM, dtype=np.float64)
    return vec / total


def _greedy_charge_return(env: ChargingEnv, weights: np.ndarray) -> float:
    """用 6-dim 权重把会话跑完。返回累计 reward。"""
    obs, _ = env.reset()
    total = 0.0
    for _ in range(48):
        _, ci_norm, tariff_norm, _, dist_norm, avail_norm = obs
        score = (
            weights[0] * (1 - ci_norm)
            + weights[1] * (1 - tariff_norm)
            + weights[2] * (1 - dist_norm)
            + weights[3] * (1 - avail_norm)
            + weights[4] * 0.5
            + weights[5] * 0.5
        )
        action = 2 if score > 0.5 else 0
        obs, reward, terminated, truncated, _ = env.step(action)
        total += reward
        if terminated or truncated:
            break
    return total


def _sample_sessions(n: int, rng) -> list:
    """合成多样化充电会话（CI/tariff 曲线 + 目标 + 6-dim 特征）。"""
    sessions = []
    for _ in range(n):
        hours = 6
        ci = (rng.uniform(150, 850, hours)).tolist()
        tariff = (rng.uniform(0.3, 1.3, hours)).tolist()
        sessions.append({
            "ci_curve": ci,
            "tariff_curve": tariff,
            "target_kwh": float(rng.uniform(10, 40)),
            "max_kwh_per_hour": 15.0,
            "start_hour": 0,
            "deadline_hour": hours,
            "station_distance_km": float(rng.uniform(0.5, 15.0)),
            "station_availability": float(rng.uniform(0.1, 0.9)),
            "satisfaction_rating": float(rng.uniform(2.0, 5.0)),
        })
    return sessions


def evaluate_policy(policy: PolicyLike, sessions: list) -> float:
    """跨会话平均回报。"""
    returns = []
    for s in sessions:
        env = ChargingEnv(seed=0, **s)
        obs, _ = env.reset()
        w = _predict_weight_vector(policy, obs)
        returns.append(_greedy_charge_return(ChargingEnv(seed=0, **s), w))
    return float(np.mean(returns))


def train(iterations: int = 30, pop: int = 40, elite_frac: float = 0.25, seed: int = 0) -> LinearPolicy:
    """CEM 训练线性策略。"""
    rng = np.random.default_rng(seed)
    sessions = _sample_sessions(24, rng)
    dim = _ACTION_DIM * _STATE_DIM
    mean = np.zeros(dim)
    std = np.ones(dim)
    n_elite = max(2, int(pop * elite_frac))

    for _ in range(iterations):
        samples = rng.normal(mean, std, size=(pop, dim))
        scores = []
        for s in samples:
            pol = LinearPolicy(s)
            scores.append(evaluate_policy(pol, sessions))
        scores = np.array(scores)
        elite_idx = scores.argsort()[-n_elite:]
        elite = samples[elite_idx]
        mean = elite.mean(axis=0)
        std = elite.std(axis=0) + 1e-3
    return LinearPolicy(mean)


def train_sac_compat(
    iterations: int = 30,
    pop: int = 40,
    elite_frac: float = 0.25,
    seed: int = 0,
    alpha: float = 0.2,
) -> SoftActorCriticCompatPolicy:
    """CEM 训练轻量 SAC 兼容 actor。"""
    rng = np.random.default_rng(seed)
    sessions = _sample_sessions(24, rng)
    matrix_dim = _ACTION_DIM * _STATE_DIM
    bias_dim = _ACTION_DIM
    dim = matrix_dim + bias_dim
    mean = np.zeros(dim)
    std = np.ones(dim)
    n_elite = max(2, int(pop * elite_frac))

    def build_policy(sample: np.ndarray) -> SoftActorCriticCompatPolicy:
        actor_W = sample[:matrix_dim].reshape(_ACTION_DIM, _STATE_DIM)
        actor_b = sample[matrix_dim:]
        return SoftActorCriticCompatPolicy(actor_W=actor_W, actor_b=actor_b, alpha=alpha)

    for _ in range(iterations):
        samples = rng.normal(mean, std, size=(pop, dim))
        scores = []
        for s in samples:
            pol = build_policy(s)
            scores.append(evaluate_policy(pol, sessions))
        scores = np.array(scores)
        elite_idx = scores.argsort()[-n_elite:]
        elite = samples[elite_idx]
        mean = elite.mean(axis=0)
        std = elite.std(axis=0) + 1e-3
    return build_policy(mean)


def save_policy(policy: PolicyLike, path: str) -> None:
    with open(path, "w") as f:
        json.dump(policy.to_json(), f, ensure_ascii=False, indent=2)


def load_policy(path: str) -> PolicyLike:
    with open(path) as f:
        data = json.load(f)
    policy_type = data.get("type", "linear_softmax")
    if policy_type == "linear_softmax":
        return LinearPolicy(data["W"])
    if policy_type == "sac_compat":
        return SoftActorCriticCompatPolicy(
            actor_W=data["actor_W"],
            actor_b=data.get("actor_b", [0.0] * _ACTION_DIM),
            alpha=data.get("alpha", 0.2),
        )
    raise ValueError(f"Unsupported policy type: {policy_type}")


def main():
    parser = argparse.ArgumentParser(description="离线训练充电调度策略 (CEM, 6-dim)")
    parser.add_argument("--out", default="recsys/rl/policy.json")
    parser.add_argument("--iters", type=int, default=30)
    parser.add_argument("--policy-type", choices=["linear_softmax", "sac_compat"], default="linear_softmax")
    parser.add_argument("--alpha", type=float, default=0.2)
    args = parser.parse_args()

    rng = np.random.default_rng(123)
    eval_sessions = _sample_sessions(16, rng)

    uniform = LinearPolicy(np.zeros(_ACTION_DIM * _STATE_DIM))
    base_return = evaluate_policy(uniform, eval_sessions)

    if args.policy_type == "sac_compat":
        policy = train_sac_compat(iterations=args.iters, alpha=args.alpha)
    else:
        policy = train(iterations=args.iters)
    rl_return = evaluate_policy(policy, eval_sessions)

    save_policy(policy, args.out)
    print(f"[train_policy] policy_type = {args.policy_type}")
    print(f"[train_policy] 均匀基线平均回报 = {base_return:.3f}")
    print(f"[train_policy] RL 策略平均回报   = {rl_return:.3f}")
    print(f"[train_policy] 提升 = {rl_return - base_return:+.3f}（reward 越高越好）")
    print(f"[train_policy] 已保存策略 → {args.out}")


if __name__ == "__main__":
    main()
