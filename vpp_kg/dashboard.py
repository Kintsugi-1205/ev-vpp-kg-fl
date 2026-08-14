"""Build an offline, single-file KGv4 dashboard.

The renderer deliberately has no web server integration and no external asset
dependency.  All runtime data and the frozen V3.1 comparison benchmark are
embedded in the generated HTML.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .config import ARTIFACT_ROOT, RuntimeConfig


_BENCHMARK_PATH = ARTIFACT_ROOT / "assets" / "benchmarks" / "v31_model_comparison.json"
_DASHBOARD_FILES = (
    "prepare.json",
    "training_metrics.json",
    "evaluation.json",
    "external_generalization.json",
    "tuning_summary.json",
    "seed_retrain_summary.json",
    "best_config.json",
    "active.json",
    "centralized_vs_vfl.json",
    "dispatch.json",
    "business_report.json",
    "audit.json",
    "release_gate.json",
)


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_v31_benchmark() -> dict[str, Any]:
    """Return the KGv4-local frozen V3.1 comparison benchmark."""

    return _read_json(_BENCHMARK_PATH)


def _current_run_id(payload: dict[str, Any]) -> str | None:
    active = payload.get("active") or {}
    training = payload.get("training_metrics") or {}
    return active.get("run_id") or training.get("run_id")


def build_dashboard_payload(config: RuntimeConfig | None = None) -> dict[str, Any]:
    """Collect available KGv4 JSON artifacts and add static-dashboard metadata."""

    runtime = config or RuntimeConfig.default()
    payload: dict[str, Any] = {}
    for filename in _DASHBOARD_FILES:
        path = runtime.output_root / filename
        if path.exists():
            payload[filename[:-5]] = _read_json(path)

    payload["schema_version"] = "kgv4-dashboard-3.0"
    payload["dashboard_metadata"] = {
        "mode": "static",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "current_run_id": _current_run_id(payload),
        "benchmark_id": "v31-kg-relation-completion",
        "benchmark_schema_version": "kgv4-v31-benchmark-1.0",
        "output_policy": "artifacts/kgv4/runs-only",
    }
    payload["v31_model_comparison"] = load_v31_benchmark()
    return payload


def _embedded_json(payload: dict[str, Any]) -> str:
    # Prevent a payload string from closing the JSON script element in HTML.
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def render_static_dashboard(payload: dict[str, Any]) -> str:
    """Render a file://-compatible dashboard with all data embedded."""

    return _PAGE_TEMPLATE.replace("__DASHBOARD_JSON__", _embedded_json(payload))


_PAGE_TEMPLATE = r'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>KGv4 静态模型看板</title>
  <style>
    :root{--ink:#172b3a;--muted:#647787;--line:#d8e3e9;--paper:#f4f8fa;--card:#fff;--blue:#2463a6;--teal:#087f70;--orange:#bd721c;--purple:#6a3d9a;--red:#b5473f;--green:#277a59;--shadow:0 10px 28px rgba(23,43,58,.07)}
    *{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:Segoe UI,Microsoft YaHei,Arial,sans-serif;line-height:1.5}main{max-width:1380px;margin:auto;padding:28px 22px 56px}.hero{display:flex;justify-content:space-between;gap:24px;align-items:flex-end;border-bottom:1px solid var(--line);padding-bottom:22px}.eyebrow{letter-spacing:.12em;color:var(--blue);font-size:12px;font-weight:700}.hero h1{font-size:clamp(28px,4vw,48px);line-height:1.08;margin:8px 0}.hero p{color:var(--muted);margin:0;max-width:780px}.stamp{text-align:right;color:var(--muted);font-size:12px}.badge{display:inline-block;padding:5px 10px;border-radius:999px;background:#e7f1ec;color:var(--green);font-weight:700}.badge.warn{background:#fff0df;color:#9b5715}.section{margin-top:26px}.section-head{display:flex;justify-content:space-between;align-items:flex-end;gap:18px;margin-bottom:12px}.section h2{font-size:22px;margin:0}.section-head p,.note{color:var(--muted);font-size:13px;margin:5px 0 0}.grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px}.span-3{grid-column:span 3}.span-4{grid-column:span 4}.span-6{grid-column:span 6}.span-8{grid-column:span 8}.span-12{grid-column:span 12}.card,.panel{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}.card{padding:16px}.panel{padding:20px}.kpi-label{color:var(--muted);font-size:12px}.kpi-value{font-size:25px;font-weight:750;margin:5px 0 2px;overflow-wrap:anywhere}.kpi-foot{color:var(--muted);font-size:12px}.ok{color:var(--green)}.bad{color:var(--red)}.warn-text{color:#9b5715}.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px}table{width:100%;border-collapse:collapse;font-size:13px;min-width:650px}th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);white-space:nowrap}th{background:#f0f5f7;color:var(--muted);font-weight:700}tr:last-child td{border-bottom:0}.model-table tr.highlight td{background:#eef8f4}.model-table td:nth-child(n+2){font-variant-numeric:tabular-nums}.chart{padding:4px 0 0}.chart-title{font-weight:700;margin-bottom:10px}.bars{display:grid;gap:12px}.bar-row{display:grid;grid-template-columns:180px 1fr 106px;gap:10px;align-items:center;font-size:13px}.bar-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bar-track{height:15px;background:#edf2f4;border-radius:99px;overflow:hidden}.bar-fill{height:100%;border-radius:99px;min-width:2px}.bar-value{text-align:right;font-variant-numeric:tabular-nums;color:var(--muted)}.blue{background:var(--blue)}.teal{background:var(--teal)}.orange{background:var(--orange)}.purple{background:var(--purple)}.red{background:var(--red)}.callout{border-left:4px solid var(--teal);background:#eef8f4;padding:13px 15px;border-radius:8px;color:#28594d;font-size:13px}.callout.caution{border-left-color:var(--orange);background:#fff7eb;color:#76501d}.mono{font-family:Consolas,Menlo,monospace;font-size:12px;overflow-wrap:anywhere}.dl{display:grid;grid-template-columns:150px 1fr;gap:7px 14px;font-size:13px}.dl dt{color:var(--muted)}.dl dd{margin:0;overflow-wrap:anywhere}.chips{display:flex;flex-wrap:wrap;gap:7px}.chip{padding:4px 9px;border:1px solid var(--line);border-radius:999px;font-size:12px;background:#f8fbfc}.chip.ok{border-color:#b8decf;background:#f0faf5}.chip.bad{border-color:#e7b8b4;background:#fff4f3}.progress{height:8px;border-radius:8px;background:#edf2f4;overflow:hidden;margin-top:9px}.progress i{display:block;height:100%;background:var(--teal)}details{border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:#fbfdfe}summary{cursor:pointer;font-weight:700}.json{white-space:pre-wrap;max-height:330px;overflow:auto;background:#162431;color:#dce9ef;padding:13px;border-radius:8px;font-size:11px;margin:10px 0 0}.footer{margin-top:28px;color:var(--muted);font-size:12px;text-align:center}@media(max-width:900px){.span-3,.span-4,.span-6,.span-8{grid-column:span 12}.hero{display:block}.stamp{text-align:left;margin-top:14px}.bar-row{grid-template-columns:130px 1fr 92px}}@media(max-width:560px){main{padding:18px 12px}.panel{padding:15px}.bar-row{grid-template-columns:105px 1fr 84px;font-size:12px}.dl{grid-template-columns:1fr}.dl dd{margin-bottom:6px}}
  </style>
</head>
<body>
<main>
  <header class="hero">
    <div><div class="eyebrow">KGv4 · OFFLINE SNAPSHOT</div><h1>知识图谱与联邦预测模型看板</h1><p>静态单文件展示：V3.1 KG 关系补全历史对比与 KGv4 当前 ST-GNN 运行摘要。</p></div>
    <div class="stamp"><span id="modeBadge" class="badge">STATIC</span><div id="generatedAt">—</div><div id="runId">run —</div></div>
  </header>

  <section class="section"><div class="section-head"><div><h2>运行状态与数据溯源</h2><p>页面数据全部内嵌，可直接以 file:// 方式打开。</p></div><span id="releaseBadge" class="badge warn">—</span></div><div id="overviewCards" class="grid"></div></section>

  <section class="section"><div class="section-head"><div><h2>KG 图结构完整性</h2><p>旧 KG 已在 KGv4 内部适配并修复关系索引，训练图不直接使用原始 JSON。</p></div></div><div id="graphCards" class="grid"></div></section>

  <section class="section panel"><div class="section-head"><div><h2>V3.1 模型对比：KG 关系补全</h2><p id="benchmarkLabel">—</p></div><span class="badge">历史基准 · 指标冻结</span></div><div id="benchmarkCards" class="grid"></div><div class="grid" style="margin-top:16px"><div class="span-6"><div class="chart-title">MRR 对比</div><div id="mrrBars" class="bars"></div></div><div class="span-6"><div class="chart-title">Hit@10 对比</div><div id="hit10Bars" class="bars"></div></div></div><div class="table-wrap" style="margin-top:18px"><table class="model-table"><thead><tr><th>模型</th><th>MRR</th><th>Hit@1</th><th>Hit@10</th><th>Queries</th></tr></thead><tbody id="benchmarkRows"></tbody></table></div><div class="callout" style="margin-top:16px" id="benchmarkNote"></div><div class="note" style="margin-top:10px">该区域只展示 V3.1 KG 关系补全指标，不包含 KGv4 当前 ST-GNN 预测 MAE；二者任务口径不同，不能直接横向比较。</div></section>

  <section class="section"><div class="section-head"><div><h2>本次 KGv4 运行摘要</h2><p>KGv4 当前指标属于 ST-GNN 的 ST-EVCDP 多站时序预测任务，独立于上方 V3.1 历史基准。</p></div></div><div id="currentCards" class="grid"></div></section>

  <section class="section"><div class="grid"><div class="span-6 panel"><div class="section-head"><div><h2>VFL-sim 当前状态</h2><p>端到端本地仿真结果，不冒充 V3.1 Proposed-FL 指标。</p></div></div><div id="vflCards" class="grid"></div><div id="vflNote" class="callout caution" style="margin-top:14px"></div></div><div class="span-6 panel"><div class="section-head"><div><h2>外部泛化</h2><p>UrbanEVST-EVCDP-v2 只用于无泄漏外部评估。</p></div></div><div id="externalCards" class="grid"></div><div id="externalNote" class="note" style="margin-top:14px"></div></div></div></section>

  <section class="section"><div class="grid"><div class="span-6 panel"><div class="section-head"><div><h2>调参与模型版本</h2><p>展示最佳配置和最终 checkpoint。</p></div></div><dl id="tuningDetails" class="dl"></dl></div><div class="span-6 panel"><div class="section-head"><div><h2>规则、调度与治理</h2><p>推理阶段硬约束投影与审计状态。</p></div></div><div id="operationsCards" class="grid"></div><div id="operationsNote" class="note" style="margin-top:14px"></div></div></div></section>

  <section class="section"><details><summary>机器可读快照摘要</summary><pre id="snapshotJson" class="json"></pre></details></section>
  <div class="footer">KGv4 static dashboard · no server · no network assets · generated from embedded snapshot</div>
</main>
<script id="dashboard-data" type="application/json">__DASHBOARD_JSON__</script>
<script>
(function(){
  "use strict";
  const data=JSON.parse(document.getElementById("dashboard-data").textContent||"{}");
  const meta=data.dashboard_metadata||{};
  const benchmark=data.v31_model_comparison||{};
  const tracks=benchmark.tracks||{};
  const get=(obj,path,fallback)=>String(path).split(".").reduce((value,key)=>value==null?undefined:value[key],obj)??fallback;
  const num=(value,digits=4)=>value==null||Number.isNaN(Number(value))?"暂无数据":Number(value).toFixed(digits);
  const pct=(value,digits=3)=>value==null||Number.isNaN(Number(value))?"暂无数据":(Number(value)*100).toFixed(digits)+"%";
  const text=(id,value)=>{const node=document.getElementById(id);if(node)node.textContent=value==null?"暂无数据":String(value)};
  const card=(label,value,foot,klass="")=>`<div class="card span-3"><div class="kpi-label">${label}</div><div class="kpi-value ${klass}">${value}</div><div class="kpi-foot">${foot||""}</div></div>`;
  const compact=(value)=>value?String(value).length>24?String(value).slice(0,12)+"…"+String(value).slice(-8):String(value):"暂无数据";
  const metric=(obj,key,digits=6)=>num(obj&&obj[key],digits);
  const modelOrder=["centralized","non_dp_fedavg","strict_dp_fedavg","non_dp_proposed","strict_dp_proposed"];
  const colors={centralized:"blue",non_dp_fedavg:"red",strict_dp_fedavg:"orange",non_dp_proposed:"teal",strict_dp_proposed:"purple"};
  const training=data.training_metrics||{};
  const evaluation=data.evaluation||{};
  const internal=evaluation.source||{};
  const external=(data.external_generalization||{}).metrics?data.external_generalization||{}:evaluation.external||{};
  const centralMetrics=internal.metrics||get(training,"metrics.test",{});
  const federation=training.federation||{};
  const fedMetrics=get(federation,"metrics.test",{});
  const release=data.release_gate||{};
  const prepare=data.prepare||{};
  const dataset=prepare.dataset||internal.dataset||{};
  const graph=prepare.graph||{};
  const dispatch=data.dispatch||{};
  const audit=data.audit||{};
  const active=data.active||{};
  const best=data.best_config||{};
  const currentRun=meta.current_run_id||active.run_id||training.run_id||"—";

  text("generatedAt",meta.generated_at||"—"); text("runId","run "+currentRun); text("benchmarkLabel",(benchmark.label||"V3.1 KG 关系补全历史基准")+" · "+(benchmark.source_run_id||"—"));
  const releasePass=release.release_status==="PASS";
  const releaseNode=document.getElementById("releaseBadge"); releaseNode.textContent=release.release_status||"暂无发布状态"; releaseNode.className="badge "+(releasePass?"":"warn");
  document.getElementById("overviewCards").innerHTML=[
    card("页面模式","STATIC","离线单文件"),
    card("数据集",dataset.dataset||"暂无数据",dataset.rows?Number(dataset.rows).toLocaleString()+" rows":"暂无数据"),
    card("ST-EVCDP 站点",dataset.stations||"暂无数据","训练主数据"),
    card("图拓扑",dataset.topology_source||"暂无数据","数据集邻接或显式回退"),
    card("当前运行",compact(currentRun),"run id"),
    card("数据指纹",compact(get(internal,"source_fingerprint",get(prepare,"source_fingerprint",null))),"SHA-256", "mono")
  ].join("");
  document.getElementById("graphCards").innerHTML=[
    card("KG 节点",graph.node_count??"暂无数据","规范化实体"),
    card("KG 边",graph.edge_count??"暂无数据","真实 edge index"),
    card("关系类型",graph.relation_types?graph.relation_types.length:"暂无数据","关系索引"),
    card("修复关系索引",get(graph,"metadata.missing_relations_repaired","暂无数据"),"兼容输入修复")
  ].join("");

  const benchmarkRows=document.getElementById("benchmarkRows");
  benchmarkRows.innerHTML=modelOrder.map((key)=>{const row=tracks[key]||{};const highlight=key==="strict_dp_proposed"?" class=\"highlight\"":"";return `<tr${highlight}><td>${row.label||key}</td><td>${metric(row,"mrr",10)}</td><td>${metric(row,"hits_at_1",10)}</td><td>${metric(row,"hits_at_10",10)}</td><td>${row.queries??"暂无数据"}</td></tr>`}).join("");
  function renderBars(target,field){
    const node=document.getElementById(target); const max=1;
    node.innerHTML=modelOrder.map((key)=>{const row=tracks[key]||{};const value=Number(row[field]||0);return `<div class="bar-row"><span class="bar-label">${row.label||key}</span><span class="bar-track"><i class="bar-fill ${colors[key]||"blue"}" style="width:${Math.max(0,Math.min(100,value/max*100))}%"></i></span><span class="bar-value">${num(value,6)}</span></div>`}).join("");
  }
  renderBars("mrrBars","mrr"); renderBars("hit10Bars","hits_at_10");
  const comparison=benchmark.comparison||{};
  document.getElementById("benchmarkCards").innerHTML=[
    card("严格 DP Proposed-FL MRR",metric(tracks.strict_dp_proposed,"mrr",10),"接近集中式", "ok"),
    card("与集中式 MRR 差距",pct(comparison.strict_dp_mrr_relative_gap,6),"V3.1 exact comparison", "ok"),
    card("Hit@10 差距",num(comparison.strict_dp_hit10_gap,10),"集中式与 Proposed-FL 均为 1.0", "ok"),
    card("差距恢复",pct(comparison.gap_recovery,3),"相对 FedAvg 基线", "ok"),
    card("95% CI 下界优势",num(comparison.strict_dp_mrr_ci95_lower_vs_fedavg,6),"严格 DP Proposed-FL vs FedAvg"),
    card("最小种子相对增益",num(comparison.min_seed_mrr_relative_gain_vs_fedavg,3)+"×","相对 FedAvg")
  ].join("");
  text("benchmarkNote",benchmark.interpretation_note||"V3.1 结果解释说明暂无数据。");

  document.getElementById("currentCards").innerHTML=[
    card("集中式 MAE",metric(centralMetrics,"mae",6),"ST-EVCDP test"),
    card("集中式 RMSE",metric(centralMetrics,"rmse",6),"ST-EVCDP test"),
    card("集中式 R²",metric(centralMetrics,"r2",6),"ST-EVCDP test"),
    card("集中式 WAPE",pct(centralMetrics.wape,3),"ST-EVCDP test"),
    card("持久性 MAE",metric(get(training,"metrics.persistence_test",{}),"mae",6),"基线"),
    card("规则投影",dispatch.valid?"PASS":"FAIL","硬约束状态",dispatch.valid?"ok":"bad")
  ].join("");
  document.getElementById("vflCards").innerHTML=[
    card("VFL MAE",metric(fedMetrics,"mae",6),"当前端到端仿真"),
    card("VFL RMSE",metric(fedMetrics,"rmse",6),"当前端到端仿真"),
    card("MAE 相对差距",pct(get(data,"centralized_vs_vfl.mae_relative_gap",release.vfl_mae_gap),3),"相对当前 centralized",get(data,"centralized_vs_vfl.within_five_percent",false)?"ok":"bad"),
    card("原始特征出域",federation.raw_features_egress??"暂无数据","必须为 0",federation.raw_features_egress===0?"ok":"bad"),
    card("DP ε",num(get(federation,"privacy_budget.epsilon_spent",null),6),"δ = "+num(get(federation,"privacy_budget.delta",null),6)),
    card("Quorum",get(federation,"privacy_budget.quorum","暂无数据"),"VFL secure audit")
  ].join("");
  text("vflNote",get(data,"centralized_vs_vfl.within_five_percent",false)?"当前 VFL-sim 与 centralized 差距满足 5% 门槛。":"当前 VFL-sim 尚未达到 5% 接近度门槛；该结果与上方 V3.1 KG 关系补全历史基准分栏展示。 ");
  document.getElementById("externalCards").innerHTML=[
    card("外部 MAE",metric(external.metrics||external,"mae",6),"UrbanEVST-EVCDP-v2"),
    card("外部 RMSE",metric(external.metrics||external,"rmse",6),"无泄漏评估"),
    card("外部 R²",metric(external.metrics||external,"r2",6),"无泄漏评估"),
    card("样本数",external.sample_count??"暂无数据","外部窗口")
  ].join("");
  text("externalNote","拓扑来源："+(external.topology_source||get(external,"dataset.topology_source","暂无数据"))+"；外部数据未用于训练或调参。");

  const configEntries=[
    ["最佳配置来源",best.trial_id||get(data,"tuning_summary.run_id",null)||"暂无数据"],
    ["窗口 / 预测步",(best.window??"—")+" / "+(best.horizon??"—")],
    ["hidden / bottleneck",(best.hidden_dim??"—")+" / "+(best.adapter_bottleneck??"—")],
    ["Adapter / graph",(best.adapter_mode??"—")+" / "+(best.graph_mode??"—")],
    ["learning rate",best.learning_rate??"暂无数据"],
    ["checkpoint",training.checkpoint||active.checkpoint||"暂无数据"]
  ];
  document.getElementById("tuningDetails").innerHTML=configEntries.map(([key,value])=>`<dt>${key}</dt><dd class="${key==="checkpoint"?"mono":""}">${value}</dd>`).join("");
  const auditChecks=Object.entries(audit).filter(([key])=>typeof audit[key]==="boolean");
  document.getElementById("operationsCards").innerHTML=[
    card("调度可行性",dispatch.valid?"PASS":"FAIL","硬约束投影",dispatch.valid?"ok":"bad"),
    card("规则违反数",Array.isArray(dispatch.violations)?dispatch.violations.length:"暂无数据","投影后",dispatch.violations?.length===0?"ok":"bad"),
    card("审计检查",auditChecks.length?auditChecks.filter(([,value])=>value).length+" / "+auditChecks.length:"暂无数据","布尔检查通过"),
    card("Release gate",release.release_status||"暂无数据","研究发布状态",releasePass?"ok":"warn-text")
  ].join("");
  text("operationsNote","调度修复 L1："+num(dispatch.repair_l1,6)+"；DP 默认预算 ε："+num(get(release,"dp_default.epsilon",null),3)+"；δ："+num(get(release,"dp_default.delta",null),6)+"。 "+(release.release_status||""));
  document.getElementById("snapshotJson").textContent=JSON.stringify({schema_version:data.schema_version,dashboard_metadata:meta,v31_model_comparison:benchmark,current_run_id:currentRun},null,2);
})();
</script>
</body>
</html>'''
