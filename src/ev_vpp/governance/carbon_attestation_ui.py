"""Shared HTML, CSS, and JavaScript for carbon attestation pages."""

from __future__ import annotations

import json
import shutil
from html import escape
from pathlib import Path
from typing import Any


ASSET_DIR = Path(__file__).resolve().parent / "assets"
CHART_ASSET_NAME = "chart.umd.min.js"


def chart_asset_path() -> Path:
    return ASSET_DIR / CHART_ASSET_NAME


def copy_chart_asset(target_dir: str | Path) -> Path:
    target = Path(target_dir) / CHART_ASSET_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(chart_asset_path(), target)
    return target


def build_page(
    *,
    title: str,
    subtitle: str,
    records: list[dict[str, Any]],
    summary: dict[str, Any],
    mode: str,
    chart_src: str,
    tamper: dict[str, Any] | None = None,
) -> str:
    live_controls = _live_controls() if mode == "live" else ""
    section_nav = _section_nav(mode)
    mode_label = "实时输入页" if mode == "live" else "静态报告"
    detail_index = "05" if mode == "live" else "04"
    status_text = "系统就绪，等待现场操作。" if mode == "live" else "报告数据已加载，当前为离线只读视图。"
    return PAGE_TEMPLATE.replace("__TITLE__", escape(title)).replace(
        "__SUBTITLE__", escape(subtitle)
    ).replace(
        "__MODE_LABEL__", mode_label
    ).replace(
        "__SECTION_NAV__", section_nav
    ).replace(
        "__DETAIL_INDEX__", detail_index
    ).replace(
        "__LIVE_CONTROLS__", live_controls
    ).replace(
        "__STATUS_TEXT__", status_text
    ).replace(
        "__CHART_SRC__", escape(chart_src, quote=True)
    ).replace(
        "__PAGE_CONFIG__", _json_for_script({"mode": mode})
    ).replace(
        "__INITIAL_RECORDS__", _json_for_script(records)
    ).replace(
        "__INITIAL_SUMMARY__", _json_for_script(summary)
    ).replace(
        "__INITIAL_TAMPER__", _json_for_script(tamper or {})
    )


def _json_for_script(payload: Any) -> str:
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _live_controls() -> str:
    return """
    <section class="panel input-panel section-block" id="input">
      <div class="section-head">
        <div>
          <p class="eyebrow">Live Attestation</p>
          <h2>现场充电数据存证</h2>
          <p class="section-note">输入一次充电会话，系统将同步完成碳排核算、积分计算与哈希链写入。</p>
        </div>
        <span class="section-index">04</span>
      </div>
      <form id="attestForm">
        <div class="form-grid primary-fields">
          <div class="field"><label for="vehicle_id">车辆 ID</label><input id="vehicle_id" name="vehicle_id" value="EV001" required></div>
          <div class="field"><label for="station_id">站点 ID</label><input id="station_id" name="station_id" value="ST-1" required></div>
          <div class="field"><label for="session_id">Session ID</label><input id="session_id" name="session_id" placeholder="自动生成"></div>
          <div class="field"><label for="charge_kwh">充电量 kWh</label><input id="charge_kwh" name="charge_kwh" type="number" min="0.001" step="0.001" value="18.5" required></div>
          <div class="field"><label for="green_energy_ratio">绿电比例 0-1</label><input id="green_energy_ratio" name="green_energy_ratio" type="number" min="0" max="1" step="0.01" value="0.72" required></div>
          <div class="field"><label for="grid_ci_g_per_kwh">电网碳强度 g/kWh</label><input id="grid_ci_g_per_kwh" name="grid_ci_g_per_kwh" type="number" min="0" step="0.1" value="315" required></div>
        </div>
        <details class="advanced-fields">
          <summary>展开核算与凭证信息</summary>
          <div class="form-grid advanced-grid">
            <div class="field"><label for="region">核算区域</label><select id="region" name="region"><option value="national">全国</option><option value="north">华北</option><option value="northeast">东北</option><option value="east">华东</option><option value="central">华中</option><option value="northwest">西北</option><option value="south">南方</option><option value="southwest">西南</option></select></div>
            <div class="field"><label for="metering_source">电量数据来源</label><select id="metering_source" name="metering_source"><option value="self_reported">人工填报</option><option value="platform">平台采集</option><option value="verified">计量校验</option></select></div>
            <div class="field"><label for="factor_source">碳因子来源</label><select id="factor_source" name="factor_source"><option value="manual">人工输入</option><option value="modeled">模型估算</option><option value="official_annual_region">官方年度区域</option><option value="official_time_region">官方时段区域</option></select></div>
            <div class="field"><label for="certified_green_ratio">已核销绿证比例 0-1</label><input id="certified_green_ratio" name="certified_green_ratio" type="number" min="0" max="1" step="0.01" value="0"></div>
            <div class="field"><label for="green_certificate_id">绿证或交易凭证编号</label><input id="green_certificate_id" name="green_certificate_id" placeholder="可选"></div>
            <div class="field"><label for="residual_mix_ci_g_per_kwh">剩余电力因子 g/kWh</label><input id="residual_mix_ci_g_per_kwh" name="residual_mix_ci_g_per_kwh" type="number" min="0" step="0.1" placeholder="默认使用基准因子"></div>
            <div class="field"><label for="dispatch_reference">调度事件编号</label><input id="dispatch_reference" name="dispatch_reference" placeholder="可选"></div>
            <div class="field"><label for="counterfactual_ci_g_per_kwh">反事实碳强度 g/kWh</label><input id="counterfactual_ci_g_per_kwh" name="counterfactual_ci_g_per_kwh" type="number" min="0" step="0.1" placeholder="关联调度事件时填写"></div>
            <div class="check-stack">
              <label class="check-row" for="green_certificate_retired"><input id="green_certificate_retired" name="green_certificate_retired" type="checkbox">绿证已核销</label>
              <label class="check-row" for="green_certificate_time_matched"><input id="green_certificate_time_matched" name="green_certificate_time_matched" type="checkbox">绿证已完成时段匹配</label>
            </div>
          </div>
        </details>
        <div class="actions">
          <button type="submit">提交存证</button>
          <button type="button" class="generate" id="randomAttestation">随机生成并存证</button>
          <button type="button" class="secondary" id="initDemo">重置样例</button>
          <button type="button" class="warn" id="tamperDemo">篡改检测</button>
        </div>
      </form>
    </section>
"""


def _section_nav(mode: str) -> str:
    items = [
        ("overview", "项目概览"),
        ("carbon", "碳效表现"),
        ("stations", "站点对比"),
        ("trust", "可信存证"),
    ]
    if mode == "live":
        items.append(("input", "现场录入"))
    items.append(("records", "技术明细"))
    return "".join(f'<a href="#{target}">{label}</a>' for target, label in items)


PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__TITLE__</title>
  <style>
    :root {
      --canvas: #eef4f7;
      --panel: #ffffff;
      --panel-soft: #f7fbfc;
      --line: #d8e4e8;
      --line-strong: #bfd2d8;
      --text: #102a36;
      --muted: #617784;
      --navy: #082c3a;
      --blue: #176b87;
      --teal: #0b8a72;
      --teal-dark: #076b5a;
      --mint: #dff5ee;
      --amber: #b66b1b;
      --red: #b43d35;
      --shadow: 0 14px 34px rgba(18, 61, 74, .09);
    }
    * { box-sizing: border-box; }
    html { min-width: 1440px; }
    body {
      min-width: 1440px;
      margin: 0;
      font-family: Inter, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", Arial, sans-serif;
      background:
        linear-gradient(rgba(13, 87, 103, .035) 1px, transparent 1px),
        linear-gradient(90deg, rgba(13, 87, 103, .035) 1px, transparent 1px),
        var(--canvas);
      background-size: 40px 40px;
      color: var(--text);
      line-height: 1.5;
    }
    main { width: calc(100% - 96px); max-width: 1740px; margin: 0 auto; padding: 28px 0 64px; }
    h1, h2, h3, p { margin-top: 0; }
    h1 { margin-bottom: 14px; font-size: 42px; line-height: 1.18; letter-spacing: -.035em; }
    h2 { margin-bottom: 0; font-size: 25px; line-height: 1.25; letter-spacing: -.02em; }
    h3 { margin-bottom: 10px; font-size: 16px; }
    a { color: inherit; }
    .hero-shell {
      position: relative;
      overflow: hidden;
      min-height: 244px;
      border: 1px solid rgba(150, 228, 216, .18);
      border-radius: 28px;
      background:
        radial-gradient(circle at 86% 18%, rgba(52, 212, 180, .24), transparent 26%),
        radial-gradient(circle at 72% 118%, rgba(40, 144, 174, .34), transparent 38%),
        linear-gradient(118deg, #062b39 0%, #0a4050 54%, #07675c 112%);
      box-shadow: 0 22px 48px rgba(5, 43, 55, .18);
      color: #fff;
    }
    .hero-shell::before, .hero-shell::after {
      position: absolute;
      content: "";
      border: 1px solid rgba(185, 245, 233, .16);
      border-radius: 50%;
      pointer-events: none;
    }
    .hero-shell::before { width: 430px; height: 430px; right: 64px; top: -258px; }
    .hero-shell::after { width: 260px; height: 260px; right: 220px; bottom: -212px; }
    .hero {
      position: relative;
      z-index: 1;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 48px;
      align-items: end;
      padding: 46px 52px 36px;
    }
    .hero-copy { max-width: 1040px; }
    .hero .subtitle { max-width: 900px; margin-bottom: 0; color: rgba(238, 253, 250, .78); font-size: 17px; line-height: 1.7; }
    .hero .eyebrow { color: #71dfc8; }
    .eyebrow {
      margin-bottom: 8px;
      color: var(--teal-dark);
      font-size: 12px;
      font-weight: 800;
      letter-spacing: .16em;
      text-transform: uppercase;
    }
    .badge-row { display: flex; gap: 10px; align-items: center; justify-content: flex-end; padding-bottom: 5px; }
    .badge {
      display: inline-flex;
      align-items: center;
      min-height: 34px;
      padding: 7px 13px;
      border: 1px solid rgba(222, 247, 242, .22);
      border-radius: 999px;
      background: rgba(255, 255, 255, .10);
      color: #eaf8f5;
      font-size: 13px;
      font-weight: 750;
      white-space: nowrap;
      backdrop-filter: blur(8px);
    }
    .badge::before { width: 7px; height: 7px; margin-right: 7px; border-radius: 50%; background: #99afba; content: ""; }
    .badge.ok { border-color: rgba(107, 229, 198, .34); background: rgba(16, 150, 122, .22); color: #b9f3e3; }
    .badge.ok::before { background: #5fe0bd; box-shadow: 0 0 0 4px rgba(95, 224, 189, .12); }
    .badge.bad { border-color: rgba(255, 159, 150, .32); background: rgba(180, 61, 53, .24); color: #ffd6d2; }
    .badge.bad::before { background: #ff8478; }
    .section-nav {
      position: sticky;
      z-index: 20;
      top: 0;
      display: flex;
      align-items: center;
      gap: 8px;
      min-height: 60px;
      margin: 0 28px;
      padding: 10px 18px;
      border: 1px solid rgba(201, 222, 226, .82);
      border-top: 0;
      border-radius: 0 0 18px 18px;
      background: rgba(247, 251, 252, .94);
      box-shadow: 0 10px 26px rgba(14, 56, 68, .08);
      backdrop-filter: blur(16px);
    }
    .section-nav::before { margin-right: 12px; color: var(--muted); font-size: 12px; font-weight: 800; letter-spacing: .12em; content: "REPORT SECTIONS"; }
    .section-nav a {
      padding: 8px 14px;
      border-radius: 9px;
      color: #385562;
      font-size: 14px;
      font-weight: 700;
      text-decoration: none;
    }
    .section-nav a:hover, .section-nav a:focus-visible { background: #e5f4f1; color: var(--teal-dark); outline: none; }
    .metrics {
      position: relative;
      z-index: 2;
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 16px;
      margin: 24px 0 18px;
    }
    .metric {
      position: relative;
      overflow: hidden;
      min-height: 126px;
      padding: 24px 25px;
      border: 1px solid var(--line);
      border-radius: 18px;
      background: var(--panel);
      box-shadow: var(--shadow);
    }
    .metric::before { position: absolute; inset: 0 auto 0 0; width: 4px; background: linear-gradient(var(--blue), var(--teal)); content: ""; }
    .metric::after { position: absolute; width: 78px; height: 78px; right: -28px; top: -32px; border-radius: 50%; background: rgba(17, 139, 116, .08); content: ""; }
    .metric .label { margin-bottom: 12px; }
    .label { color: var(--muted); font-size: 13px; font-weight: 650; }
    .value { color: var(--text); font-size: 31px; font-weight: 850; line-height: 1.1; letter-spacing: -.03em; font-variant-numeric: tabular-nums; }
    .value.ok, .ok { color: var(--teal-dark); }
    .bad { color: var(--red); }
    .unit { margin-left: 5px; color: #78909a; font-size: 12px; font-weight: 700; }
    .panel {
      padding: 25px 27px;
      border: 1px solid var(--line);
      border-radius: 20px;
      background: var(--panel);
      box-shadow: var(--shadow);
    }
    .section-block { margin-top: 22px; scroll-margin-top: 78px; }
    .section-heading {
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 30px;
      margin: 34px 4px 17px;
    }
    .section-heading h2 { font-size: 29px; }
    .section-heading p { max-width: 740px; margin: 0; color: var(--muted); font-size: 14px; line-height: 1.7; text-align: right; }
    .section-head { display: flex; justify-content: space-between; gap: 20px; align-items: flex-start; margin-bottom: 18px; }
    .section-note { max-width: 780px; margin: 8px 0 0; color: var(--muted); font-size: 14px; line-height: 1.65; }
    .section-index { color: #b9cbd0; font-size: 30px; font-weight: 850; letter-spacing: -.04em; }
    .insight-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 16px;
      margin-bottom: 8px;
    }
    .insight-card {
      min-height: 112px;
      padding: 20px 22px;
      border: 1px solid #cfe1e4;
      border-radius: 16px;
      background: linear-gradient(145deg, rgba(255,255,255,.94), rgba(237,248,247,.94));
    }
    .insight-label { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; color: var(--muted); font-size: 12px; font-weight: 750; }
    .insight-label::before { width: 8px; height: 8px; border-radius: 50%; background: var(--teal); content: ""; }
    .insight-value { color: var(--navy); font-size: 22px; font-weight: 850; letter-spacing: -.025em; }
    .insight-copy { margin-top: 5px; color: var(--muted); font-size: 12px; }
    .visual-dashboard {
      display: grid;
      grid-template-columns: repeat(12, minmax(0, 1fr));
      gap: 18px;
    }
    .visual-trend { grid-column: span 8; }
    .visual-composition { grid-column: span 4; }
    .visual-station, .visual-efficiency { grid-column: span 6; }
    .visual-green { grid-column: span 12; }
    .chart-box { position: relative; height: 330px; }
    .visual-trend .chart-box, .visual-composition .chart-box { height: 392px; }
    .visual-green .chart-box { height: 360px; }
    .donut-center {
      position: absolute;
      inset: 50% auto auto 50%;
      transform: translate(-50%, -50%);
      display: grid;
      gap: 4px;
      width: 138px;
      text-align: center;
      pointer-events: none;
    }
    .donut-center strong { font-size: 29px; letter-spacing: -.03em; }
    .donut-center span { color: var(--muted); font-size: 12px; }
    .empty {
      position: absolute;
      inset: 0;
      display: none;
      place-items: center;
      padding: 24px;
      border: 1px dashed var(--line-strong);
      border-radius: 14px;
      background: var(--panel-soft);
      color: var(--muted);
      text-align: center;
    }
    .chart-box.empty-state canvas { display: none; }
    .chart-box.empty-state .donut-center { display: none; }
    .chart-box.empty-state .empty { display: grid; }
    .trust-grid { display: grid; grid-template-columns: minmax(0, 7fr) minmax(460px, 5fr); gap: 18px; align-items: stretch; }
    .trust-grid .panel { min-height: 430px; }
    .tamper-process-panel { grid-column: 1 / -1; min-height: 0 !important; }
    .tamper-process-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 24px; }
    .tamper-run-state { flex: 0 0 auto; padding: 7px 12px; border: 1px solid var(--line); border-radius: 999px; background: var(--panel-soft); color: var(--muted); font-size: 12px; font-weight: 800; }
    .tamper-run-state.active { border-color: #e7c899; background: #fff7e9; color: var(--amber); }
    .tamper-run-state.done { border-color: #efbbb6; background: #fff0ef; color: var(--red); }
    .tamper-timeline { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-top: 22px; }
    .tamper-stage {
      position: relative;
      min-height: 126px;
      padding: 16px;
      border: 1px solid var(--line);
      border-radius: 14px;
      background: var(--panel-soft);
      transition: border-color .2s ease, background .2s ease, transform .2s ease, box-shadow .2s ease;
    }
    .tamper-stage:not(:last-child)::after { position: absolute; top: 31px; right: -11px; z-index: 2; width: 11px; height: 2px; background: var(--line-strong); content: ""; }
    .tamper-stage-number { display: grid; place-items: center; width: 30px; height: 30px; margin-bottom: 12px; border-radius: 50%; background: #e5eef1; color: var(--muted); font-size: 12px; font-weight: 900; }
    .tamper-stage strong { display: block; margin-bottom: 6px; font-size: 14px; }
    .tamper-stage p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.55; }
    .tamper-stage.active { transform: translateY(-3px); border-color: #d6ad6d; background: #fff9ee; box-shadow: 0 10px 22px rgba(182, 107, 27, .13); }
    .tamper-stage.active .tamper-stage-number { background: #f3d7aa; color: #8b5216; }
    .tamper-stage.pass { border-color: #acdacc; background: #effaf6; }
    .tamper-stage.pass .tamper-stage-number { background: #cceee3; color: var(--teal-dark); }
    .tamper-stage.fail { border-color: #efbbb6; background: #fff1f0; }
    .tamper-stage.fail .tamper-stage-number { background: #f7d1ce; color: var(--red); }
    .tamper-evidence { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.35fr) minmax(0, 1fr); gap: 12px; margin-top: 14px; }
    .evidence-card { min-height: 128px; padding: 16px; border: 1px solid var(--line); border-radius: 13px; background: #fff; }
    .evidence-card .label { margin-bottom: 10px; }
    .evidence-change { display: grid; grid-template-columns: 1fr auto 1fr; gap: 9px; align-items: center; }
    .evidence-value { padding: 9px 10px; border-radius: 9px; background: var(--panel-soft); font-variant-numeric: tabular-nums; }
    .evidence-value.after { background: #fff0ef; color: var(--red); font-weight: 800; }
    .evidence-arrow { color: var(--muted); font-weight: 900; }
    .evidence-hash { display: grid; gap: 7px; }
    .evidence-hash div { display: grid; grid-template-columns: 74px minmax(0, 1fr); gap: 8px; align-items: start; color: var(--muted); font-size: 12px; }
    .evidence-hash code { padding: 6px 8px; border-radius: 7px; background: var(--panel-soft); }
    .evidence-hash .mismatch code { background: #fff0ef; color: var(--red); }
    .ledger-verdicts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .ledger-verdict { padding: 10px; border-radius: 9px; background: var(--panel-soft); color: var(--muted); font-size: 12px; }
    .ledger-verdict strong { display: block; margin-top: 4px; color: var(--text); }
    .ledger-verdict.ok { background: #effaf6; }
    .ledger-verdict.ok strong { color: var(--teal-dark); }
    .ledger-verdict.bad { background: #fff0ef; }
    .ledger-verdict.bad strong { color: var(--red); }
    .summary-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
    .status-card {
      min-height: 94px;
      padding: 16px;
      border: 1px solid var(--line);
      border-radius: 13px;
      background: var(--panel-soft);
    }
    .status-card .label { margin-bottom: 8px; }
    .status-card strong { font-size: 15px; }
    .status-card code { display: block; margin-top: 5px; }
    .status {
      margin-top: 14px;
      padding: 13px 15px;
      border-left: 3px solid var(--blue);
      border-radius: 10px;
      background: #ebf5f8;
      color: #1a5f75;
      font-size: 13px;
      line-height: 1.5;
      white-space: pre-wrap;
    }
    .ledger-flow { min-height: 330px; }
    .ledger-more { padding: 0 0 10px 57px; color: var(--muted); font-size: 12px; }
    .ledger-node {
      position: relative;
      display: grid;
      grid-template-columns: 44px minmax(0, 1fr);
      gap: 13px;
      padding: 11px 0;
      border-bottom: 1px solid var(--line);
    }
    .ledger-node:last-child { border-bottom: 0; }
    .ledger-index {
      display: grid;
      place-items: center;
      align-self: start;
      width: 38px;
      height: 38px;
      border: 1px solid #bce1d7;
      border-radius: 12px;
      background: var(--mint);
      color: var(--teal-dark);
      font-size: 12px;
      font-weight: 850;
    }
    .ledger-node.bad .ledger-index { border-color: #f0beba; background: #fceceb; color: var(--red); }
    .ledger-node.broken .ledger-index { border-color: #ead3ad; background: #fff5e6; color: var(--amber); }
    .ledger-node.latest { margin: 0 -10px; padding-right: 10px; padding-left: 10px; border-radius: 11px; background: #eef9f6; box-shadow: inset 3px 0 0 var(--teal); }
    .ledger-copy { min-width: 0; }
    .ledger-copy strong { display: block; margin-bottom: 5px; font-size: 13px; }
    .hash-line { display: grid; grid-template-columns: 48px minmax(0, 1fr); gap: 7px; color: var(--muted); font-size: 12px; line-height: 1.55; }
    .hash-line code { overflow-wrap: anywhere; }
    .ledger-empty { min-height: 330px; display: grid; place-items: center; padding: 24px; border: 1px dashed var(--line-strong); border-radius: 14px; color: var(--muted); text-align: center; }
    form { display: grid; gap: 0; }
    .form-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px 18px; }
    .field label, label { display: block; margin: 0 0 7px; color: #4f6976; font-size: 13px; font-weight: 700; }
    input:not([type="checkbox"]), select {
      width: 100%;
      min-height: 44px;
      padding: 10px 12px;
      border: 1px solid #cadadf;
      border-radius: 10px;
      background: #fbfdfe;
      color: var(--text);
      font: inherit;
    }
    input:not([type="checkbox"]):focus, select:focus { border-color: var(--teal); outline: 3px solid rgba(11, 138, 114, .14); background: #fff; }
    .advanced-fields { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--line); }
    .advanced-fields summary { width: max-content; padding: 8px 12px; border-radius: 9px; background: #eaf6f4; color: var(--teal-dark); cursor: pointer; font-size: 13px; font-weight: 800; }
    .advanced-grid { margin-top: 17px; }
    .check-stack { display: flex; align-items: center; gap: 20px; min-height: 44px; align-self: end; }
    .check-row { display: flex; align-items: center; gap: 8px; margin: 0; color: var(--text); white-space: nowrap; }
    .check-row input { width: 17px; height: 17px; margin: 0; accent-color: var(--teal); }
    .actions { display: flex; gap: 10px; margin-top: 20px; }
    button {
      min-height: 44px;
      padding: 10px 20px;
      border: 0;
      border-radius: 10px;
      background: linear-gradient(135deg, #087e6a, #0b9a7d);
      box-shadow: 0 7px 16px rgba(11, 138, 114, .18);
      color: #fff;
      font-weight: 800;
      cursor: pointer;
    }
    button:hover { filter: brightness(.96); }
    button:focus-visible { outline: 3px solid rgba(11, 138, 114, .24); outline-offset: 2px; }
    button:disabled { cursor: wait; filter: grayscale(.25); opacity: .62; }
    button.generate { background: linear-gradient(135deg, #176b87, #1686a5); box-shadow: 0 7px 16px rgba(23, 107, 135, .18); }
    button.secondary { background: #31596a; box-shadow: none; }
    button.warn { background: #a84a42; box-shadow: none; }
    .toolbar { display: grid; grid-template-columns: minmax(360px, 1fr) 230px; gap: 12px; margin-bottom: 16px; }
    table { width: 100%; min-width: 1540px; border-collapse: separate; border-spacing: 0; font-size: 13px; }
    th, td { padding: 12px 10px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: middle; }
    th { background: #eaf3f5; color: #506a76; font-size: 12px; font-weight: 800; white-space: nowrap; }
    tbody tr:nth-child(even) { background: #f9fcfc; }
    tbody tr:hover { background: #edf8f5; }
    tbody tr.latest-record { background: #eaf8f3; box-shadow: inset 3px 0 0 var(--teal); }
    td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
    code { color: #17617a; font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace; font-size: 11px; word-break: break-all; }
    .table-wrap { overflow-x: auto; border: 1px solid var(--line); border-radius: 14px; background: #fff; }
    .table-empty { display: none; padding: 22px; color: var(--muted); }
    .table-wrap.empty table { display: none; }
    .table-wrap.empty .table-empty { display: block; }
  </style>
</head>
<body>
  <main>
    <section class="hero-shell section-block" id="overview">
      <header class="hero">
        <div class="hero-copy">
          <p class="eyebrow">EV-VPP · Carbon Intelligence &amp; Trusted Ledger</p>
          <h1>__TITLE__</h1>
          <p class="subtitle">__SUBTITLE__</p>
        </div>
        <div class="badge-row" aria-label="报告状态">
          <span class="badge">__MODE_LABEL__</span>
          <span class="badge" id="chainBadge">账本待校验</span>
          <span class="badge" id="tamperBadge">篡改检测待运行</span>
        </div>
      </header>
    </section>

    <nav class="section-nav" aria-label="报告章节导航">__SECTION_NAV__</nav>

    <section class="metrics" aria-label="核心指标">
      <div class="metric"><div class="label">链上存证记录</div><div class="value"><span id="recordCount">0</span><span class="unit">条</span></div></div>
      <div class="metric"><div class="label">聚合充电量</div><div class="value"><span id="chargeTotal">0</span><span class="unit">kWh</span></div></div>
      <div class="metric"><div class="label">位置口径排放</div><div class="value"><span id="carbonTotal">0</span><span class="unit">kgCO₂</span></div></div>
      <div class="metric"><div class="label">有效减排量</div><div class="value ok"><span id="reductionTotal">0</span><span class="unit">kgCO₂</span></div></div>
      <div class="metric"><div class="label">碳效激励积分</div><div class="value ok"><span id="creditTotal">0</span><span class="unit">pts</span></div></div>
    </section>

    <section class="insight-grid" aria-label="项目成果摘要">
      <article class="insight-card"><div class="insight-label">相对基准减排</div><div class="insight-value" id="insightReduction">0.0%</div><div class="insight-copy">位置口径排放相对基准的下降比例</div></article>
      <article class="insight-card"><div class="insight-label">聚合站点覆盖</div><div class="insight-value" id="insightStations">0 个站点</div><div class="insight-copy">当前账本中参与核算的充电站点</div></article>
      <article class="insight-card"><div class="insight-label">数据可信质量</div><div class="insight-value" id="insightQuality">-</div><div class="insight-copy">计量与碳因子来源的综合质量评分</div></article>
      <article class="insight-card"><div class="insight-label">链上审计状态</div><div class="insight-value" id="insightChain">待校验</div><div class="insight-copy">区块哈希与前序指针完整性验证</div></article>
    </section>

    <div class="section-heading section-block" id="carbon">
      <div><p class="eyebrow">01 · Carbon Performance</p><h2>碳效表现与减排成果</h2></div>
      <p>从单次充电会话趋势与整体碳效构成两个视角，展示 EV 聚合调度产生的能源与减排价值。</p>
    </div>
    <section class="visual-dashboard carbon-dashboard" aria-label="碳效表现可视化">
      <div class="panel visual-trend">
        <div class="section-head">
          <div>
            <p class="eyebrow">趋势</p>
            <h2>会话趋势总览</h2>
          </div>
        </div>
        <div class="chart-box" id="trendBox"><canvas id="trendChart" role="img" aria-label="按会话展示充电量、位置排放、减排和碳效积分趋势"></canvas><div class="empty">暂无存证记录，提交或重置样例后显示趋势。</div></div>
      </div>
      <div class="panel visual-composition">
        <div class="section-head">
          <div>
            <p class="eyebrow">碳效</p>
            <h2>碳效构成</h2>
          </div>
        </div>
        <div class="chart-box" id="compositionBox">
          <canvas id="compositionChart" role="img" aria-label="实际碳排与已减排量构成"></canvas>
          <div class="donut-center"><strong id="compositionRate">0.0%</strong><span>相对基准减排率</span><span id="compositionBaseline">基准 0 kg</span></div>
          <div class="empty">暂无碳效构成数据。</div>
        </div>
      </div>
    </section>

    <div class="section-heading section-block" id="stations">
      <div><p class="eyebrow">02 · Station Intelligence</p><h2>站点运行与绿色效率</h2></div>
      <p>对比各聚合站点的充电负荷、减排贡献与碳强度，定位更具绿色调度价值的运行场景。</p>
    </div>
    <section class="visual-dashboard station-dashboard" aria-label="站点运行可视化">
      <div class="panel visual-station">
        <div class="section-head">
          <div>
            <p class="eyebrow">站点</p>
            <h2>站点汇总</h2>
          </div>
        </div>
        <div class="chart-box" id="stationBox"><canvas id="stationChart" role="img" aria-label="各站点充电量、位置排放和碳效积分汇总"></canvas><div class="empty">暂无站点汇总数据。</div></div>
      </div>
      <div class="panel visual-efficiency">
        <div class="section-head">
          <div>
            <p class="eyebrow">效率</p>
            <h2>站点绿色效率</h2>
          </div>
        </div>
        <div class="chart-box" id="efficiencyBox"><canvas id="efficiencyChart" role="img" aria-label="各站点加权绿电比例和实际碳强度对比"></canvas><div class="empty">暂无站点效率数据。</div></div>
      </div>
      <div class="panel visual-green">
        <div class="section-head">
          <div>
            <p class="eyebrow">绿电</p>
            <h2>绿电比例与碳强度</h2>
          </div>
        </div>
        <div class="chart-box" id="greenBox"><canvas id="greenChart" role="img" aria-label="各会话绿电比例、碳强度和充电量关系"></canvas><div class="empty">暂无绿电比例数据。</div></div>
      </div>
    </section>

    <div class="section-heading section-block" id="trust">
      <div><p class="eyebrow">03 · Trusted Attestation</p><h2>区块链可信存证</h2></div>
      <p>以哈希链验证、篡改识别和区块连接关系支撑碳数据的可追溯、可核验与可审计。</p>
    </div>
    <section class="trust-grid" aria-label="可信存证状态">
      <section class="panel ledger-panel">
        <div class="section-head">
          <div>
            <p class="eyebrow">Ledger Integrity</p>
            <h2>链式完整性</h2>
            <p class="section-note">核验账本首尾哈希、链连接状态、市场口径排放及积分策略版本。</p>
          </div>
        </div>
        <div class="summary-grid">
          <div class="status-card"><div class="label">链验证</div><strong id="verifyText">-</strong></div>
          <div class="status-card"><div class="label">篡改检测</div><strong id="tamperText">-</strong></div>
          <div class="status-card"><div class="label">首条存证 hash</div><code id="firstHash">-</code></div>
          <div class="status-card"><div class="label">最新区块 hash</div><code id="lastHash">-</code></div>
          <div class="status-card"><div class="label">市场口径排放</div><strong id="marketTotal">-</strong></div>
          <div class="status-card"><div class="label">平均数据质量</div><strong id="qualityAverage">-</strong></div>
          <div class="status-card"><div class="label">积分策略版本</div><code id="policyVersions">-</code></div>
        </div>
        <div id="status" class="status" role="status" aria-live="polite">__STATUS_TEXT__</div>
      </section>
      <section class="panel visual-ledger">
        <div class="section-head">
          <div>
            <p class="eyebrow">Block Connections</p>
            <h2>最近区块连接</h2>
          </div>
        </div>
        <div class="ledger-flow" id="ledgerFlow" role="img" aria-label="最近五个碳存证区块的哈希连接状态"></div>
      </section>
      <section class="panel tamper-process-panel" aria-labelledby="tamperProcessTitle">
        <div class="tamper-process-head">
          <div>
            <p class="eyebrow">Tamper Detection Replay</p>
            <h2 id="tamperProcessTitle">篡改监测全过程</h2>
            <p class="section-note">正式账本保持只读；检测在隔离副本中完成，并逐步回放审计证据。</p>
          </div>
          <span class="tamper-run-state" id="tamperRunState" role="status" aria-live="polite">等待检测</span>
        </div>
        <div class="tamper-timeline" id="tamperTimeline" aria-label="篡改监测五阶段流程">
          <article class="tamper-stage" data-tamper-stage="copy"><span class="tamper-stage-number">01</span><strong>创建副本</strong><p>复制正式账本，建立隔离检测对象。</p></article>
          <article class="tamper-stage" data-tamper-stage="mutate"><span class="tamper-stage-number">02</span><strong>修改载荷</strong><p>改变目标区块中的碳排放字段。</p></article>
          <article class="tamper-stage" data-tamper-stage="rehash"><span class="tamper-stage-number">03</span><strong>重算哈希</strong><p>按规范化载荷重新计算 SHA-256。</p></article>
          <article class="tamper-stage" data-tamper-stage="locate"><span class="tamper-stage-number">04</span><strong>定位异常</strong><p>比对存储哈希并锁定异常区块。</p></article>
          <article class="tamper-stage" data-tamper-stage="isolate"><span class="tamper-stage-number">05</span><strong>告警隔离</strong><p>确认正式链有效并隔离篡改副本。</p></article>
        </div>
        <div class="tamper-evidence" id="tamperEvidence">
          <article class="evidence-card">
            <div class="label">载荷字段前后对比</div>
            <div class="evidence-change"><div class="evidence-value" id="tamperBefore">-</div><span class="evidence-arrow">→</span><div class="evidence-value after" id="tamperAfter">-</div></div>
            <p class="section-note" id="tamperTarget">尚未选择检测区块</p>
          </article>
          <article class="evidence-card">
            <div class="label">哈希证据</div>
            <div class="evidence-hash">
              <div><span>前序 hash</span><code id="tamperPrevHash">-</code></div>
              <div><span>存储 hash</span><code id="tamperStoredHash">-</code></div>
              <div class="mismatch"><span>重算 hash</span><code id="tamperRecomputedHash">-</code></div>
            </div>
          </article>
          <article class="evidence-card">
            <div class="label">隔离验证结论</div>
            <div class="ledger-verdicts">
              <div class="ledger-verdict" id="officialVerdict">正式账本<strong>等待验证</strong></div>
              <div class="ledger-verdict" id="copyVerdict">篡改副本<strong>等待检测</strong></div>
            </div>
          </article>
        </div>
      </section>
    </section>

__LIVE_CONTROLS__

    <section class="panel section-block" id="records">
      <div class="section-head">
        <div>
          <p class="eyebrow">Technical Records</p>
          <h2>技术明细与审计记录</h2>
          <p class="section-note">完整保留会话、核算口径、数据质量、积分策略与区块哈希，支持站点筛选和关键字检索。</p>
        </div>
        <span class="section-index">__DETAIL_INDEX__</span>
      </div>
      <div class="toolbar">
        <input id="recordSearch" aria-label="搜索存证记录" placeholder="搜索 session、站点、凭证或 hash">
        <select id="stationFilter" aria-label="按站点筛选"><option value="">全部站点</option></select>
      </div>
      <div class="table-wrap" id="recordsWrap">
        <table aria-label="碳足迹存证技术明细">
          <thead>
            <tr>
              <th scope="col">Session</th><th scope="col">站点</th><th scope="col">车辆 hash</th><th scope="col" class="num">充电</th><th scope="col" class="num">CI</th><th scope="col" class="num">绿电</th><th scope="col" class="num">位置排放</th><th scope="col" class="num">市场排放</th><th scope="col" class="num">减排</th><th scope="col" class="num">质量</th><th scope="col" class="num">碳效积分</th><th scope="col">策略</th><th scope="col">区块 hash</th>
            </tr>
          </thead>
          <tbody id="recordsBody"></tbody>
        </table>
        <div class="table-empty" id="recordsEmpty">没有匹配的存证记录。</div>
      </div>
    </section>
  </main>

  <script src="__CHART_SRC__"></script>
  <script id="pageConfig" type="application/json">__PAGE_CONFIG__</script>
  <script id="initialRecords" type="application/json">__INITIAL_RECORDS__</script>
  <script id="initialSummary" type="application/json">__INITIAL_SUMMARY__</script>
  <script id="initialTamper" type="application/json">__INITIAL_TAMPER__</script>
  <script>
    const pageConfig = readJson("pageConfig", { mode: "report" });
    let currentRecords = normalizeRecords(readJson("initialRecords", []));
    let currentSummary = readJson("initialSummary", {});
    let currentTamper = readJson("initialTamper", {});
    let latestGeneratedBlockHash = "";
    let tamperPlaybackToken = 0;
    const charts = {};
    const statusBox = document.querySelector("#status");
    const form = document.querySelector("#attestForm");
    const palette = {
      blue: "#176b87",
      teal: "#0b8a72",
      amber: "#b66b1b",
      red: "#b43d35",
      gray: "#617784",
      grid: "#d8e4e8"
    };

    function readJson(id, fallback) {
      const node = document.getElementById(id);
      if (!node) return fallback;
      try { return JSON.parse(node.textContent || ""); } catch (_) { return fallback; }
    }
    function number(value) {
      const parsed = Number(value);
      return Number.isFinite(parsed) ? parsed : 0;
    }
    function format(value, digits = 3) { return number(value).toFixed(digits); }
    function formatOptional(value, digits = 3) { return value === null || value === undefined ? "-" : format(value, digits); }
    function percent(value) { return `${(number(value) * 100).toFixed(1)}%`; }
    function shortHash(value, n = 10) {
      if (!value) return "-";
      const text = String(value);
      return text.length > n * 2 ? `${text.slice(0, n)}...${text.slice(-n)}` : text;
    }
    function escapeHtml(value) {
      return String(value ?? "-").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
    }

    const tamperStageOrder = ["copy", "mutate", "rehash", "locate", "isolate"];
    const tamperFinalStates = ["pass", "pass", "fail", "fail", "pass"];

    function cancelTamperPlayback() {
      tamperPlaybackToken += 1;
    }

    function setTamperStage(index, state) {
      const id = tamperStageOrder[index];
      const node = document.querySelector(`[data-tamper-stage="${id}"]`);
      if (node) node.className = `tamper-stage${state ? ` ${state}` : ""}`;
    }

    function resetTamperProcess(message = "等待检测") {
      tamperStageOrder.forEach((_, index) => setTamperStage(index, ""));
      const runState = document.querySelector("#tamperRunState");
      runState.textContent = message;
      runState.className = "tamper-run-state";
      document.querySelector("#tamperBefore").textContent = "-";
      document.querySelector("#tamperAfter").textContent = "-";
      document.querySelector("#tamperTarget").textContent = "尚未选择检测区块";
      document.querySelector("#tamperPrevHash").textContent = "-";
      document.querySelector("#tamperStoredHash").textContent = "-";
      document.querySelector("#tamperRecomputedHash").textContent = "-";
      const official = document.querySelector("#officialVerdict");
      const copy = document.querySelector("#copyVerdict");
      official.className = "ledger-verdict";
      official.innerHTML = "正式账本<strong>等待验证</strong>";
      copy.className = "ledger-verdict";
      copy.innerHTML = "篡改副本<strong>等待检测</strong>";
    }

    function populateTamperEvidence(tamper, revealThrough = 5) {
      const trace = tamper && tamper.trace ? tamper.trace : {};
      document.querySelector("#tamperTarget").textContent = revealThrough < 1
        ? `已创建隔离副本：${trace.tampered_copy || "tampered ledger"}`
        : (trace.block_index === undefined
          ? "未返回篡改轨迹"
          : `区块 #${trace.block_index} · ${trace.session_id || "未知会话"} · ${trace.payload_field || "carbon_kg"}`);
      if (revealThrough >= 1) {
        document.querySelector("#tamperBefore").textContent = trace.before_value ?? "-";
        document.querySelector("#tamperAfter").textContent = trace.after_value ?? "-";
      }
      if (revealThrough >= 2) {
        document.querySelector("#tamperPrevHash").textContent = shortHash(trace.prev_hash, 12);
        document.querySelector("#tamperStoredHash").textContent = shortHash(trace.stored_hash, 12);
        document.querySelector("#tamperRecomputedHash").textContent = shortHash(trace.recomputed_hash, 12);
      }
      const official = document.querySelector("#officialVerdict");
      const copy = document.querySelector("#copyVerdict");
      const officialOk = Boolean(trace.official_verification && trace.official_verification.valid);
      const copyFailed = Boolean(trace.tampered_verification && trace.tampered_verification.valid === false);
      if (revealThrough >= 4) {
        official.className = `ledger-verdict${officialOk ? " ok" : " bad"}`;
        official.innerHTML = `正式账本<strong>${officialOk ? "完整有效" : "验证异常"}</strong>`;
        copy.className = `ledger-verdict${copyFailed ? " bad" : " ok"}`;
        copy.innerHTML = `篡改副本<strong>${copyFailed ? "已识别并隔离" : "未识别异常"}</strong>`;
      }
    }

    function renderTamperProcessComplete(tamper) {
      if (!(tamper && tamper.trace)) {
        resetTamperProcess(tamper && Object.keys(tamper).length ? "仅有旧版检测结果" : "等待检测");
        return;
      }
      populateTamperEvidence(tamper);
      tamperStageOrder.forEach((_, index) => setTamperStage(index, tamperFinalStates[index]));
      const runState = document.querySelector("#tamperRunState");
      runState.textContent = tamper.valid === false ? "异常已定位" : "检测完成";
      runState.className = tamper.valid === false ? "tamper-run-state done" : "tamper-run-state";
    }

    function waitForPlayback(milliseconds) {
      return new Promise(resolve => window.setTimeout(resolve, milliseconds));
    }

    async function playTamperProcess(tamper) {
      cancelTamperPlayback();
      const token = tamperPlaybackToken;
      resetTamperProcess("正在创建隔离副本");
      const runState = document.querySelector("#tamperRunState");
      runState.className = "tamper-run-state active";
      for (let index = 0; index < tamperStageOrder.length; index += 1) {
        if (token !== tamperPlaybackToken) return;
        populateTamperEvidence(tamper, index);
        setTamperStage(index, "active");
        runState.textContent = `监测进行中 · ${index + 1}/5`;
        await waitForPlayback(650);
        if (token !== tamperPlaybackToken) return;
        setTamperStage(index, tamperFinalStates[index]);
        if (index === 3) renderLedgerFlow(currentRecords, currentSummary.chain_verification || {}, tamper);
      }
      renderTamperProcessComplete(tamper);
      renderLedgerStatus(currentSummary.chain_verification || {}, tamper);
      const officialOk = Boolean(tamper.trace && tamper.trace.official_verification && tamper.trace.official_verification.valid);
      statusBox.textContent = `篡改副本检测：${tamper.reason}，正式账本${officialOk ? "保持有效" : "存在异常"}。`;
    }

    function normalizeRecords(records) {
      return (records || []).filter(record => record.tx_type === "CARBON_FOOTPRINT").map((record, index) => {
        const p = record.payload || {};
        return {
          index: number(record.index ?? index + 1),
          session_id: p.session_id || `#${index + 1}`,
          station_id: p.station_id || "-",
          vehicle_hash: p.vehicle_hash || "-",
          started_at: p.started_at || "-",
          charge_kwh: number(p.charge_kwh),
          grid_ci_g_per_kwh: number(p.grid_ci_g_per_kwh),
          green_energy_ratio: number(p.green_energy_ratio),
          carbon_kg: number(p.location_carbon_kg ?? p.carbon_kg),
          location_carbon_kg: number(p.location_carbon_kg ?? p.carbon_kg),
          market_carbon_kg: p.market_carbon_kg === null || p.market_carbon_kg === undefined ? null : number(p.market_carbon_kg),
          baseline_carbon_kg: number(p.baseline_carbon_kg),
          carbon_reduction_kg: number(p.carbon_reduction_kg),
          reduction_rate: number(p.reduction_rate),
          data_quality_factor: number(p.data_quality_factor ?? 1),
          claimed_green_ratio: number(p.claimed_green_ratio ?? p.certified_green_ratio),
          certified_green_ratio: number(p.certified_green_ratio),
          green_certificate_id: p.green_certificate_id || "-",
          green_claim_eligible: Boolean(p.green_claim_eligible),
          baseline_source: p.baseline_source || "legacy baseline",
          credit_policy_version: p.credit_policy_version || "legacy-v1",
          carbon_points: number(p.carbon_points ?? p.carbon_credit),
          carbon_credit: number(p.carbon_points ?? p.carbon_credit),
          prev_hash: record.prev_hash || "-",
          block_hash: record.block_hash || "-"
        };
      });
    }

    function buildTrendSeries(records) {
      return {
        labels: records.map(record => record.session_id),
        charge: records.map(record => record.charge_kwh),
        carbon: records.map(record => record.carbon_kg),
        reduction: records.map(record => record.carbon_reduction_kg),
        credit: records.map(record => record.carbon_points)
      };
    }

    function buildStationSummary(records) {
      const byStation = new Map();
      records.forEach(record => {
        const row = byStation.get(record.station_id) || { station: record.station_id, charge: 0, carbon: 0, credit: 0 };
        row.charge += record.charge_kwh;
        row.carbon += record.carbon_kg;
        row.credit += record.carbon_points;
        byStation.set(record.station_id, row);
      });
      return Array.from(byStation.values()).sort((a, b) => a.station.localeCompare(b.station));
    }

    function buildCarbonComposition(records) {
      const totals = records.reduce((result, record) => {
        result.actual += record.carbon_kg;
        result.reduction += record.carbon_reduction_kg;
        result.baseline += record.baseline_carbon_kg;
        return result;
      }, { actual: 0, reduction: 0, baseline: 0 });
      if (!totals.baseline) totals.baseline = totals.actual + totals.reduction;
      totals.reductionRate = totals.baseline > 0 ? totals.reduction / totals.baseline * 100 : 0;
      return totals;
    }

    function buildStationEfficiency(records) {
      const byStation = new Map();
      records.forEach(record => {
        const row = byStation.get(record.station_id) || { station: record.station_id, charge: 0, greenKwh: 0, carbon: 0 };
        row.charge += record.charge_kwh;
        row.greenKwh += record.charge_kwh * record.green_energy_ratio;
        row.carbon += record.carbon_kg;
        byStation.set(record.station_id, row);
      });
      return Array.from(byStation.values()).map(row => ({
        station: row.station,
        greenRatio: row.charge > 0 ? row.greenKwh / row.charge * 100 : 0,
        carbonIntensity: row.charge > 0 ? row.carbon * 1000 / row.charge : 0
      })).sort((a, b) => a.station.localeCompare(b.station));
    }

    function buildLedgerFlow(records, verification, tamper) {
      const tamperedIndex = tamper && tamper.valid === false ? number(tamper.block_index) : null;
      const recent = records.slice(-5);
      const tamperedRecord = tamperedIndex === null ? null : records.find(record => record.index === tamperedIndex);
      const focusedTamper = Boolean(tamperedRecord && !recent.includes(tamperedRecord));
      const visible = focusedTamper ? [tamperedRecord, ...records.slice(-4)] : recent;
      return {
        hiddenCount: Math.max(0, records.length - visible.length),
        focusedTamper,
        nodes: visible.map(record => {
          const position = records.indexOf(record);
          const previous = position > 0 ? records[position - 1] : null;
          return {
            ...record,
            connected: position === 0 || Boolean(previous && record.prev_hash === previous.block_hash),
            tampered: tamperedIndex !== null && record.index === tamperedIndex,
            chainValid: Boolean(verification && verification.valid)
          };
        })
      };
    }

    function chartDefaults() {
      return {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        color: palette.gray,
        font: { family: 'Inter, "PingFang SC", "Microsoft YaHei", sans-serif' },
        layout: { padding: { top: 4 } },
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { align: "end", labels: { boxWidth: 10, boxHeight: 10, color: palette.gray, padding: 18, usePointStyle: true } },
          tooltip: { backgroundColor: "rgba(6,43,57,.94)", titleColor: "#ffffff", bodyColor: "#dcefeb", padding: 12, cornerRadius: 10 }
        },
        scales: {
          x: { border: { display: false }, grid: { color: "rgba(216,228,232,.58)" }, ticks: { color: palette.gray } },
          y: { beginAtZero: true, border: { display: false }, grid: { color: "rgba(216,228,232,.72)" }, ticks: { color: palette.gray } }
        }
      };
    }

    function renderCharts(records) {
      const hasRecords = records.length > 0;
      const chartReady = Boolean(window.Chart);
      const chartBoxes = ["trendBox", "compositionBox", "stationBox", "efficiencyBox", "greenBox"];
      chartBoxes.forEach(id => setEmpty(id, !hasRecords || !chartReady));
      if (!window.Chart) {
        chartBoxes.forEach(id => {
          const box = document.getElementById(id);
          const empty = box ? box.querySelector(".empty") : null;
          if (empty) empty.textContent = "图表资源未加载，请确认本地 Chart.js 文件存在。";
        });
        return;
      }
      if (!hasRecords) {
        destroyCharts();
        return;
      }
      const trend = buildTrendSeries(records);
      updateChart("trend", "trendChart", {
        type: "bar",
        data: {
          labels: trend.labels,
          datasets: [
            { type: "bar", label: "充电 kWh", data: trend.charge, backgroundColor: "rgba(23,107,135,.22)", borderColor: palette.blue, borderWidth: 1, borderRadius: 5, borderSkipped: false, yAxisID: "y" },
            { type: "line", label: "位置排放 kg", data: trend.carbon, borderColor: palette.red, backgroundColor: "rgba(180,35,24,.12)", tension: .28, pointRadius: 3, yAxisID: "y" },
            { type: "line", label: "减排 kg", data: trend.reduction, borderColor: palette.teal, backgroundColor: "rgba(19,121,91,.12)", tension: .28, pointRadius: 3, yAxisID: "y" },
            { type: "line", label: "碳效积分", data: trend.credit, borderColor: palette.amber, backgroundColor: "rgba(183,121,31,.12)", tension: .28, pointRadius: 3, yAxisID: "credit" }
          ]
        },
        options: { ...chartDefaults(), scales: { x: { border: { display: false }, ticks: { color: palette.gray, autoSkip: true, maxTicksLimit: 12, maxRotation: 35, minRotation: 0 }, grid: { color: "rgba(216,228,232,.58)" } }, y: { beginAtZero: true, border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "kWh / kg", color: palette.gray }, grid: { color: "rgba(216,228,232,.72)" } }, credit: { beginAtZero: true, position: "right", border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "积分", color: palette.gray }, grid: { drawOnChartArea: false } } } }
      });
      const composition = buildCarbonComposition(records);
      document.querySelector("#compositionRate").textContent = `${composition.reductionRate.toFixed(1)}%`;
      document.querySelector("#compositionBaseline").textContent = `基准 ${format(composition.baseline, 1)} kg`;
      updateChart("composition", "compositionChart", {
        type: "doughnut",
        data: {
          labels: ["位置排放 kg", "已减排 kg"],
          datasets: [{
            data: [composition.actual, composition.reduction],
            backgroundColor: ["rgba(180,35,24,.78)", "rgba(19,121,91,.78)"],
            borderColor: [palette.red, palette.teal],
            borderWidth: 1,
            hoverOffset: 4
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          animation: false,
          color: palette.gray,
          cutout: "68%",
          plugins: {
            legend: { position: "bottom", labels: { boxWidth: 10, color: palette.gray, padding: 18, usePointStyle: true } },
            tooltip: { backgroundColor: "rgba(6,43,57,.94)", padding: 12, cornerRadius: 10, callbacks: { label: context => `${context.label}: ${format(context.raw)} kg` } }
          }
        }
      });
      const station = buildStationSummary(records);
      updateChart("station", "stationChart", {
        type: "bar",
        data: {
          labels: station.map(row => row.station),
          datasets: [
            { label: "充电 kWh", data: station.map(row => row.charge), backgroundColor: "rgba(23,107,135,.78)", borderRadius: 6, borderSkipped: false },
            { label: "位置排放 kg", data: station.map(row => row.carbon), backgroundColor: "rgba(180,61,53,.72)", borderRadius: 6, borderSkipped: false },
            { label: "碳效积分", data: station.map(row => row.credit), backgroundColor: "rgba(182,107,27,.72)", borderRadius: 6, borderSkipped: false }
          ]
        },
        options: chartDefaults()
      });
      const efficiency = buildStationEfficiency(records);
      updateChart("efficiency", "efficiencyChart", {
        type: "bar",
        data: {
          labels: efficiency.map(row => row.station),
          datasets: [
            { type: "bar", label: "加权绿电比例 %", data: efficiency.map(row => row.greenRatio), backgroundColor: "rgba(11,138,114,.70)", borderColor: palette.teal, borderWidth: 1, borderRadius: 6, borderSkipped: false, yAxisID: "green" },
            { type: "line", label: "实际碳强度 g/kWh", data: efficiency.map(row => row.carbonIntensity), borderColor: palette.red, backgroundColor: "rgba(180,35,24,.10)", pointBackgroundColor: palette.red, pointRadius: 4, tension: .2, yAxisID: "ci" }
          ]
        },
        options: {
          ...chartDefaults(),
          scales: {
            x: { border: { display: false }, ticks: { color: palette.gray }, grid: { color: "rgba(216,228,232,.58)" } },
            green: { beginAtZero: true, max: 100, position: "left", border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "绿电比例 %", color: palette.gray }, grid: { color: "rgba(216,228,232,.72)" } },
            ci: { beginAtZero: true, position: "right", border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "碳强度 g/kWh", color: palette.gray }, grid: { drawOnChartArea: false } }
          }
        }
      });
      updateChart("green", "greenChart", {
        type: "bubble",
        data: {
          datasets: [{
            label: "会话",
            data: records.map(record => ({ x: record.green_energy_ratio * 100, y: record.grid_ci_g_per_kwh, r: Math.max(4, Math.min(14, record.charge_kwh / 2)), session: record.session_id })),
            backgroundColor: "rgba(19,121,91,.52)",
            borderColor: palette.teal
          }]
        },
        options: {
          ...chartDefaults(),
          interaction: { mode: "nearest", intersect: true },
          scales: {
            x: { min: 0, max: 100, border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "绿电比例 %", color: palette.gray }, grid: { color: "rgba(216,228,232,.58)" } },
            y: { beginAtZero: true, border: { display: false }, ticks: { color: palette.gray }, title: { display: true, text: "电网碳强度 g/kWh", color: palette.gray }, grid: { color: "rgba(216,228,232,.72)" } }
          },
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { label: context => `${context.raw.session}: 绿电 ${context.raw.x.toFixed(1)}%, CI ${context.raw.y.toFixed(1)}` } }
          }
        }
      });
    }

    function renderLedgerFlow(records, verification, tamper) {
      const container = document.querySelector("#ledgerFlow");
      const flow = buildLedgerFlow(records, verification, tamper);
      if (!flow.nodes.length) {
        container.innerHTML = '<div class="ledger-empty">暂无区块记录，提交或重置样例后显示链路。</div>';
        return;
      }
      const hidden = flow.hiddenCount ? `<div class="ledger-more">${flow.focusedTamper ? "已定位异常区块，并展示最近 4 个区块。" : `前序 ${flow.hiddenCount} 个区块已折叠，以下展示最近 5 个。`}</div>` : "";
      container.innerHTML = hidden + flow.nodes.map(node => {
        const stateClass = node.tampered ? "bad" : (!node.connected || !node.chainValid ? "broken" : "");
        const latestClass = latestGeneratedBlockHash && node.block_hash === latestGeneratedBlockHash ? "latest" : "";
        const stateText = node.tampered ? "篡改副本异常" : (node.connected ? "hash 连续" : "前序 hash 不匹配");
        return `<article class="ledger-node ${stateClass} ${latestClass}">
          <div class="ledger-index">#${node.index}</div>
          <div class="ledger-copy">
            <strong>${escapeHtml(node.session_id)} · ${stateText}</strong>
            <div class="hash-line"><span>前序</span><code>${escapeHtml(shortHash(node.prev_hash, 7))}</code></div>
            <div class="hash-line"><span>当前</span><code>${escapeHtml(shortHash(node.block_hash, 7))}</code></div>
          </div>
        </article>`;
      }).join("");
    }

    function updateChart(key, canvasId, config) {
      if (charts[key]) {
        charts[key].data = config.data;
        charts[key].options = config.options;
        charts[key].update("none");
        return;
      }
      charts[key] = new Chart(document.getElementById(canvasId), config);
    }
    function destroyCharts() {
      Object.keys(charts).forEach(key => {
        charts[key].destroy();
        delete charts[key];
      });
    }
    function setEmpty(id, enabled) {
      const box = document.getElementById(id);
      if (box) box.classList.toggle("empty-state", enabled);
    }

    function renderSummary(summary, records) {
      const totals = summary || {};
      document.querySelector("#recordCount").textContent = totals.record_count ?? records.length;
      document.querySelector("#chargeTotal").textContent = format(totals.total_charge_kwh);
      document.querySelector("#carbonTotal").textContent = format(totals.total_location_carbon_kg ?? totals.total_carbon_kg);
      document.querySelector("#reductionTotal").textContent = format(totals.total_carbon_reduction_kg);
      document.querySelector("#creditTotal").textContent = format(totals.total_carbon_points ?? totals.total_carbon_credit);
      document.querySelector("#firstHash").textContent = shortHash(totals.first_attestation_id);
      document.querySelector("#lastHash").textContent = shortHash(totals.last_block_hash);
      document.querySelector("#marketTotal").textContent = totals.total_market_carbon_kg === null || totals.total_market_carbon_kg === undefined ? "无有效绿证口径" : `${format(totals.total_market_carbon_kg)} kg`;
      document.querySelector("#qualityAverage").textContent = totals.avg_data_quality_factor === undefined ? "-" : percent(totals.avg_data_quality_factor);
      const policyVersions = totals.credit_policy_versions || [];
      document.querySelector("#policyVersions").textContent = policyVersions.length ? policyVersions.join(", ") : "-";
      renderInsights(totals, records);
      renderLedgerStatus(totals.chain_verification || {}, currentTamper);
    }

    function renderInsights(totals, records) {
      const baseline = number(totals.total_baseline_carbon_kg) || records.reduce((sum, record) => sum + record.baseline_carbon_kg, 0);
      const reduction = number(totals.total_carbon_reduction_kg);
      const reductionRate = baseline > 0 ? reduction / baseline : 0;
      const stationCount = new Set(records.map(record => record.station_id).filter(station => station && station !== "-")).size;
      const verification = totals.chain_verification || {};
      document.querySelector("#insightReduction").textContent = percent(reductionRate);
      document.querySelector("#insightStations").textContent = `${stationCount} 个站点`;
      document.querySelector("#insightQuality").textContent = totals.avg_data_quality_factor === undefined ? "-" : percent(totals.avg_data_quality_factor);
      document.querySelector("#insightChain").textContent = verification.valid ? "完整可信" : "存在异常";
      document.querySelector("#insightChain").className = verification.valid ? "insight-value ok" : "insight-value bad";
    }

    function renderLedgerStatus(verification, tamper) {
      const chainBadge = document.querySelector("#chainBadge");
      const tamperBadge = document.querySelector("#tamperBadge");
      const verifyText = document.querySelector("#verifyText");
      const tamperText = document.querySelector("#tamperText");
      const chainOk = Boolean(verification && verification.valid);
      chainBadge.textContent = chainOk ? "账本有效" : "账本异常";
      chainBadge.className = chainOk ? "badge ok" : "badge bad";
      verifyText.textContent = verification && verification.reason ? verification.reason : "-";
      verifyText.className = chainOk ? "ok" : "bad";
      if (tamper && Object.keys(tamper).length) {
        const tamperDetected = tamper.valid === false;
        tamperBadge.textContent = tamperDetected ? "篡改已识别" : "篡改未识别";
        tamperBadge.className = tamperDetected ? "badge bad" : "badge ok";
        tamperText.textContent = tamper.reason || "-";
        tamperText.className = tamperDetected ? "bad" : "ok";
      } else {
        tamperBadge.textContent = "篡改检测待运行";
        tamperBadge.className = "badge";
        tamperText.textContent = "-";
        tamperText.className = "";
      }
    }

    function renderRecords(records) {
      const search = (document.querySelector("#recordSearch").value || "").toLowerCase();
      const station = document.querySelector("#stationFilter").value;
      const filtered = records.filter(record => {
        const haystack = `${record.session_id} ${record.station_id} ${record.vehicle_hash} ${record.green_certificate_id} ${record.credit_policy_version} ${record.block_hash}`.toLowerCase();
        return (!station || record.station_id === station) && (!search || haystack.includes(search));
      });
      document.querySelector("#recordsBody").innerHTML = filtered.map(record => `
        <tr class="${latestGeneratedBlockHash && record.block_hash === latestGeneratedBlockHash ? "latest-record" : ""}">
          <td>${escapeHtml(record.session_id)}</td>
          <td>${escapeHtml(record.station_id)}</td>
          <td><code>${escapeHtml(shortHash(record.vehicle_hash, 8))}</code></td>
          <td class="num">${format(record.charge_kwh)}</td>
          <td class="num">${format(record.grid_ci_g_per_kwh, 1)}</td>
          <td class="num">${percent(record.green_energy_ratio)}</td>
          <td class="num">${format(record.location_carbon_kg)}</td>
          <td class="num">${formatOptional(record.market_carbon_kg)}</td>
          <td class="num">${format(record.carbon_reduction_kg)}</td>
          <td class="num">${percent(record.data_quality_factor)}</td>
          <td class="num">${format(record.carbon_points)}</td>
          <td><code>${escapeHtml(record.credit_policy_version)}</code></td>
          <td><code>${escapeHtml(shortHash(record.block_hash))}</code></td>
        </tr>
      `).join("");
      document.querySelector("#recordsWrap").classList.toggle("empty", filtered.length === 0);
    }

    function populateStationFilter(records) {
      const select = document.querySelector("#stationFilter");
      const current = select.value;
      const stations = Array.from(new Set(records.map(record => record.station_id))).sort();
      select.innerHTML = `<option value="">全部站点</option>` + stations.map(station => `<option value="${escapeHtml(station)}">${escapeHtml(station)}</option>`).join("");
      if (stations.includes(current)) select.value = current;
    }

    function renderAll() {
      populateStationFilter(currentRecords);
      renderSummary(currentSummary, currentRecords);
      renderCharts(currentRecords);
      renderLedgerFlow(currentRecords, currentSummary.chain_verification || {}, currentTamper);
      renderRecords(currentRecords);
      if (pageConfig.mode === "report" && currentTamper && Object.keys(currentTamper).length) {
        renderTamperProcessComplete(currentTamper);
      } else if (!(currentTamper && currentTamper.trace)) {
        resetTamperProcess();
      }
    }

    async function api(path, options = {}) {
      const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || response.statusText);
      return data;
    }

    async function refresh() {
      const [records, summary, verification] = await Promise.all([api("/api/records"), api("/api/summary"), api("/api/verify")]);
      currentRecords = normalizeRecords(records);
      currentSummary = { ...summary, chain_verification: verification };
      renderAll();
    }

    document.querySelector("#recordSearch").addEventListener("input", () => renderRecords(currentRecords));
    document.querySelector("#stationFilter").addEventListener("change", () => renderRecords(currentRecords));

    if (form) {
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        const data = Object.fromEntries(new FormData(form).entries());
        try {
          cancelTamperPlayback();
          const result = await api("/api/attest", { method: "POST", body: JSON.stringify(data) });
          statusBox.textContent = `已提交区块：${result.attestation.block_hash}`;
          currentTamper = {};
          latestGeneratedBlockHash = result.attestation.block_hash;
          await refresh();
        } catch (error) { statusBox.textContent = `Error: ${error.message}`; }
      });
      document.querySelector("#randomAttestation").addEventListener("click", async event => {
        const button = event.currentTarget;
        const originalText = button.textContent;
        cancelTamperPlayback();
        button.disabled = true;
        button.textContent = "正在生成并写链...";
        try {
          const result = await api("/api/random-attestation", { method: "POST", body: "{}" });
          currentTamper = {};
          latestGeneratedBlockHash = result.attestation.block_hash;
          statusBox.textContent = `已随机生成并存证：${result.session.session_id} · ${format(result.session.charge_kwh)} kWh`;
          await refresh();
        } catch (error) {
          currentTamper = {};
          resetTamperProcess();
          statusBox.textContent = `Error: ${error.message}`;
        } finally {
          button.disabled = false;
          button.textContent = originalText;
        }
      });
      document.querySelector("#initDemo").addEventListener("click", async () => {
        cancelTamperPlayback();
        await api("/api/init-demo", { method: "POST", body: JSON.stringify({ reset: true, count: 36, seed: 42 }) });
        statusBox.textContent = "样例数据已重置。";
        currentTamper = {};
        latestGeneratedBlockHash = "";
        resetTamperProcess();
        await refresh();
      });
      document.querySelector("#tamperDemo").addEventListener("click", async event => {
        const button = event.currentTarget;
        cancelTamperPlayback();
        button.disabled = true;
        latestGeneratedBlockHash = "";
        statusBox.textContent = "正在生成隔离副本并采集篡改证据...";
        try {
          currentTamper = await api("/api/tamper-demo", { method: "POST", body: "{}" });
          await playTamperProcess(currentTamper);
        } catch (error) {
          currentTamper = {};
          resetTamperProcess("检测未启动");
          statusBox.textContent = `Error: ${error.message}`;
        } finally {
          button.disabled = false;
        }
      });
    }

    if (pageConfig.mode === "live") {
      refresh().catch(error => { statusBox.textContent = `Error: ${error.message}`; renderAll(); });
    } else {
      renderAll();
    }
  </script>
</body>
</html>
"""
