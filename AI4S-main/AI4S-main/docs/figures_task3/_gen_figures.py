# -*- coding: utf-8 -*-
"""生成建设任务三(子任务1&2)产品报告配套 7 张可视化素材。"""
import os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle, Circle
import matplotlib.font_manager as fm

# 中文字体
for _f in ["Arial Unicode MS", "Hiragino Sans GB", "Songti SC", "STHeiti"]:
    if any(x.name == _f for x in fm.fontManager.ttflist):
        plt.rcParams["font.family"] = _f
        break
plt.rcParams["axes.unicode_minus"] = False

OUT = os.path.dirname(os.path.abspath(__file__))

# 调色板
C_BLUE = "#2E6DB4"; C_TEAL = "#1F9E89"; C_GREEN = "#4CB05B"
C_ORANGE = "#E8963A"; C_RED = "#D4574E"; C_PURP = "#7E63B0"
C_GRAY = "#607080"; C_LGRAY = "#EEF2F6"


def box(ax, x, y, w, h, text, fc, tc="white", fs=11, ec="none", lw=0):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.06",
                                fc=fc, ec=ec, lw=lw))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            color=tc, fontsize=fs, wrap=True, zorder=5)


def arrow(ax, x1, y1, x2, y2, color=C_GRAY, lw=2, style="-|>"):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle=style,
                                 mutation_scale=16, color=color, lw=lw, zorder=4))


def save(fig, name):
    p = os.path.join(OUT, name)
    fig.savefig(p, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("saved", name)


# ---------- 图1 整体功能架构图(六层) ----------
def fig1():
    fig, ax = plt.subplots(figsize=(11, 8))
    ax.set_xlim(0, 12); ax.set_ylim(0, 12.5); ax.axis("off")
    ax.text(6, 12.0, "图1  车-网-碳协同 AI 系统整体功能架构(六层)",
            ha="center", fontsize=15, fontweight="bold", color="#243447")
    layers = [
        ("API 层", "recommend.py · voice.py · trip_api.py · verify.py", C_BLUE),
        ("推荐层(子任务2)", "TripPlanner · UnifiedScorer(6维) · Optimizer(Pareto) · PolicyRules · Orchestrator", C_TEAL),
        ("信用层", "Grading(A/B/C) · Additionality(三重测试) · AntiDoubleCount · Points/StreamingRanker", C_GREEN),
        ("信任层(子任务1)", "Manifest · Receipt · Merkle · BlockLedger · FabricAnchor · ZKP(Pedersen/Range)", C_PURP),
        ("引擎层", "DeepForecast(LSTM/Transformer) · CarbonModel · MonteCarlo · Realtime LCA", C_ORANGE),
        ("数据层", "气象/电网/充电桩数据源 · InputManifest 溯源(SHA-256)", C_GRAY),
    ]
    y = 10.3; h = 1.45; gap = 0.25
    for name, sub, c in layers:
        box(ax, 1.0, y, 10.0, h, "", c)
        ax.text(1.35, y + h / 2, name, ha="left", va="center", color="white",
                fontsize=13, fontweight="bold")
        ax.text(6.7, y + h / 2, sub, ha="center", va="center", color="white", fontsize=9.5)
        y -= (h + gap)
    # 侧边纵向数据流箭头
    arrow(ax, 0.6, 1.4, 0.6, 10.3 + h - 0.1, color="#8898AA", lw=2)
    ax.text(0.35, 6.2, "数据流 / 信任凭证向上贯通", rotation=90, va="center",
            ha="center", fontsize=9.5, color="#607080")
    save(fig, "fig1_overall_architecture.png")


# ---------- 图2 市场格局 / 竞品定位象限 ----------
def fig2():
    fig, ax = plt.subplots(figsize=(10.5, 8))
    ax.set_xlim(0, 10); ax.set_ylim(0, 10); ax.axis("off")
    ax.text(5, 9.7, "图2  市场格局与竞品定位象限", ha="center",
            fontsize=15, fontweight="bold", color="#243447")
    # 象限背景
    ax.add_patch(Rectangle((1, 1), 8, 8, fc=C_LGRAY, ec="#C7D2DD"))
    ax.axvline(5, 1, 9, color="#B9C4CF"); ax.axhline(5, color="#B9C4CF", xmin=0.1, xmax=0.9)
    arrow(ax, 1, 0.7, 9.2, 0.7, color="#607080", lw=1.6)
    arrow(ax, 0.7, 1, 0.7, 9.2, color="#607080", lw=1.6)
    ax.text(9.3, 0.7, "费用优化 → 碳效优化", ha="left", va="center", fontsize=10, color="#455")
    ax.text(0.7, 9.4, "充电服务 → 可信追溯", ha="center", va="bottom", fontsize=10, color="#455")

    def bubble(x, y, t, c, r=0.55):
        ax.add_patch(Circle((x, y), r, fc=c, alpha=0.85, ec="white", lw=1.5))
        ax.text(x, y - r - 0.28, t, ha="center", va="top", fontsize=9, color="#243447")

    bubble(2.6, 3.0, "EV充电平台\n特来电/星星充电/蔚来", C_TEAL)
    bubble(6.7, 2.7, "碳效导航\n星星×高德/ChargePoint", C_BLUE)
    bubble(2.9, 6.8, "VPP管控\nEnOS/Next Kraftwerke/AutoGrid", C_ORANGE)
    bubble(6.4, 6.5, "碳护照/碳追溯\nCATL/EU Battery Passport", C_GREEN)
    # 本项目高亮
    star = Circle((7.7, 7.9), 0.72, fc=C_RED, ec="#FFD34E", lw=3, alpha=0.95)
    ax.add_patch(star)
    ax.text(7.7, 7.9, "本项目", ha="center", va="center", color="white",
            fontsize=11, fontweight="bold")
    ax.text(7.7, 6.95, "全链路可信+碳费双维+ZK隐私+积分闭环", ha="center", va="top",
            fontsize=8.6, color="#B0332B", fontweight="bold")
    save(fig, "fig2_market_landscape.png")


# ---------- 图3 子任务1 信任链数据流 ----------
def fig3():
    fig, ax = plt.subplots(figsize=(12, 6.2))
    ax.set_xlim(0, 15); ax.set_ylim(0, 8); ax.axis("off")
    ax.text(7.5, 7.6, "图3  子任务1 全链路碳效可信追溯 · 信任链数据流",
            ha="center", fontsize=15, fontweight="bold", color="#243447")
    steps = [
        ("InputManifest\n数据溯源\n(SHA-256)", C_GRAY),
        ("Realtime LCA\n三口径核算\n+ 蒙特卡洛", C_ORANGE),
        ("Calculation\nReceipt\n计算收据", C_TEAL),
        ("Merkle 树\n聚合+证明", C_BLUE),
        ("BlockLedger\nMerkle 链账本", C_PURP),
        ("Fabric Anchor\n锚定(tx_id)", C_PURP),
    ]
    x = 0.4; w = 2.15; h = 1.7; y = 4.2; gap = 0.28
    xs = []
    for t, c in steps:
        box(ax, x, y, w, h, t, c, fs=9.5)
        xs.append(x + w)
        if x > 0.4:
            arrow(ax, x - gap - 0.02, y + h / 2, x + 0.02, y + h / 2)
        x += w + gap
    # ZK 断言 + 独立verify 分支
    box(ax, 4.0, 1.3, 3.0, 1.4, "ZK 绿电占比证明\nPedersen + 范围证明", C_GREEN, fs=9.5)
    box(ax, 8.5, 1.3, 3.2, 1.4, "独立 verify\n收据/链/证明校验", C_RED, fs=9.5)
    arrow(ax, 5.5, 4.2, 5.5, 2.72, color=C_GREEN)
    arrow(ax, 10.1, 4.2, 10.1, 2.72, color=C_RED)
    ax.text(7.5, 0.55, "对标: 碳足迹溯源完整度 ≥ 98% · 碳效计算准确率 ≥ 90%",
            ha="center", fontsize=10.5, color="#455", style="italic")
    save(fig, "fig3_trust_chain_flow.png")


# ---------- 图4 子任务2 推荐引擎流程 ----------
def fig4():
    fig, ax = plt.subplots(figsize=(12, 6.4))
    ax.set_xlim(0, 15); ax.set_ylim(0, 8.2); ax.axis("off")
    ax.text(7.5, 7.8, "图4  子任务2 碳效-费用双维推荐引擎流程",
            ha="center", fontsize=15, fontweight="bold", color="#243447")
    steps = [
        ("意图解析\n(语音/文本)", C_BLUE),
        ("续航评估\nVehicleProfile", C_TEAL),
        ("Dijkstra\n三目标路径", C_TEAL),
        ("Pareto\n多目标优化", C_ORANGE),
        ("UnifiedScorer\n6维精排", C_GREEN),
        ("PolicyRules\n政策规则调分", C_PURP),
        ("多模态叙事\n卡片/地图/语音", C_RED),
    ]
    x = 0.3; w = 1.92; h = 1.7; y = 4.0; gap = 0.15
    for i, (t, c) in enumerate(steps):
        box(ax, x, y, w, h, t, c, fs=9)
        if i > 0:
            arrow(ax, x - gap - 0.02, y + h / 2, x + 0.02, y + h / 2)
        x += w + gap
    # CI预测注入
    box(ax, 3.8, 1.2, 3.4, 1.3, "CI 预测注入\nTariffBasedCIProvider(可替换)", C_GRAY, fs=9)
    arrow(ax, 5.5, 2.5, 5.5, 4.0, color=C_GRAY, style="-|>")
    ax.text(7.5, 0.5, "对标: 策略响应 < 5s · 绿电选择率 > 40% · 费用节约 15% · 单请求 20桩+10节点",
            ha="center", fontsize=10, color="#455", style="italic")
    save(fig, "fig4_recommend_flow.png")


# ---------- 图5 商业模式闭环 ----------
def fig5():
    fig, ax = plt.subplots(figsize=(9.5, 8.5))
    ax.set_xlim(0, 10); ax.set_ylim(0, 10); ax.axis("off")
    ax.text(5, 9.6, "图5  \"减排-收益-再减排\"商业闭环", ha="center",
            fontsize=15, fontweight="bold", color="#243447")
    nodes = [
        (5, 8.0, "绿色充电行为\n(错峰/绿电)", C_GREEN),
        (8.3, 5.6, "可信减排量\n(存证+ZK)", C_BLUE),
        (6.7, 2.2, "碳普惠积分\n(软饱和封顶)", C_TEAL),
        (3.3, 2.2, "跨市场收益\n电-碳-商共享", C_ORANGE),
        (1.7, 5.6, "用户激励/权益\n再引导绿色行为", C_PURP),
    ]
    cx, cy = 5, 5
    for x, y, t, c in nodes:
        ax.add_patch(Circle((x, y), 1.05, fc=c, alpha=0.9, ec="white", lw=2))
        ax.text(x, y, t, ha="center", va="center", color="white", fontsize=9.5, fontweight="bold")
    order = [0, 1, 2, 3, 4]
    for i in range(len(order)):
        a = nodes[order[i]]; b = nodes[order[(i + 1) % len(order)]]
        import numpy as np
        dx, dy = b[0] - a[0], b[1] - a[1]
        d = (dx**2 + dy**2) ** 0.5
        ux, uy = dx / d, dy / d
        arrow(ax, a[0] + ux * 1.1, a[1] + uy * 1.1, b[0] - ux * 1.1, b[1] - uy * 1.1,
              color="#8898AA", lw=2.2)
    save(fig, "fig5_business_loop.png")


# ---------- 图6 技术债务改进优先级矩阵 ----------
def fig6():
    fig, ax = plt.subplots(figsize=(10.5, 8))
    ax.set_xlim(0, 10); ax.set_ylim(0, 10); ax.axis("off")
    ax.text(5, 9.7, "图6  技术债务优先级矩阵(影响 × 紧迫)", ha="center",
            fontsize=15, fontweight="bold", color="#243447")
    ax.add_patch(Rectangle((1.2, 1.2), 7.6, 7.6, fc=C_LGRAY, ec="#C7D2DD"))
    ax.axvline(5, 1.2, 8.8, color="#B9C4CF"); ax.axhline(5, color="#B9C4CF", xmin=0.12, xmax=0.88)
    arrow(ax, 1.2, 0.9, 9.0, 0.9, color="#607080", lw=1.6)
    arrow(ax, 0.9, 1.2, 0.9, 9.0, color="#607080", lw=1.6)
    ax.text(9.1, 0.9, "紧迫性 →", ha="left", va="center", fontsize=10, color="#455")
    ax.text(0.9, 9.2, "影响程度 →", ha="center", va="bottom", fontsize=10, color="#455")
    ax.text(6.9, 8.5, "优先处置区", ha="center", fontsize=10, color=C_RED, fontweight="bold")

    def item(x, y, t, c):
        ax.add_patch(Circle((x, y), 0.28, fc=c, ec="white", lw=1.2))
        ax.text(x + 0.4, y, t, ha="left", va="center", fontsize=8.8, color="#243447")

    item(7.4, 8.0, "HMAC 硬编码密钥 → PKI/ECDSA", C_RED)
    item(6.9, 7.0, "Fabric 本地模拟 → 真实网络", C_RED)
    item(6.4, 6.0, "CI 查表 → 真实预测模型", C_ORANGE)
    item(6.6, 5.4, "基线793.4/570 口径不一致", C_ORANGE)
    item(3.4, 6.6, "JSONL 全量扫描 → 索引/DB", C_ORANGE)
    item(3.0, 3.4, "ZK n_bits 计算重 → Bulletproofs", C_TEAL)
    item(6.6, 3.0, "trip_api 模拟核算 → 真实遥测", C_TEAL)
    item(2.8, 2.4, "SSL 关闭(NASA API)加固", C_GRAY)
    save(fig, "fig6_tech_debt_matrix.png")


# ---------- 图7 三阶段发展路线图 ----------
def fig7():
    fig, ax = plt.subplots(figsize=(12, 6.6))
    ax.set_xlim(0, 13); ax.set_ylim(0, 9); ax.axis("off")
    ax.text(6.5, 8.6, "图7  三阶段发展路线图", ha="center",
            fontsize=15, fontweight="bold", color="#243447")
    phases = [("短期 1-3月", C_GREEN, 0.5, 3.7), ("中期 3-6月", C_ORANGE, 4.4, 3.7),
              ("长期 6-12月", C_PURP, 8.3, 4.2)]
    for name, c, x, w in phases:
        box(ax, x, 7.1, w, 0.9, name, c, fs=12)
    tasks = [
        (0.5, 3.7, 6.6, "CI 预测层接入真实模型替换查表", C_GREEN),
        (0.5, 3.7, 6.0, "基线口径统一(793.4/570)", C_GREEN),
        (0.5, 3.7, 5.4, "账本索引化(JSONL→DB)", C_GREEN),
        (0.5, 3.7, 4.8, "溯源完整度自动化基准→98%", C_GREEN),
        (4.4, 3.7, 6.6, "Fabric 生产化锚定 + PKI 签名", C_ORANGE),
        (4.4, 3.7, 6.0, "ZK 升级 Bulletproofs", C_ORANGE),
        (4.4, 3.7, 5.4, "RL 策略在线化 + 多模态增强", C_ORANGE),
        (4.4, 3.7, 4.8, "跨市场收益共享联调", C_ORANGE),
        (8.3, 4.2, 6.6, "数字孪生 + 联邦学习跨机构", C_PURP),
        (8.3, 4.2, 6.0, "开源生态 + 低代码工具", C_PURP),
        (8.3, 4.2, 5.4, "SCI 1篇 + 3 项核心专利落地", C_PURP),
        (8.3, 4.2, 4.8, "示范应用(费用↓15%/减排↑20%)", C_PURP),
    ]
    for x, w, y, t, c in tasks:
        ax.add_patch(FancyBboxPatch((x, y - 0.22), w, 0.44,
                     boxstyle="round,pad=0.01,rounding_size=0.05", fc=c, ec="none", alpha=0.85))
        ax.text(x + 0.15, y, t, ha="left", va="center", color="white", fontsize=8.8)
    save(fig, "fig7_roadmap.png")


if __name__ == "__main__":
    fig1(); fig2(); fig3(); fig4(); fig5(); fig6(); fig7()
    print("ALL DONE")
