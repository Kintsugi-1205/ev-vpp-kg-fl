"""ProfileBasedStrategyAdjuster —— 把画像映射为 optimizer 参数（P3-1，里程碑 D2）。

这是"个性化名实相符"的桥梁：把学到的 BaseProfile 敏感度派生为 optimizer 的
carbon/cost/time 权重 + preferred_hours，使确定性优化器**真正消费画像**，
而非沿用请求/默认权重。

层次约定：optimizer 是产品层基元（不依赖画像）；本 adjuster 做画像→参数的桥接，
依赖 recsys.profile，输出可直接喂给 ChargingOptimizer。
单轮显式偏好与画像默认的融合规则见 P3-3（recsys 中后续接入）。
"""

from __future__ import annotations

from typing import Optional

from ev_charging.recsys.profile import BaseProfile


class ProfileBasedStrategyAdjuster:
    """据用户画像生成 optimizer 构造参数。"""

    def adjust_optimizer_params(
        self,
        profile: BaseProfile,
        base_params: Optional[dict] = None,
    ) -> dict:
        """由画像派生 optimizer 参数。

        Args:
            profile: 权威用户画像。
            base_params: 可选基础参数（如 pareto_top_k/min_green_ratio），将被复制并叠加权重。

        Returns:
            含 cost_weight/carbon_weight/time_weight（三者归一）+ preferred_hours 的 dict，
            可直接展开传给 ChargingOptimizer。
        """
        params = dict(base_params or {})

        weights = profile.derive_weights_from_sensitivities()  # {carbon, cost, time}，已归一
        params["cost_weight"] = weights["cost"]
        params["carbon_weight"] = weights["carbon"]
        params["time_weight"] = weights["time"]

        preferred = profile.behavioral_patterns.get("typical_charge_hours") or []
        params["preferred_hours"] = list(preferred)

        return params
