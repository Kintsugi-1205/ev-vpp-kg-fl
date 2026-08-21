# EV个性化充电策略引擎

> 基于大模型和强化学习的电动汽车动态充电策略生成引擎

[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11+-green)](https://www.python.org/)
[![SGLang](https://img.shields.io/badge/inference-SGLang-orange)](https://github.com/sgl-project/sglang)

---

## 项目概述

本项目构建了一个**基于大模型的电动汽车个性化充电策略引擎**，结合多模态交互接口（语音、车载HMI），为不同场景下的EV用户提供个性化低碳充电方案。

### 核心特性

- **多模态交互**: 支持语音、文本、触摸屏等多种交互方式
- **LCA碳足迹计算**: 全生命周期碳排放评估，确保充电策略的碳可信度
- **实时碳强度**: 集成ElectricityMap API，5分钟精度碳强度数据
- **V2G支持**: Vehicle-to-Grid双向充电，电网负荷调节
- **个性化策略**: 基于用户画像的自适应充电策略
- **反馈学习**: 用户反馈驱动的策略持续优化

---

## 系统架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           多模态交互层 (LLM)                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │  语音助手    │  │  车载HMI     │  │  移动APP     │  │  Web界面     │ │
│  │  (SGLang)    │  │  (触摸+语音) │  │  (文本/语音) │  │  (仪表盘)    │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘ │
└─────────┼──────────────────┼───────────────────┼───────────────────┼─────┘
          │                  │                  │                  │
          └──────────────────┴──────────────────┴──────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                        Agent编排层 (LangGraph)                           │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │ 意图理解Agent│  │ 交互Agent    │  │ 解释Agent    │  │ 协调Agent    │ │
│  │ (LLM-NLU)    │  │ (LLM-对话)   │  │ (LLM-XRL)    │  │ (LLM-Orch)   │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘ │
└─────────┼──────────────────┼───────────────────┼───────────────────┼─────┘
          │                  │                  │                  │
          └──────────────────┴──────────────────┴──────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                         核心决策层 (多Agent系统)                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │ 预测Agent    │  │ 调度Agent    │  │ 评估Agent    │  │ 监控Agent    │ │
│  │ (LLM+Transf) │  │ (RL/SAC)     │  │ (LCA引擎)    │  │ (规则+LLM)   │ │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘ │
└─────────┼──────────────────┼───────────────────┼───────────────────┼─────┘
          │                  │                  │                  │
          └──────────────────┴──────────────────┴──────────────────┘
                                   ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                          环境与数据层                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐ │
│  │ EV2Gym环境   │  │ 碳强度API    │  │ LCA计算引擎  │  │ 用户画像库   │ │
│  │ (训练/推理)  │  │ (Electricity │  │ (AI4S集成)   │  │ (偏好学习)   │ │
│  │              │  │  Map)        │  │              │  │              │ │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘ │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 快速开始

### 环境要求

- Python 3.11+
- CUDA 12.1+ (GPU推理)
- Docker (可选)

### 安装

```bash
# 克隆项目
git clone https://github.com/your-org/ev-charging-llm-engine.git
cd ev-charging-llm-engine

# 安装依赖
pip install -r requirements.txt

# 或使用poetry
poetry install
```

### 启动SGLang服务

```bash
# Docker方式
docker run --gpus all \
    --name sglang \
    -p 8000:8000 \
    -v ~/.cache/huggingface:/root/.cache/huggingface \
    lmsysorg/sglang:latest \
    --model-path Qwen/Qwen2.5-14B-Instruct \
    --host 0.0.0.0 \
    --port 8000 \
    --structured-output \
    --radix-cache
```

### 运行示例

```python
from ev_charging import ChargingEngine

# 初始化引擎
engine = ChargingEngine(
    sglang_endpoint="http://localhost:8000/v1",
    region="cn-east-shanghai"
)

# 处理用户请求
result = engine.process_request(
    user_input="今晚8点前充满，尽量用绿色电",
    current_soc=0.3,
    departure_time="20:00"
)

print(result.explanation)
# 输出: "已为您安排19:00-19:45充电，预计碳减排2.3kg，节省电费$1.2"
```

---

## 核心模块

### 1. 用户画像系统 (UserProfile)

详见 [USER_PROFILE.md](./USER_PROFILE.md)

用户画像系统捕获和建模用户的多维度特征，支持个性化策略生成。

```python
from ev_charging.profile import UserProfileManager

# 获取用户画像
profile = profile_manager.get_profile(user_id="user_123")

print(profile.summary())
# {
#     "carbon_sensitivity": 0.8,  # 高碳敏感
#     "cost_sensitivity": 0.4,   # 中等成本敏感
#     "preferred_charging_time": "19:00-07:00",
#     "v2g_willingness": 0.6,
#     ...
# }
```

### 2. 反馈信号系统 (FeedbackLoop)

详见 [FEEDBACK_SYSTEM.md](./FEEDBACK_SYSTEM.md)

收集和处理用户反馈，持续优化策略。

```python
from ev_charging.feedback import FeedbackCollector

# 收集用户反馈
feedback = FeedbackCollector.collect(
    user_id="user_123",
    strategy_id="strategy_456",
    feedback_type="satisfaction",  # satisfaction, adjustment, complaint
    content="充电时间太晚了",
    metadata={"rating": 3}
)

# 反馈自动触发策略优化
```

### 3. LCA碳足迹计算

集成AI4S的LCA引擎，提供全生命周期碳排放评估。

```python
from ev_charging.lca import LCAEvaluator

lca = LCAEvaluator(region="cn-east-shanghai")
result = lca.evaluate(strategy)

print({
    "total_carbon_kg": result.total_carbon_kg,
    "ci_low": result.ci_95[0],
    "ci_high": result.ci_95[1],
    "green_ratio": result.green_ratio
})
```

### 4. 策略生成引擎

基于RL和LLM的混合策略生成。

```python
from ev_charging.strategy import StrategyGenerator

generator = StrategyGenerator(
    rl_model_path="models/sac_charging.pt",
    llm_endpoint="http://localhost:8000/v1"
)

strategy = generator.generate(
    user_request=request,
    predictions=carbon_price_forecast
)
```

---

## 配置说明

### 模型配置

```yaml
# config/models.yaml
models:
  intent_understanding:
    name: Qwen-14B
    deployment: edge
    quantization: int4

  strategy_explanation:
    name: Llama-3-8B
    deployment: edge
    quantization: int4

  complex_reasoning:
    name: Qwen-32B
    deployment: cloud
    quantization: fp16
```

### 区域配置

```yaml
# config/regions.yaml
regions:
  cn-east-shanghai:
    carbon_api: electricitymap
    baseline_ci: 793.4
    timezone: Asia/Shanghai

  us-ca-caiso:
    carbon_api: caiso
    baseline_ci: 250.0
    timezone: America/Los_Angeles
```

---

## API文档

### REST API

```bash
# 充电策略请求
POST /api/v1/charging/strategy
Content-Type: application/json

{
    "user_id": "user_123",
    "current_soc": 0.3,
    "target_soc": 1.0,
    "deadline": "20:00",
    "user_input": "今晚8点前充满，尽量用绿色电"
}
```

### WebSocket API (实时对话)

```javascript
const ws = new WebSocket('wss://api.example.com/ws/charging');

ws.send(JSON.stringify({
    type: 'user_message',
    content: '把充电时间提前一点'
}));
```

---

## 开发指南

### 添加新的充电场景

1. 在 `config/scenarios.yaml` 定义场景参数
2. 更新 `SCENARIO_CONFIGS` 字典
3. 添加对应的测试用例

### 扩展用户画像特征

1. 在 `UserProfile` 模型添加新字段
2. 更新特征提取逻辑
3. 配置特征权重

### 集成新的碳强度数据源

1. 实现新的数据源类继承 `CarbonIntensitySource`
2. 在配置文件注册
3. 添加数据验证逻辑

---

## 测试

```bash
# 运行所有测试
pytest tests/

# 运行特定模块
pytest tests/test_profile.py
pytest tests/test_feedback.py
pytest tests/test_lca.py

# 生成覆盖率报告
pytest --cov=ev_charging tests/
```

---

## 部署

### Docker部署

```bash
# 构建镜像
docker build -t ev-charging-engine .

# 运行
docker run -d \
    --name ev-charging \
    -p 8000:8000 \
    -p 8001:8001 \
    --gpus all \
    -v ./data:/app/data \
    ev-charging-engine
```

### Kubernetes部署

```bash
kubectl apply -f k8s/
```

---

## 性能指标

| 指标 | 目标值 | 说明 |
|------|--------|------|
| TTFT (Time to First Token) | <100ms | 边缘端响应 |
| 端到端延迟 | <500ms | 完整策略生成 |
| 碳预测准确度 | >85% | 24小时预测 |
| 用户满意度 | >4.0/5.0 | 评分平均值 |

---

## 贡献指南

欢迎贡献！请查看 [CONTRIBUTING.md](./CONTRIBUTING.md) 了解详情。

---

## 许可证

MIT License - 详见 [LICENSE](../LICENSE)

---

## 致谢

- [AI4S](../README.md) - LCA碳足迹计算引擎
- [SGLang](https://github.com/sgl-project/sglang) - 高性能LLM推理引擎
- [ElectricityMap](https://www.electricitymaps.com/) - 碳强度数据
- [LangGraph](https://github.com/langchain-ai/langgraph) - Agent编排框架

---

## 联系方式

- 项目主页: [GitHub](https://github.com/your-org/ev-charging-llm-engine)
- 文档: [docs/](./)
- 问题反馈: [Issues](https://github.com/your-org/ev-charging-llm-engine/issues)
