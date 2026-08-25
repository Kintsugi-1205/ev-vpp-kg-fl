from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _fmt(value: Any, digits: int = 2) -> str:
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _bar(value: float, maximum: float, series: str = "one") -> str:
    width = 0.0 if maximum <= 0 else max(0.0, min(100.0, value / maximum * 100.0))
    return (
        f'<div class="bar-track" aria-label="{value}">'
        f'<span class="bar-fill {series}" style="width:{width:.2f}%"></span></div>'
    )


class FusionReportBuilder:
    """Build a self-contained presentation page without touching source systems."""

    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root

    def build(self, fusion: dict[str, Any], output_dir: Path) -> dict[str, str]:
        source = self._source_results()
        csv_path = output_dir / "comparison.csv"
        html_path = output_dir / "fusion_dashboard.html"
        self._write_comparison_csv(fusion, csv_path)
        html_path.write_text(self._render(fusion, source), encoding="utf-8")
        return {"dashboard": str(html_path.resolve()), "comparison_csv": str(csv_path.resolve())}

    def _source_results(self) -> dict[str, Any]:
        ai_root = self.project_root / "AI4S-main" / "AI4S-main" / "out" / "real_pipeline"
        return {
            "kg": _read_json(
                self.project_root / "artifacts" / "kgv4" / "assets" / "benchmarks"
                / "v31_model_comparison.json"
            ),
            "ai_summary": _read_json(ai_root / "full_verification_summary.json"),
            "co2": _read_json(ai_root / "co2_reduction" / "co2_reduction_result.json"),
            "lca": _read_json(ai_root / "lca_accuracy" / "lca_accuracy_result.json"),
            "rl": _read_json(ai_root / "rl_training" / "rl_training_result.json"),
        }

    @staticmethod
    def _write_comparison_csv(fusion: dict[str, Any], path: Path) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "方案", "候选ID", "站点", "开始小时", "费用_元", "碳排_kg",
                "请求功率_kW", "约束后功率_kW", "功率保留比例", "原始方案可行",
            ])
            writer.writeheader()
            labels = {"baseline": "基线", "ai4s_only": "仅AI4S", "vpp_kg_only": "仅vpp_kg", "fused": "协同优化"}
            for key in ("baseline", "ai4s_only", "vpp_kg_only", "fused"):
                row = fusion["comparison"][key]
                writer.writerow({
                    "方案": labels[key],
                    "候选ID": row["candidate_id"],
                    "站点": row["station_id"],
                    "开始小时": row["start_hour"],
                    "费用_元": row["cost_cny"],
                    "碳排_kg": row["carbon_kg_proxy"],
                    "请求功率_kW": row["requested_power_kw"],
                    "约束后功率_kW": row["projected_power_kw"],
                    "功率保留比例": row["power_ratio"],
                    "原始方案可行": row["original_feasible"],
                })

    def _render(self, fusion: dict[str, Any], source: dict[str, Any]) -> str:
        selected = fusion["selected_plan"]
        carbon = fusion["carbon_accounting"]
        comparison = fusion["comparison"]
        rankings = fusion["ai4s_rankings"]
        constraints = {item["candidate_id"]: item for item in fusion["vpp_kg_constraints"]}
        trust = fusion.get("trust", {})
        execution = fusion.get("execution", {})
        research = fusion.get("research_metrics", {})
        kg_tracks = source.get("kg", {}).get("tracks", {})
        co2 = source.get("co2", {})
        lca = source.get("lca", {})
        rl = source.get("rl", {})
        ai_summary = source.get("ai_summary", {})

        max_cost = max((row["cost_cny"] for row in comparison.values()), default=1.0)
        max_carbon = max((row["carbon_kg_proxy"] for row in comparison.values()), default=1.0)
        comparison_rows = []
        labels = {"baseline": "未经优化基线", "ai4s_only": "仅AI4S推荐", "vpp_kg_only": "仅vpp_kg约束", "fused": "车网协同融合"}
        for key in ("baseline", "ai4s_only", "vpp_kg_only", "fused"):
            row = comparison[key]
            status = "可执行" if row["executable"] else "不可直接执行"
            comparison_rows.append(f"""
              <tr>
                <th>{labels[key]}</th>
                <td>{html.escape(row['candidate_id'])}</td>
                <td>{_fmt(row['cost_cny'])}<div>{_bar(row['cost_cny'], max_cost, 'one')}</div></td>
                <td>{_fmt(row['carbon_kg_proxy'])}<div>{_bar(row['carbon_kg_proxy'], max_carbon, 'two')}</div></td>
                <td>{_fmt(row['requested_power_kw'])} → {_fmt(row['projected_power_kw'])}</td>
                <td><span class="status">{status}</span></td>
              </tr>""")

        candidate_rows = []
        for rank in rankings:
            limit = constraints[rank["candidate_id"]]
            accepted = rank["candidate_id"] == selected["candidate_id"]
            candidate_rows.append(f"""
              <tr class="{'selected-row' if accepted else ''}">
                <td>{rank['rank']}</td>
                <td>{html.escape(rank['station_name'])}</td>
                <td>{rank['start_hour']}:00</td>
                <td>{_fmt(rank['cost_cny'])}</td>
                <td>{_fmt(rank['carbon_kg_proxy'])}</td>
                <td>{_fmt(limit['available_grid_power_kw'])}</td>
                <td>{_fmt(limit['projected_power_kw'])}</td>
                <td>{_fmt(limit['power_ratio'] * 100, 1)}%</td>
                <td>{'最终采用' if accepted else '未采用'}</td>
              </tr>""")

        kg_rows = []
        for key in ("centralized", "strict_dp_fedavg", "strict_dp_proposed"):
            item = kg_tracks.get(key)
            if not item:
                continue
            kg_rows.append(f"""
              <tr><td>{html.escape(item['label'])}</td><td>{_fmt(item['mrr'], 4)}</td>
              <td>{_fmt(item['hits_at_1'], 4)}</td><td>{_fmt(item['hits_at_10'], 4)}</td></tr>""")

        passed = ai_summary.get("passed", 0)
        total = ai_summary.get("total", 0)
        ledger_valid = trust.get("verification", {}).get("valid") is True
        return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AI for Science 驱动的电动汽车—虚拟电厂协同调度与碳效优化研究平台</title>
  <style>
    :root {{ color-scheme: light dark; --bg:#f4f7fb; --surface:#fff; --text:#142033; --muted:#617086; --line:#d9e1ec; --blue:#2563eb; --green:#0f9f6e; --orange:#dd6b20; --purple:#7557c8; --soft:#eaf1ff; }}
    @media (prefers-color-scheme: dark) {{ :root {{ --bg:#0d1420; --surface:#151f2e; --text:#edf3fc; --muted:#aab8cb; --line:#304057; --blue:#73a6ff; --green:#52d6a3; --orange:#ffad66; --purple:#b7a1ff; --soft:#1d2c43; }} }}
    * {{ box-sizing:border-box; }} body {{ margin:0; background:var(--bg); color:var(--text); font-family:"Microsoft YaHei","PingFang SC",system-ui,sans-serif; }}
    main {{ max-width:1180px; margin:auto; padding:28px 20px 48px; }}
    header {{ padding:24px 0 18px; }} h1 {{ margin:0 0 8px; font-size:clamp(24px,4vw,38px); }} h2 {{ margin:0 0 16px; font-size:21px; }} h3 {{ margin:0 0 10px; font-size:16px; }}
    p {{ color:var(--muted); }} .meta {{ display:flex; flex-wrap:wrap; gap:16px; color:var(--muted); font-size:13px; }}
    .metrics {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; margin:18px 0 26px; }}
    .card {{ background:var(--surface); border:1px solid var(--line); border-radius:14px; padding:18px; box-shadow:0 7px 20px rgba(20,32,51,.06); }}
    .metric-label {{ color:var(--muted); font-size:13px; }} .metric-value {{ font-size:27px; font-weight:700; margin-top:7px; }} .metric-note {{ color:var(--muted); font-size:12px; margin-top:5px; }}
    section {{ margin-top:24px; }} .flow {{ display:grid; grid-template-columns:repeat(5,1fr); gap:9px; align-items:stretch; }}
    .step {{ background:var(--surface); border-top:4px solid var(--blue); border-radius:10px; padding:14px; min-height:96px; }} .step:nth-child(2){{border-color:var(--purple)}} .step:nth-child(3){{border-color:var(--orange)}} .step:nth-child(4),.step:nth-child(5){{border-color:var(--green)}}
    .step b {{ display:block; margin-bottom:7px; }} .step span {{ color:var(--muted); font-size:13px; }}
    .grid-2 {{ display:grid; grid-template-columns:1.35fr 1fr; gap:16px; }}
    .table-wrap {{ overflow-x:auto; }} table {{ width:100%; border-collapse:collapse; font-size:14px; }} th,td {{ padding:11px 9px; text-align:left; border-bottom:1px solid var(--line); vertical-align:middle; }} thead th {{ color:var(--muted); font-weight:600; white-space:nowrap; }} tbody th {{ white-space:nowrap; }}
    .selected-row {{ background:var(--soft); }} .status {{ white-space:nowrap; }}
    .bar-track {{ height:6px; margin-top:5px; border-radius:5px; background:var(--line); min-width:90px; overflow:hidden; }} .bar-fill {{ display:block; height:100%; background:var(--blue); }} .bar-fill.two {{ background:var(--green); }}
    .audit {{ display:grid; grid-template-columns:repeat(3,1fr); gap:12px; }} .audit div {{ border-left:3px solid var(--green); padding-left:12px; }} .audit b {{ display:block; margin-bottom:4px; }} .audit span {{ color:var(--muted); font-size:13px; word-break:break-all; }}
    .source-note {{ font-size:12px; color:var(--muted); margin-top:10px; }} .notice {{ border-left:4px solid var(--orange); }}
    @media (max-width:850px) {{ .metrics{{grid-template-columns:repeat(2,1fr)}} .flow{{grid-template-columns:1fr}} .grid-2{{grid-template-columns:1fr}} .audit{{grid-template-columns:1fr}} }}
    @media (max-width:480px) {{ main{{padding:16px 12px 36px}} .metrics{{grid-template-columns:1fr 1fr}} .card{{padding:14px}} .metric-value{{font-size:21px}} }}
    @media print {{ body{{background:#fff;color:#111}} main{{max-width:none}} .card,.step{{box-shadow:none;break-inside:avoid}} }}
  </style>
</head>
<body>
<main>
  <header>
    <h1>AI for Science 驱动的电动汽车—虚拟电厂协同调度与碳效优化研究平台</h1>
    <p>车—网—碳知识图谱 · 多目标协同决策 · 碳效可信计算</p>
    <div class="meta"><span>验证场景：{html.escape(fusion['scenario']['scenario_id'])}</span><span>阶段成果：离线协同验证</span><span>核算时间：{html.escape(fusion['scenario']['run_timestamp'])}</span></div>
  </header>

  <div class="metrics">
    <div class="card"><div class="metric-label">最终站点与时段</div><div class="metric-value">{html.escape(selected['station_id'])} · {selected['start_hour']}:00</div><div class="metric-note">AI4S 排名 {selected['rank']}，通过电网约束后采用</div></div>
    <div class="card"><div class="metric-label">安全充电功率</div><div class="metric-value">{_fmt(selected['projected_power_kw'])} kW</div><div class="metric-note">原请求 {_fmt(selected['requested_power_kw'])} kW，保留 {_fmt(selected['power_ratio']*100,1)}%</div></div>
    <div class="card"><div class="metric-label">费用与碳排</div><div class="metric-value">¥{_fmt(selected['cost_cny'])}</div><div class="metric-note">{_fmt(carbon['carbon_emissions_kg'])} kgCO₂，CI {_fmt(carbon['ci_mean'],1)} g/kWh</div></div>
    <div class="card"><div class="metric-label">核证减排与积分</div><div class="metric-value">{_fmt(carbon['credited_kg'],3)} kg</div><div class="metric-note">{carbon['credit_grade']}级 × {_fmt(carbon['credit_factor'],1)}，核发 {carbon['points']} 分</div></div>
  </div>

  <section class="card {'notice' if execution.get('status') == 'degraded' else ''}">
    <h2>本次实验状态</h2>
    <div class="audit">
      <div><b>执行状态</b><span>{'完整调用原系统' if execution.get('status') == 'complete' else '降级完成（详见JSON）'}</span></div>
      <div><b>相对基线费用变化</b><span>{_fmt(research.get('cost_reduction_vs_baseline_pct', 0),1)}%</span></div>
      <div><b>相对基线碳排变化</b><span>{_fmt(research.get('carbon_reduction_vs_baseline_pct', 0),1)}%</span></div>
    </div>
  </section>

  <section>
    <h2>车—网—碳协同优化流程</h2>
    <div class="flow">
      <div class="step"><b>1. 离线预测输入</b><span>站点负荷、节点容量、碳强度和绿电占比</span></div>
      <div class="step"><b>2. AI4S 推荐</b><span>费用、碳效和偏好时间多目标排序</span></div>
      <div class="step"><b>3. vpp_kg 约束</b><span>310 条规则校验并投影到安全功率</span></div>
      <div class="step"><b>4. AI4S 碳核算</b><span>会话碳排、减排、信用等级和积分</span></div>
      <div class="step"><b>5. 可信存证</b><span>关键业务结果哈希写入 Merkle 块账本</span></div>
    </div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h2>基线、单系统与融合方案对比</h2>
      <div class="table-wrap"><table><thead><tr><th>方案</th><th>候选</th><th>费用（元）</th><th>碳排（kg）</th><th>功率（kW）</th><th>状态</th></tr></thead><tbody>{''.join(comparison_rows)}</tbody></table></div>
    </div>
    <div class="card">
      <h2>最终碳效结果</h2>
      <table><tbody>
        <tr><th>充电电量</th><td>{_fmt(carbon['energy_kwh'])} kWh</td></tr><tr><th>充电时长</th><td>{_fmt(carbon['duration_hours'])} h</td></tr>
        <tr><th>碳强度区间</th><td>{_fmt(carbon['ci_low'],1)}–{_fmt(carbon['ci_high'],1)} g/kWh</td></tr><tr><th>场景基线减排</th><td>{_fmt(carbon['saved_kg'])} kgCO₂</td></tr>
        <tr><th>信用折减</th><td>{carbon['credit_grade']}级 × {_fmt(carbon['credit_factor'],1)}</td></tr><tr><th>核证减排</th><td>{_fmt(carbon['credited_kg'],3)} kgCO₂</td></tr>
      </tbody></table>
    </div>
  </section>

  <section class="card">
    <h2>候选站点：推荐排序与电网约束</h2>
    <div class="table-wrap"><table><thead><tr><th>推荐排名</th><th>站点</th><th>时段</th><th>费用</th><th>碳排</th><th>可用功率</th><th>约束后功率</th><th>保留比例</th><th>协同决策</th></tr></thead><tbody>{''.join(candidate_rows)}</tbody></table></div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h2>知识图谱与联邦学习能力基准</h2>
      <table><thead><tr><th>训练轨道</th><th>MRR</th><th>Hits@1</th><th>Hits@10</th></tr></thead><tbody>{''.join(kg_rows) or '<tr><td colspan="4">未找到历史基准</td></tr>'}</tbody></table>
      <div class="source-note">数据来源：KGv4 冻结历史基准。该结果用于说明知识图谱关系建模与隐私协同能力，不作为本场景的联合评价指标。</div>
    </div>
    <div class="card">
      <h2>碳效优化与可信计算能力验证</h2>
      <table><tbody>
        <tr><th>验证项通过</th><td>{passed}/{total}</td></tr><tr><th>LCA 准确率</th><td>{_fmt(lca.get('accuracy_pct','—'))}%</td></tr>
        <tr><th>CO₂ 总量减排</th><td>{_fmt(co2.get('aggregate_reduction_pct','—'))}%</td></tr><tr><th>RL 最佳改善</th><td>{_fmt(rl.get('improvement_pct','—'))}%</td></tr>
      </tbody></table>
      <div class="source-note">数据来源：碳效可信计算与个性化充电策略真实数据验证结果。</div>
    </div>
  </section>

  <section class="card">
    <h2>全过程可信追溯</h2>
    <div class="audit">
      <div><b>规则版本</b><span>{html.escape(str(selected['rule_version']))} · {selected['rule_card_count']} 条规则</span></div>
      <div><b>账本校验</b><span>{'通过' if ledger_valid else '未启用或失败'}</span></div>
      <div><b>存证区块</b><span>{trust.get('block',{}).get('block_hash','—')}</span></div>
    </div>
    <div class="source-note">当前阶段采用离线场景负荷输入；推荐决策、电网规则投影、碳效核算、信用积分与 Merkle 账本均由项目既有研究模块完成。</div>
  </section>
</main>
</body>
</html>"""
