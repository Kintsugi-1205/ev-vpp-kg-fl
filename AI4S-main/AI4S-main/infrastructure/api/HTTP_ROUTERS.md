# `api/` 与 `ev_charging/recsys/api/` 边界说明（C6）

> 项目存在两套 FastAPI 路由目录，职责严格区分，避免混淆。

## 职责分工

| 目录 | 角色 | 包含的 router | 服务入口 |
|---|---|---|---|
| **`api/`** | 碳积分 + 行程闭环 + 语音 IO 的**对外 HTTP 服务** | `carbon_api.py`（积分查询/兑换/记录）、`trip_api.py`（行程闭环：核算→存证→积分）、`tts_api.py`（edge-tts 语音合成）、`stt_api.py`（faster-whisper 语音识别） | `scripts/carbon_api_server.py`（端口 8080） |
| **`ev_charging/recsys/api/`** | 个性化推荐引擎的**内部 HTTP 接口** | `recommend.py`（推荐算法）、`chat.py`（agent 对话）、`profile_api.py`（用户画像）、`voice.py`（多模态） | 由 nanobot skill `ev-charging-recommend` 内部调用，或独立 FastAPI 服务 |

## 命名差异澄清

- 两者都叫 `api/` 是历史遗留：`api/` 是后期（V6）抽出对外服务的薄封装，`ev_charging/recsys/api/` 是 V7 推荐引擎自带的路由
- **物理重命名成本高**（涉及 nanobot skill 配置、部署脚本、外部文档），故本次仅做文档化边界澄清
- 未来若需统一，建议方向：
  - `api/` → `services/carbon_api/` 或 `api_carbon/`（碳积分/行程闭环/语音对外服务）
  - `ev_charging/recsys/api/` → `ev_charging/recsys/routers/`（推荐引擎内部 router）

## 设计原则

- `api/` 的 router 是**薄封装**：业务逻辑在 `carbon_trust/credit/points/points_service.py` 等服务层，HTTP 层只做 envelope 化（`ApiEnvelope.ok/error`）+ 请求校验
- `ev_charging/recsys/api/` 的 router 可以**直接调业务**（`ChargingOptimizer`、`UnifiedScorer`），因为它是推荐引擎的一部分

## 不应混用

- ❌ 不要在 `api/carbon_api.py` 直接调 `ChargingOptimizer`（应通过 `ev_charging/recsys/` 的服务层）
- ❌ 不要在 `ev_charging/recsys/api/recommend.py` 调 `PointsLedger`（应通过 `api/carbon_api.py` 或 carbon_trust 服务层）

## 详细调用关系

参见 [`STARTUP.md`](../STARTUP.md) 第 5 章「用户消息端到端调用链」与 [`CODE_STRUCTURE.md`](../CODE_STRUCTURE.md)。
