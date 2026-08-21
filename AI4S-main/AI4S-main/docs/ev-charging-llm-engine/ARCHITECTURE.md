# EV充电策略引擎 - 架构设计文档

> 详细的系统架构说明和技术实现细节

---

## 一、整体架构

### 1.1 分层架构图

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           表现层 (Presentation)                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │  语音助手    │  │  车载HMI     │  │  移动APP     │  │  Web仪表盘   │ │
│  │  (Phi-3)     │  │  (触摸+语音) │  │  (React Native)│ │  (Vue.js)   │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘ │
└─────────┼──────────────────┼───────────────────┼───────────────────┼─────┘
          │                  │                  │                  │
          └──────────────────┴───────────────────┴───────────────────┘
                                   ↓ WebSocket / gRPC
┌─────────────────────────────────────────────────────────────────────────┐
│                           API网关层 (API Gateway)                       │
│  ┌───────────────────────────────────────────────────────────────────┐ │
│  │  • 请求路由  • 认证授权  • 限流熔断  • 日志审计                    │ │
│  └───────────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                        业务编排层 (Orchestration)                        │
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │                    LangGraph工作流引擎                              │ │
│  │  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌────────────┐  │ │
│  │  │意图理解    │→│ 预测获取   │→│ 策略生成   │→│ LCA评估    │  │ │
│  │  └────────────┘  └────────────┘  └────────────┘  └────────────┘  │ │
│  │                                                                   │ │
│  │  ┌────────────┐  ┌────────────┐  ┌────────────┐                   │ │
│  │  │反馈收集    │→│ 画像更新   │→│ 策略解释   │→ 用户              │ │
│  │  └────────────┘  └────────────┘  └────────────┘                   │ │
│  └────────────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                         Agent服务层 (Multi-Agent)                        │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐│
│  │ NLU Agent    │  │ 预测Agent    │  │ 调度Agent    │  │ 解释Agent    ││
│  │ (LLM)        │  │ (LLM+TS)     │  │ (RL+SAC)     │  │ (LLM)        ││
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘│
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐│
│  │ LCA Agent    │  │ 监控Agent    │  │ 协调Agent    │  │ 画像Agent    ││
│  │ (LCA引擎)    │  │ (规则+LLM)   │  │ (LLM编排)    │  │ (画像管理)   ││
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘│
└─────────────────────────────────────────────────────────────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                        推理引擎层 (Inference)                           │
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │  ┌──────────────────────────────────────────────────────────────┐  │ │
│  │  │              SGLang推理引擎 (多模型支持)                       │  │ │
│  │  │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────┐          │  │ │
│  │  │  │ Qwen-14B│  │ Llama-8B│  │ Phi-3   │  │ DeepSeek│          │  │ │
│  │  │  │ (意图)  │  │ (解释)  │  │ (快速)  │  │ (推理)  │          │  │ │
│  │  │  └─────────┘  └─────────┘  └─────────┘  └─────────┘          │  │ │
│  │  └──────────────────────────────────────────────────────────────┘  │ │
│  │                                                                   │ │
│  │  ┌───────────────────────────────────────────────────────────────┐│ │
│  │  │  RL推理引擎 (ONNX/TensorRT)                                   ││ │
│  │  │  SAC策略模型 → 动作输出                                      ││ │
│  │  └───────────────────────────────────────────────────────────────┘│ │
│  └────────────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                         数据服务层 (Data Services)                       │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐│
│  │ Electricity  │  │ LCA计算引擎  │  │ 用户画像DB   │  │ 反馈信号DB   ││
│  │ Map API      │  │ (AI4S集成)   │  │ (PostgreSQL) │  │ (PostgreSQL) ││
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘│
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐│
│  │ Redis缓存    │  │ 消息队列     │  │ 时序数据库   │  │ 对象存储     ││
│  │ (用户会话)   │  │ (Kafka)      │  │ (InfluxDB)   │  │ (S3/MinIO)   ││
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘│
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 端云协同架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          边缘端 (车机/充电桩)                          │
│  ┌─────────────────────────────────────────────────────────────────────┐│
│  │  硬件: NVIDIA Jetson Orin / RTX 4060 / Orin NX                    ││
│  │  ┌─────────────────────────────────────────────────────────────────┐││
│  │  │  SGLang Edge (小模型)                                          │││
│  │  │  ┌────────────┐  ┌────────────┐  ┌────────────┐                │││
│  │  │  │ Phi-3-3.8B │  │ Qwen-1.8B │  │ Gemma-2-2B │  备份模型      │││
│  │  │  │ (主推理)   │  │ (紧急)     │  │ (备用)     │                │││
│  │  │  └────────────┘  └────────────┘  └────────────┘                │││
│  │  │  • TTFT: ~40ms (满足<100ms实时要求)                            │││
│  │  │  • 结构化输出支持                                              │││
│  │  │  • RadixAttention前缀缓存                                      │││
│  │  └─────────────────────────────────────────────────────────────────┘││
│  │  ┌─────────────────────────────────────────────────────────────────┐││
│  │  │  本地服务                                                      │││
│  │  │  • 意图理解                                                    │││
│  │  │  • 快速策略生成 (缓存命中)                                      │││
│  │  │  • 实时响应                                                    │││
│  │  │  • 离线模式支持                                                │││
│  │  └─────────────────────────────────────────────────────────────────┘││
│  └─────────────────────────────────────────────────────────────────────┘│
│                              ↕ 4G/5G (TLS加密)                           │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                          云端 (VPP服务器)                                │
│  ┌─────────────────────────────────────────────────────────────────────┐│
│  │  硬件: A100 80GB / H100 / 多卡集群                                  ││
│  │  ┌─────────────────────────────────────────────────────────────────┐││
│  │  │  SGLang Cloud (大模型)                                          │││
│  │  │  ┌────────────┐  ┌────────────┐  ┌────────────┐                │││
│  │  │  │ Qwen-32B   │  │ Llama-70B  │  │ DeepSeek-V3│                │││
│  │  │  │ (复杂推理) │  │ (深度分析) │  │ (优化计算) │                │││
│  │  │  └────────────┘  └────────────┘  └────────────┘                │││
│  │  │  • 高精度推理                                                  │││
│  │  │  • 批处理优化                                                  │││
│  │  │  • 多车协调                                                    │││
│  │  └─────────────────────────────────────────────────────────────────┘││
│  │  ┌─────────────────────────────────────────────────────────────────┐││
│  │  │  云端服务                                                      │││
│  │  │  • LCA全生命周期计算 (AI4S引擎)                                │││
│  │  │  • 复杂策略生成                                                │││
│  │  │  • 长期预测 (电价/碳强度)                                      │││
│  │  │  • RL策略训练                                                  │││
│  │  │  • 多车VPP调度                                                │││
│  │  └─────────────────────────────────────────────────────────────────┘││
│  └─────────────────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────────────┘

决策路由:
1. 简单对话 → 边缘SGLang (40ms响应)
2. 缓存命中 → 边缘SGLang (直接返回)
3. 复杂策略 → 云端SGLang + RL引擎 (500-1000ms)
4. 紧急场景 → 边缘最小模型 (Qwen-1.8B)
5. 离线模式 → 边缘规则引擎
```

---

## 二、核心组件设计

### 2.1 LangGraph工作流编排

```python
from langgraph.graph import StateGraph, END
from typing import TypedDict, Literal

class ChargingState(TypedDict):
    """充电策略生成状态"""
    user_id: str
    user_input: str
    context: Dict
    profile: Dict
    predictions: Dict
    strategy: Optional[Dict]
    lca_result: Optional[Dict]
    explanation: Optional[str]
    error: Optional[str]

class ChargingWorkflow:
    """充电策略生成工作流"""

    def __init__(self, sglang_endpoint: str):
        self.graph = StateGraph(ChargingState)
        self.endpoint = sglang_endpoint
        self._build_graph()

    def _build_graph(self):
        """构建工作流图"""
        # 添加节点
        self.graph.add_node("load_profile", self._load_profile)
        self.graph.add_node("parse_intent", self._parse_intent)
        self.graph.add_node("get_predictions", self._get_predictions)
        self.graph.add_node("generate_strategy", self._generate_strategy)
        self.graph.add_node("evaluate_lca", self._evaluate_lca)
        self.graph.add_node("explain_result", self._explain_result)
        self.graph.add_node("collect_feedback", self._collect_feedback)

        # 定义边
        self.graph.set_entry_point("load_profile")
        self.graph.add_edge("load_profile", "parse_intent")
        self.graph.add_edge("parse_intent", "get_predictions")
        self.graph.add_edge("get_predictions", "generate_strategy")

        # 条件边: 策略是否满足用户需求
        self.graph.add_conditional_edges(
            "generate_strategy",
            self._check_satisfaction,
            {
                "satisfied": "evaluate_lca",
                "retry": "generate_strategy"
            }
        )

        self.graph.add_edge("evaluate_lca", "explain_result")
        self.graph.add_edge("explain_result", "collect_feedback")
        self.graph.add_edge("collect_feedback", END)

        # 错误处理
        self.graph.add_conditional_edges(
            "*",
            self._check_error,
            {
                "error": "explain_result",
                "continue": ""
            }
        )

    async def _load_profile(self, state: ChargingState) -> ChargingState:
        """加载用户画像"""
        # 从数据库获取用户画像
        profile = await self.profile_manager.get_profile(state["user_id"])
        state["profile"] = profile.to_dict()
        return state

    async def _parse_intent(self, state: ChargingState) -> ChargingState:
        """解析用户意图"""
        # 使用SGLang结构化输出
        request = await self.nlu_agent.parse_intent(
            user_input=state["user_input"],
            context=state["context"]
        )
        state["request"] = request
        return state

    async def _get_predictions(self, state: ChargingState) -> ChargingState:
        """获取电价和碳强度预测"""
        predictions = await self.prediction_agent.predict(
            region=state["context"]["region"],
            horizon=24
        )
        state["predictions"] = predictions
        return state

    async def _generate_strategy(self, state: ChargingState) -> ChargingState:
        """生成充电策略"""
        # 边缘优先: 简单请求用边缘模型
        if self._is_simple_request(state):
            strategy = await self.edge_scheduler.generate(state)
        else:
            # 云端: 复杂请求
            strategy = await self.cloud_scheduler.generate(state)

        state["strategy"] = strategy
        return state

    async def _evaluate_lca(self, state: ChargingState) -> ChargingState:
        """评估LCA碳足迹"""
        lca_result = await self.lca_agent.evaluate(state["strategy"])
        state["lca_result"] = lca_result
        return state

    async def _explain_result(self, state: ChargingState) -> ChargingState:
        """解释策略结果"""
        explanation = await self.explainer.explain(
            strategy=state["strategy"],
            lca=state["lca_result"],
            user_segment=state["profile"]["metadata"]["segment"]
        )
        state["explanation"] = explanation
        return state

    async def _collect_feedback(self, state: ChargingState) -> ChargingState:
        """准备反馈收集"""
        # 记录会话信息用于后续反馈收集
        await self.feedback_collector.register_session(
            user_id=state["user_id"],
            strategy_id=state["strategy"]["id"],
            context=state
        )
        return state

    def _check_satisfaction(self, state: ChargingState) -> Literal["satisfied", "retry"]:
        """检查策略是否满足需求"""
        # 简单检查: 目标SOC是否达成
        if state["strategy"]["final_soc"] >= state["request"]["target_soc"]:
            return "satisfied"
        # 如果是第一次生成，给一次重试机会
        if state.get("retry_count", 0) == 0:
            state["retry_count"] = 1
            return "retry"
        return "satisfied"  # 即使不完全满足也继续，让用户决定

    def _check_error(self, state: ChargingState) -> Literal["error", "continue"]:
        """检查是否有错误"""
        if state.get("error"):
            return "error"
        return "continue"

    def _is_simple_request(self, state: ChargingState) -> bool:
        """判断是否为简单请求"""
        # 简单请求: 没有V2G、没有复杂时间约束
        request = state.get("request", {})
        return (
            not request.get("v2g_allowed", False) and
            request.get("flexibility", 0.5) > 0.3
        )

    async def run(self, user_id: str, user_input: str, context: Dict) -> Dict:
        """执行工作流"""
        workflow = self.graph.compile()
        result = await workflow.ainvoke({
            "user_id": user_id,
            "user_input": user_input,
            "context": context
        })
        return result
```

### 2.2 SGLang集成

```python
from openai import OpenAI
import json

class SGLangClient:
    """SGLang客户端封装"""

    def __init__(self, endpoint: str):
        self.client = OpenAI(
            base_url=endpoint,
            api_key="none"  # SGLang不需要API key
        )

    async def structured_generate(
        self,
        model: str,
        messages: List[Dict],
        schema: Dict,
        max_tokens: int = 2048
    ) -> Dict:
        """
        结构化生成

        Args:
            model: 模型名称
            messages: 对话历史
            schema: JSON Schema约束
            max_tokens: 最大token数

        Returns:
            符合schema的字典
        """
        response = self.client.chat.completions.create(
            model=model,
            messages=messages,
            response_format={
                "type": "json_object",
                "json_schema": schema
            },
            max_tokens=max_tokens,
            temperature=0.3  # 较低温度保证稳定性
        )

        return json.loads(response.choices[0].message.content)

    async def chat(
        self,
        model: str,
        messages: List[Dict],
        max_tokens: int = 1024,
        stream: bool = False
    ) -> str:
        """
        普通对话

        Args:
            model: 模型名称
            messages: 对话历史
            max_tokens: 最大token数
            stream: 是否流式输出

        Returns:
            生成的文本
        """
        if stream:
            # 流式输出
            stream_response = self.client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                stream=True
            )
            full_response = ""
            for chunk in stream_response:
                if chunk.choices[0].delta.content:
                    full_response += chunk.choices[0].delta.content
            return full_response
        else:
            response = self.client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens
            )
            return response.choices[0].message.content

# 使用示例
sglang = SGLangClient("http://localhost:8000/v1")

# 充电请求解析
charging_request = await sglang.structured_generate(
    model="Qwen-14B",
    messages=[{
        "role": "user",
        "content": "今晚8点前充满，尽量用绿色电"
    }],
    schema=CHARGING_REQUEST_SCHEMA
)

# 策略解释
explanation = await sglang.chat(
    model="Llama-3-8B",
    messages=[{
        "role": "system",
        "content": "你是一个充电策略助手"
    }, {
        "role": "user",
        "content": f"解释这个策略: {strategy}"
    }]
)
```

### 2.3 碳强度预测Agent

```python
import aiohttp
import pandas as pd
from datetime import datetime, timedelta

class CarbonIntensityPredictor:
    """碳强度预测Agent"""

    def __init__(self, em_api_key: str):
        self.em_api_key = em_api_key
        self.em_base_url = "https://api.electricitymap.org/v4"

    async def predict(
        self,
        region: str,
        horizon: int = 24
    ) -> pd.Series:
        """
        预测未来碳强度

        Args:
            region: 区域代码 (如 "cn-east-shanghai")
            horizon: 预测时长 (小时)

        Returns:
            碳强度时间序列 (gCO2/kWh)
        """
        # 1. 获取历史数据 (用于趋势分析)
        historical = await self._get_historical(region, days=7)

        # 2. 获取预测数据 (ElectricityMap 72h预测)
        forecast = await self._get_forecast(region, horizon)

        # 3. LLM分析趋势
        trend = await self._analyze_trend_with_llm(historical)

        # 4. 融合预测和趋势
        final_forecast = self._merge_forecast(forecast, trend)

        return final_forecast

    async def _get_historical(self, region: str, days: int) -> pd.Series:
        """获取历史碳强度数据"""
        async with aiohttp.ClientSession() as session:
            end = datetime.now()
            start = end - timedelta(days=days)

            url = f"{self.em_base_url}/carbon-intensity/past-range"
            params = {
                "zone": region,
                "start": start.isoformat(),
                "end": end.isoformat()
            }
            headers = {"auth-token": self.em_api_key}

            async with session.get(url, params=params, headers=headers) as resp:
                data = await resp.json()

                # 转换为pandas Series
                df = pd.DataFrame(data)
                df["datetime"] = pd.to_datetime(df["datetime"])
                df.set_index("datetime", inplace=True)
                return df["carbon_intensity"]

    async def _get_forecast(self, region: str, horizon: int) -> pd.Series:
        """获取预测碳强度数据"""
        async with aiohttp.ClientSession() as session:
            url = f"{self.em_base_url}/carbon-intensity/forecast"
            params = {"zone": region}
            headers = {"auth-token": self.em_api_key}

            async with session.get(url, params=params, headers=headers) as resp:
                data = await resp.json()

                # 取前horizon小时
                df = pd.DataFrame(data[:horizon])
                df["datetime"] = pd.to_datetime(df["datetime"])
                df.set_index("datetime", inplace=True)
                return df["carbon_intensity"]

    async def _analyze_trend_with_llm(self, historical: pd.Series) -> Dict:
        """使用LLM分析趋势"""
        # 统计特征
        stats = {
            "mean": float(historical.mean()),
            "std": float(historical.std()),
            "min": float(historical.min()),
            "max": float(historical.max()),
            "recent_trend": self._calc_recent_trend(historical)
        }

        # LLM分析
        prompt = f"""
        分析以下碳强度数据的趋势和模式:

        统计数据: {stats}

        请以JSON格式返回:
        {{
            "trend": "rising" | "falling" | "stable",
            "pattern": "daily" | "weekly" | "none",
            "confidence": 0.0-1.0,
            "explanation": "简要说明"
        }}
        """

        sglang = SGLangClient("http://localhost:8000/v1")
        analysis = await sglang.structured_generate(
            model="Qwen-14B",
            messages=[{"role": "user", "content": prompt}],
            schema=TREND_ANALYSIS_SCHEMA
        )

        return analysis

    def _calc_recent_trend(self, series: pd.Series) -> str:
        """计算近期趋势"""
        recent = series.tail(24)
        if len(recent) < 2:
            return "unknown"

        slope = (recent.iloc[-1] - recent.iloc[0]) / len(recent)
        if slope > 5:
            return "rising"
        elif slope < -5:
            return "falling"
        else:
            return "stable"

    def _merge_forecast(
        self,
        forecast: pd.Series,
        trend: Dict
    ) -> pd.Series:
        """融合预测和趋势分析"""
        # 根据趋势调整预测
        if trend["trend"] == "rising":
            # 上升趋势: 适当调高预测值
            adjustment = 1 + trend["confidence"] * 0.1
        elif trend["trend"] == "falling":
            # 下降趋势: 适当调低预测值
            adjustment = 1 - trend["confidence"] * 0.1
        else:
            adjustment = 1.0

        return forecast * adjustment
```

### 2.4 RL调度Agent

```python
import numpy as np
from stable_baselines3 import SAC
from sb3_contrib import MaskablePPO
import torch

class ChargingSchedulerAgent:
    """基于RL的充电调度Agent"""

    def __init__(self, model_path: str):
        # 加载训练好的模型
        self.model = SAC.load(model_path)
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def generate_strategy(
        self,
        state: Dict,
        predictions: Dict,
        profile: Dict
    ) -> Dict:
        """
        生成充电策略

        Args:
            state: 当前状态 {soc, time, ...}
            predictions: 预测数据 {carbon_intensity, electricity_price}
            profile: 用户画像 {preference_weights, ...}

        Returns:
            充电策略 {schedule: [{time, power}, ...], ...}
        """
        # 1. 构建RL状态向量
        rl_state = self._build_rl_state(state, predictions, profile)

        # 2. 模型推理
        action, _states = self.model.predict(
            rl_state,
            deterministic=True
        )

        # 3. 动作解码
        strategy = self._decode_action(action, state, predictions)

        return strategy

    def _build_rl_state(
        self,
        state: Dict,
        predictions: Dict,
        profile: Dict
    ) -> np.ndarray:
        """构建RL状态向量"""
        # 时间特征 (24小时编码)
        hour = state["time"].hour
        time_encoding = self._cyclical_encoding(hour, 24)

        # SOC
        soc = state["soc"]

        # 碳强度 (未来24小时)
        carbon_forecast = predictions["carbon_intensity"].values[:24]
        carbon_normalized = (carbon_forecast - 300) / 700  # 归一化到[0,1]

        # 电价 (未来24小时)
        price_forecast = predictions["electricity_price"].values[:24]
        price_normalized = (price_forecast - 0) / 0.5  # 归一化

        # 用户偏好权重
        preferences = [
            profile["preference_weights"]["carbon"],
            profile["preference_weights"]["cost"],
            profile["preference_weights"]["time"]
        ]

        # 拼接状态向量
        rl_state = np.concatenate([
            time_encoding,
            [soc],
            carbon_normalized,
            price_normalized,
            preferences
        ])

        return rl_state.astype(np.float32)

    def _cyclical_encoding(self, value: int, max_val: int) -> np.ndarray:
        """周期性编码 (sin/cos)"""
        angle = 2 * np.pi * value / max_val
        return np.array([np.sin(angle), np.cos(angle)])

    def _decode_action(
        self,
        action: np.ndarray,
        state: Dict,
        predictions: Dict
    ) -> Dict:
        """解码RL动作为充电策略"""
        # action: [start_hour, charging_duration, power_level, v2g_ratio]
        start_hour = int(np.round(action[0] * 24))
        duration = int(np.round(action[1] * 12)) + 1  # 1-12小时
        power_level = action[2] * state["max_power"]
        v2g_ratio = max(0, action[3])  # 只在允许时使用

        # 生成详细schedule
        schedule = []
        for h in range(start_hour, start_hour + duration):
            if h >= 24:
                break
            schedule.append({
                "time": f"{h:02d}:00",
                "power_kw": round(power_level, 2)
            })

        return {
            "schedule": schedule,
            "start_time": f"{start_hour:02d}:00",
            "duration_hours": duration,
            "avg_power_kw": round(power_level, 2),
            "v2g_ratio": round(v2g_ratio, 2),
            "estimated_final_soc": self._estimate_final_soc(
                state["soc"],
                duration,
                power_level,
                state["battery_capacity"]
            )
        }

    def _estimate_final_soc(
        self,
        initial_soc: float,
        duration: int,
        power: float,
        capacity: float
    ) -> float:
        """估算最终SOC"""
        energy_added = duration * power
        efficiency = 0.9  # 充电效率
        soc_increase = (energy_added * efficiency) / capacity
        return min(1.0, initial_soc + soc_increase)
```

---

## 三、数据流设计

### 3.1 充电策略生成数据流

```
用户输入 → 意图解析 → 画像加载 → 预测获取 → 策略生成 → LCA评估 → 结果解释
   ↓          ↓          ↓          ↓          ↓          ↓          ↓
 原始文本   结构化请求   用户特征   碳/价格   充电计划   碳足迹    自然语言
```

### 3.2 反馈学习数据流

```
用户行为 → 反馈采集 → 信号处理 → 画像更新 → 模型优化 → 策略改进
   ↓          ↓          ↓          ↓          ↓          ↓
 充电完成   显式/隐式   归一化    特征调整   权重更新   下次策略
 调整时间   行为记录     噪声过滤   偏好学习   奖励调整   效果提升
```

---

## 四、部署架构

### 4.1 容器化部署

```yaml
# docker-compose.yml
version: '3.8'

services:
  # SGLang推理服务
  sglang:
    image: lmsysorg/sglang:latest
    container_name: ev-charging-sglang
    ports:
      - "8000:8000"
    environment:
      - MODEL_PATH=/models/Qwen2.5-14B-Instruct
      - STRUCTURED_OUTPUT=true
      - RADIX_CACHE=true
    volumes:
      - ~/.cache/huggingface:/root/.cache/huggingface
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]

  # API服务
  api:
    build: ./api
    container_name: ev-charging-api
    ports:
      - "8080:8080"
    environment:
      - SGLANG_ENDPOINT=http://sglang:8000/v1
      - DATABASE_URL=postgresql://user:pass@postgres:5432/ev_charging
      - REDIS_URL=redis://redis:6379
    depends_on:
      - sglang
      - postgres
      - redis

  # PostgreSQL数据库
  postgres:
    image: postgres:16
    container_name: ev-charging-db
    ports:
      - "5432:5432"
    environment:
      - POSTGRES_DB=ev_charging
      - POSTGRES_USER=user
      - POSTGRES_PASSWORD=pass
    volumes:
      - postgres_data:/var/lib/postgresql/data

  # Redis缓存
  redis:
    image: redis:7-alpine
    container_name: ev-charging-redis
    ports:
      - "6379:6379"

  # Kafka消息队列
  kafka:
    image: confluentinc/cp-kafka:latest
    container_name: ev-charging-kafka
    ports:
      - "9092:9092"
    environment:
      - KAFKA_ZOOKEEPER_CONNECT=zookeeper:2181
      - KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://kafka:9092
    depends_on:
      - zookeeper

  zookeeper:
    image: confluentinc/cp-zookeeper:latest
    container_name: ev-charging-zookeeper
    ports:
      - "2181:2181"
    environment:
      - ZOOKEEPER_CLIENT_PORT=2181

volumes:
  postgres_data:
```

### 4.2 Kubernetes部署

```yaml
# k8s/deployment.yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: sglang-config
data:
  MODEL_PATH: /models/Qwen2.5-14B-Instruct
  STRUCTURED_OUTPUT: "true"
  RADIX_CACHE: "true"
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ev-charging-api
spec:
  replicas: 3
  selector:
    matchLabels:
      app: ev-charging-api
  template:
    metadata:
      labels:
        app: ev-charging-api
    spec:
      containers:
      - name: api
        image: ev-charging-api:latest
        ports:
        - containerPort: 8080
        env:
        - name: SGLANG_ENDPOINT
          value: "http://sglang-service:8000/v1"
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: db-secret
              key: url
        resources:
          requests:
            memory: "512Mi"
            cpu: "500m"
          limits:
            memory: "2Gi"
            cpu: "2000m"
        livenessProbe:
          httpGet:
            path: /health
            port: 8080
          initialDelaySeconds: 30
          periodSeconds: 10
        readinessProbe:
          httpGet:
            path: /ready
            port: 8080
          initialDelaySeconds: 10
          periodSeconds: 5
---
apiVersion: v1
kind: Service
metadata:
  name: ev-charging-api-service
spec:
  selector:
    app: ev-charging-api
  ports:
  - port: 80
    targetPort: 8080
  type: LoadBalancer
```

---

## 五、性能优化

### 5.1 缓存策略

```python
import redis
import json
from datetime import timedelta

class CacheManager:
    """缓存管理器"""

    def __init__(self, redis_url: str):
        self.redis = redis.from_url(redis_url)

    async def cache_prediction(
        self,
        region: str,
        prediction: Dict,
        ttl: int = 3600
    ):
        """缓存预测结果 (1小时)"""
        key = f"prediction:{region}"
        self.redis.setex(
            key,
            ttl,
            json.dumps(prediction)
        )

    async def get_cached_prediction(self, region: str) -> Optional[Dict]:
        """获取缓存的预测"""
        key = f"prediction:{region}"
        data = self.redis.get(key)
        if data:
            return json.loads(data)
        return None

    async def cache_strategy(
        self,
        user_id: str,
        strategy_id: str,
        strategy: Dict,
        ttl: int = 7200
    ):
        """缓存策略 (2小时)"""
        key = f"strategy:{user_id}:{strategy_id}"
        self.redis.setex(
            key,
            ttl,
            json.dumps(strategy)
        )

    async def cache_user_profile(
        self,
        user_id: str,
        profile: Dict,
        ttl: int = 3600
    ):
        """缓存用户画像 (1小时)"""
        key = f"profile:{user_id}"
        self.redis.setex(
            key,
            ttl,
            json.dumps(profile)
        )
```

### 5.2 批处理优化

```python
class BatchProcessor:
    """批处理优化器"""

    def __init__(self, batch_size: int = 32, timeout: float = 0.1):
        self.batch_size = batch_size
        self.timeout = timeout
        self.queue = []
        self.timer = None

    async def process(self, item: Dict) -> Dict:
        """批处理请求"""
        # 添加到队列
        future = asyncio.Future()
        self.queue.append((item, future))

        # 检查是否达到批处理条件
        if len(self.queue) >= self.batch_size:
            await self._flush()
        elif self.timer is None:
            # 设置超时触发
            self.timer = asyncio.create_task(
                self._timeout_flush()
            )

        return await future

    async def _timeout_flush(self):
        """超时刷新"""
        await asyncio.sleep(self.timeout)
        await self._flush()

    async def _flush(self):
        """刷新队列"""
        if not self.queue:
            return

        items, futures = zip(*self.queue)
        self.queue.clear()
        self.timer = None

        # 批量处理
        results = await self._batch_process(items)

        # 返回结果
        for future, result in zip(futures, results):
            future.set_result(result)

    async def _batch_process(self, items: List[Dict]) -> List[Dict]:
        """批量处理实现"""
        # 使用SGLang的批处理能力
        messages = [{"role": "user", "content": item["input"]} for item in items]

        response = self.client.chat.completions.create(
            model="Qwen-14B",
            messages=messages,  # 批量消息
            response_format={"type": "json_object", "json_schema": SCHEMA}
        )

        # 解析批量响应
        return [json.loads(choice.message.content) for choice in response.choices]
```

---

## 六、监控与可观测性

### 6.1 指标收集

```python
from prometheus_client import Counter, Histogram, Gauge

# 定义指标
strategy_requests = Counter(
    'ev_charging_strategy_requests_total',
    'Total strategy generation requests',
    ['user_segment', 'success']
)

strategy_latency = Histogram(
    'ev_charging_strategy_latency_seconds',
    'Strategy generation latency',
    ['user_segment']
)

user_satisfaction = Gauge(
    'ev_charging_user_satisfaction',
    'Current user satisfaction score',
    ['user_id']
)

carbon_reduction = Counter(
    'ev_charging_carbon_reduction_kg_total',
    'Total carbon dioxide reduction in kg',
    ['region']
)

# 使用示例
def track_strategy_request(segment: str, success: bool):
    strategy_requests.labels(
        user_segment=segment,
        success=str(success).lower()
    ).inc()

def track_strategy_latency(segment: str, latency: float):
    strategy_latency.labels(user_segment=segment).observe(latency)
```

### 6.2 日志结构

```python
import structlog

logger = structlog.get_logger()

# 记录策略生成
logger.info(
    "strategy_generated",
    user_id=user_id,
    strategy_id=strategy.id,
    segment=profile.segment,
    target_soc=request.target_soc,
    estimated_carbon=strategy.carbon_kg,
    estimated_cost=strategy.cost,
    processing_time_ms=latency * 1000
)

# 记录反馈
logger.info(
    "feedback_received",
    user_id=user_id,
    strategy_id=strategy_id,
    feedback_type=feedback.type,
    feedback_value=feedback.value,
    feedback_category=feedback.category
)
```

---

## 七、安全设计

### 7.1 认证授权

```python
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

security = HTTPBearer()

async def verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(security)
) -> Dict:
    """验证JWT token"""
    token = credentials.credentials

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired"
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token"
        )

async def check_permission(
    payload: Dict = Depends(verify_token),
    required_permission: str
):
    """检查权限"""
    user_permissions = payload.get("permissions", [])

    if required_permission not in user_permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions"
        )
```

### 7.2 数据加密

```python
from cryptography.fernet import Fernet

class DataEncryption:
    """数据加密"""

    def __init__(self, key: bytes):
        self.cipher = Fernet(key)

    def encrypt(self, data: str) -> str:
        """加密数据"""
        encrypted = self.cipher.encrypt(data.encode())
        return encrypted.decode()

    def decrypt(self, encrypted_data: str) -> str:
        """解密数据"""
        decrypted = self.cipher.decrypt(encrypted_data.encode())
        return decrypted.decode()

# 加密敏感字段
encryption = DataEncryption(ENCRYPTION_KEY)

user_profile["vehicle_identification_number"] = encryption.encrypt(
    sensitive_vin
)
```

---

## 八、扩展性设计

### 8.1 插件化架构

```python
from abc import ABC, abstractmethod

class StrategyPlugin(ABC):
    """策略插件基类"""

    @abstractmethod
    async def generate(
        self,
        request: ChargingRequest,
        context: Dict
    ) -> ChargingStrategy:
        """生成策略"""
        pass

    @abstractmethod
    def get_plugin_info(self) -> Dict:
        """获取插件信息"""
        pass

class PluginManager:
    """插件管理器"""

    def __init__(self):
        self.plugins: Dict[str, StrategyPlugin] = {}

    def register(self, name: str, plugin: StrategyPlugin):
        """注册插件"""
        self.plugins[name] = plugin

    async def execute_plugin(
        self,
        name: str,
        request: ChargingRequest,
        context: Dict
    ) -> ChargingStrategy:
        """执行插件"""
        plugin = self.plugins.get(name)
        if not plugin:
            raise ValueError(f"Plugin {name} not found")

        return await plugin.generate(request, context)

# 使用示例
plugin_manager = PluginManager()
plugin_manager.register("sac_strategy", SACStrategyPlugin())
plugin_manager.register("rule_based", RuleBasedStrategyPlugin())
```

### 8.2 区域扩展

```python
class RegionConfig:
    """区域配置"""

    def __init__(self, region_id: str, config: Dict):
        self.region_id = region_id
        self.carbon_api = config["carbon_api"]
        self.baseline_ci = config["baseline_ci"]
        self.timezone = config["timezone"]
        self.custom_rules = config.get("custom_rules", {})

class RegionManager:
    """区域管理器"""

    def __init__(self):
        self.regions: Dict[str, RegionConfig] = {}
        self._load_regions()

    def _load_regions(self):
        """加载区域配置"""
        # 从配置文件或数据库加载
        configs = load_region_configs()
        for region_id, config in configs.items():
            self.regions[region_id] = RegionConfig(region_id, config)

    def get_region(self, region_id: str) -> RegionConfig:
        """获取区域配置"""
        if region_id not in self.regions:
            raise ValueError(f"Unknown region: {region_id}")
        return self.regions[region_id]
```
