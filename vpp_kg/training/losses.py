from __future__ import annotations

import torch


def multitask_loss(outputs: dict[str, torch.Tensor], target_load: torch.Tensor, *, target_flex: torch.Tensor | None = None, relation_loss: torch.Tensor | None = None, rule_penalty: torch.Tensor | None = None, temporal_weight: float = 0.05) -> dict[str, torch.Tensor]:
    load_target = target_load.to(outputs["load"].device, outputs["load"].dtype)
    load = torch.nn.functional.smooth_l1_loss(outputs["load"], load_target)
    flex = torch.zeros((), device=load.device)
    if target_flex is not None:
        flex_target = target_flex.to(load.device, load.dtype)
        flex = torch.nn.functional.smooth_l1_loss(outputs["flexibility"], flex_target)
    kg = relation_loss if relation_loss is not None else torch.zeros((), device=load.device)
    rule = rule_penalty if rule_penalty is not None else torch.zeros((), device=load.device)
    temporal = (outputs["load"][:, 1:] - outputs["load"][:, :-1]).square().mean() if outputs["load"].shape[1] > 1 else torch.zeros((), device=load.device)
    total = load + 0.25 * flex + 0.25 * kg + 0.10 * rule + temporal_weight * temporal
    return {"total": total, "load": load, "flexibility": flex, "kg": kg, "rule": rule, "temporal": temporal}
