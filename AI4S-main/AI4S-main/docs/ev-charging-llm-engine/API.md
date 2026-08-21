# EV充电策略引擎 - API文档

> REST API和WebSocket接口说明

---

## 一、API概览

### 1.1 基础信息

| 项目 | 说明 |
|------|------|
| Base URL | `https://api.ev-charging.example.com/v1` |
| 认证方式 | Bearer Token (JWT) |
| 数据格式 | JSON |
| 字符编码 | UTF-8 |

### 1.2 通用响应格式

```json
{
  "code": 0,
  "message": "success",
  "data": {},
  "timestamp": "2025-01-15T10:30:00Z",
  "request_id": "req_1234567890"
}
```

| 字段 | 类型 | 说明 |
|------|------|------|
| code | int | 状态码，0表示成功 |
| message | string | 状态描述 |
| data | any | 响应数据 |
| timestamp | string | 响应时间戳 (ISO 8601) |
| request_id | string | 请求ID，用于追踪 |

### 1.3 状态码

| 状态码 | 说明 |
|--------|------|
| 0 | 成功 |
| 1001 | 参数错误 |
| 1002 | 认证失败 |
| 1003 | 权限不足 |
| 1004 | 资源不存在 |
| 1005 | 服务限流 |
| 1006 | 服务内部错误 |
| 2001 | 用户不存在 |
| 2002 | 策略生成失败 |
| 2003 | LCA计算失败 |
| 2004 | 反馈提交失败 |

---

## 二、认证接口

### 2.1 用户注册

```http
POST /api/v1/auth/register
```

**请求体:**

```json
{
  "phone": "+8613800138000",
  "password": "hashed_password",
  "vehicle_info": {
    "model": "Tesla Model 3",
    "battery_capacity": 75,
    "max_charging_power": 11
  },
  "preferences": {
    "care_about_carbon": true,
    "price_sensitive": true,
    "often_in_rush": false
  }
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "user_id": "user_12345",
    "access_token": "eyJhbGc...",
    "refresh_token": "eyJhbGc...",
    "expires_in": 86400
  }
}
```

### 2.2 用户登录

```http
POST /api/v1/auth/login
```

**请求体:**

```json
{
  "phone": "+8613800138000",
  "password": "hashed_password"
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "user_id": "user_12345",
    "access_token": "eyJhbGc...",
    "refresh_token": "eyJhbGc...",
    "expires_in": 86400,
    "user_profile": {
      "segment": "carbon_conscious",
      "carbon_sensitivity": 0.8
    }
  }
}
```

### 2.3 刷新Token

```http
POST /api/v1/auth/refresh
```

**请求体:**

```json
{
  "refresh_token": "eyJhbGc..."
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "access_token": "eyJhbGc...",
    "expires_in": 86400
  }
}
```

---

## 三、用户画像接口

### 3.1 获取用户画像

```http
GET /api/v1/profile/{user_id}
```

**请求头:**

```
Authorization: Bearer {access_token}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "user_id": "user_12345",
    "static_features": {
      "vehicle_model": "Tesla Model 3",
      "battery_capacity": 75,
      "max_charging_power": 11,
      "home_charging": true,
      "work_charging": false
    },
    "dynamic_features": {
      "carbon_sensitivity": 0.8,
      "cost_sensitivity": 0.6,
      "time_sensitivity": 0.3,
      "convenience_sensitivity": 0.5,
      "v2g_willingness": 0.4
    },
    "behavioral_patterns": {
      "typical_charging_start": "19:00",
      "typical_charging_duration": 8,
      "typical_target_soc": 0.9,
      "charging_frequency": 5
    },
    "preference_weights": {
      "carbon": 0.45,
      "cost": 0.35,
      "time": 0.20
    },
    "metadata": {
      "segment": "carbon_conscious",
      "data_confidence": 0.7,
      "interaction_count": 42,
      "last_updated": "2025-01-15T10:00:00Z"
    }
  }
}
```

### 3.2 更新用户画像

```http
PUT /api/v1/profile/{user_id}
```

**请求体:**

```json
{
  "update_type": "incremental",
  "updates": {
    "vehicle_model": "Tesla Model Y",
    "battery_capacity": 81
  }
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "updated_fields": ["vehicle_model", "battery_capacity"],
    "last_updated": "2025-01-15T10:30:00Z"
  }
}
```

### 3.3 获取用户分群

```http
GET /api/v1/profile/{user_id}/segment
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "segment": "carbon_conscious",
    "confidence": 0.85,
    "segment_description": "用户重视碳减排，愿意为低碳延迟充电",
    "characteristics": {
      "high_carbon_sensitivity": true,
      "uses_green_energy": true,
      "carbon_inquiry_frequency": "high"
    }
  }
}
```

---

## 四、充电策略接口

### 4.1 生成充电策略

```http
POST /api/v1/charging/strategy
```

**请求头:**

```
Authorization: Bearer {access_token}
```

**请求体:**

```json
{
  "user_id": "user_12345",
  "current_soc": 0.3,
  "battery_capacity": 75,
  "target_soc": 0.9,
  "deadline": "20:00",
  "max_charging_power": 11,
  "region": "cn-east-shanghai",
  "user_input": "今晚8点前充满，尽量用绿色电",
  "preferences": {
    "carbon_priority": 0.7,
    "cost_priority": 0.2,
    "time_priority": 0.1
  },
  "constraints": {
    "min_soc": 0.2,
    "v2g_allowed": false,
    "flexible_deadline": true
  }
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "strategy_id": "strategy_abc123",
    "schedule": [
      {"time": "19:00", "power_kw": 11.0},
      {"time": "20:00", "power_kw": 11.0},
      {"time": "21:00", "power_kw": 5.5}
    ],
    "summary": {
      "start_time": "19:00",
      "end_time": "21:27",
      "duration_hours": 2.45,
      "total_energy_kwh": 45.0,
      "avg_power_kw": 11.0,
      "estimated_final_soc": 0.9
    },
    "environmental": {
      "estimated_carbon_kg": 12.5,
      "baseline_carbon_kg": 28.3,
      "carbon_reduction_kg": 15.8,
      "carbon_reduction_pct": 56,
      "green_ratio": 0.78,
      "avg_carbon_intensity": 278
    },
    "economic": {
      "estimated_cost": 18.5,
      "baseline_cost": 32.0,
      "cost_savings": 13.5,
      "avg_electricity_price": 0.41
    },
    "explanation": "已为您安排19:00-21:27充电，预计碳减排15.8kg (56%)，节省电费$13.5",
    "valid_until": "2025-01-15T20:00:00Z"
  }
}
```

### 4.2 获取策略详情

```http
GET /api/v1/charging/strategy/{strategy_id}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "strategy_id": "strategy_abc123",
    "status": "active",
    "user_id": "user_12345",
    "schedule": [...],
    "lca_result": {
      "total_carbon_kg": 12.5,
      "ci_95": [10.2, 14.8],
      "green_ratio": 0.78
    },
    "created_at": "2025-01-15T10:00:00Z",
    "updated_at": "2025-01-15T10:30:00Z"
  }
}
```

### 4.3 调整充电策略

```http
POST /api/v1/charging/strategy/{strategy_id}/adjust
```

**请求体:**

```json
{
  "adjustment_type": "time_shift",
  "new_start_time": "18:00",
  "reason": "想早点开始充电"
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "new_strategy_id": "strategy_def456",
    "original_strategy_id": "strategy_abc123",
    "adjustment_summary": {
      "time_shift_minutes": -60,
      "carbon_impact": "+2.3 kg",
      "cost_impact": "+$1.8"
    },
    "new_schedule": [...]
  }
}
```

### 4.4 取消充电策略

```http
DELETE /api/v1/charging/strategy/{strategy_id}
```

**响应:**

```json
{
  "code": 0,
  "message": "Strategy cancelled",
  "data": {
    "strategy_id": "strategy_abc123",
    "status": "cancelled",
    "cancelled_at": "2025-01-15T11:00:00Z"
  }
}
```

---

## 五、LCA评估接口

### 5.1 评估充电策略碳足迹

```http
POST /api/v1/lca/evaluate
```

**请求体:**

```json
{
  "strategy_id": "strategy_abc123",
  "region": "cn-east-shanghai",
  "evaluation_type": "full"
}
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "evaluation_id": "lca_eval_xyz789",
    "strategy_id": "strategy_abc123",
    "results": {
      "total_carbon_kg": 12.5,
      "ci_95": [10.2, 14.8],
      "carbon_components": {
        "grid_carbon_kg": 10.8,
        "manufacturing_amortized_kg": 1.5,
        "grid_loss_kg": 0.2
      },
      "carbon_intensity_trace": [
        {"time": "19:00", "ci_gco2_kwh": 250},
        {"time": "20:00", "ci_gco2_kwh": 280},
        {"time": "21:00", "ci_gco2_kwh": 320}
      ],
      "green_ratio": 0.78,
      "grid_loss_avg": 0.05,
      "baseline_comparison": {
        "baseline_carbon_kg": 28.3,
        "reduction_kg": 15.8,
        "reduction_pct": 56
      },
      "uncertainty": {
        "mc_samples": 1000,
        "confidence_level": 0.95
      }
    },
    "data_provenance": {
      "input_manifest_hash": "abc123...",
      "calculation_receipt": {
        "parameters_snapshot": {...},
        "intermediate_checkpoints": [...]
      }
    }
  }
}
```

---

## 六、反馈接口

### 6.1 提交满意度反馈

```http
POST /api/v1/feedback/satisfaction
```

**请求体:**

```json
{
  "user_id": "user_12345",
  "strategy_id": "strategy_abc123",
  "session_id": "session_xyz789",
  "rating": 4.5,
  "aspect_ratings": {
    "time_accuracy": 5,
    "carbon_reduction": 4,
    "cost_savings": 4
  },
  "text_review": "整体不错，但充电时间比预期稍晚",
  "would_recommend": true
}
```

**响应:**

```json
{
  "code": 0,
  "message": "Feedback received",
  "data": {
    "feedback_id": "feedback_12345",
    "processed": true,
    "profile_updates": {
      "carbon_sensitivity_delta": 0.0,
      "cost_sensitivity_delta": 0.0,
      "time_sensitivity_delta": 0.05
    }
  }
}
```

### 6.2 提交调整反馈

```http
POST /api/v1/feedback/adjustment
```

**请求体:**

```json
{
  "user_id": "user_12345",
  "original_strategy_id": "strategy_abc123",
  "adjusted_strategy_id": "strategy_def456",
  "adjustment_type": "time_shift",
  "adjustment_reason": "想早点开始充电",
  "user_initiated": true
}
```

**响应:**

```json
{
  "code": 0,
  "message": "Adjustment feedback recorded",
  "data": {
    "feedback_id": "feedback_12346",
    "adjustment_analysis": {
      "time_shift_minutes": -60,
      "carbon_impact": "+2.3 kg",
      "cost_impact": "+$1.8",
      "inferred_preference": "用户偏好更早的充电时间"
    }
  }
}
```

### 6.3 获取反馈历史

```http
GET /api/v1/feedback/{user_id}?limit=10&offset=0
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "total": 42,
    "feedbacks": [
      {
        "feedback_id": "feedback_12345",
        "type": "satisfaction_rating",
        "value": 4.5,
        "created_at": "2025-01-15T10:30:00Z",
        "strategy_id": "strategy_abc123"
      }
    ]
  }
}
```

---

## 七、数据接口

### 7.1 获取碳强度数据

```http
GET /api/v1/data/carbon-intensity?region=cn-east-shanghai&date=2025-01-15
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "region": "cn-east-shanghai",
    "date": "2025-01-15",
    "data_source": "electricitymap",
    "resolution": "5min",
    "values": [
      {"time": "00:00", "carbon_intensity": 350},
      {"time": "00:05", "carbon_intensity": 345},
      {"time": "00:10", "carbon_intensity": 340}
    ],
    "statistics": {
      "min": 250,
      "max": 680,
      "avg": 420,
      "std": 85
    }
  }
}
```

### 7.2 获取电价数据

```http
GET /api/v1/data/electricity-price?region=cn-east-shanghai&date=2025-01-15
```

**响应:**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "region": "cn-east-shanghai",
    "date": "2025-01-15",
    "price_type": "TOU",
    "values": [
      {"time": "00:00", "price": 0.35},
      {"time": "08:00", "price": 0.85},
      {"time": "23:00", "price": 0.35}
    ],
    "periods": [
      {"name": "valley", "start": "23:00", "end": "07:00", "price": 0.35},
      {"name": "peak", "start": "08:00", "end": "11:00", "price": 0.85}
    ]
  }
}
```

---

## 八、WebSocket接口

### 8.1 连接

```
wss://api.ev-charging.example.com/ws/charging?token={access_token}
```

### 8.2 消息格式

**客户端发送:**

```json
{
  "type": "user_message",
  "content": "把充电时间提前一点"
}
```

**服务端响应:**

```json
{
  "type": "assistant_response",
  "content": "好的，我可以把充电时间从19:00提前到18:00。这样会增加碳排放约2kg，您确认吗？",
  "suggested_actions": [
    {
      "type": "confirm_adjustment",
      "label": "确认调整",
      "data": {"new_start_time": "18:00"}
    },
    {
      "type": "cancel",
      "label": "保持原计划",
      "data": {}
    }
  ]
}
```

### 8.3 消息类型

| 类型 | 方向 | 说明 |
|------|------|------|
| `user_message` | C→S | 用户消息 |
| `assistant_response` | S→C | 助手响应 |
| `strategy_update` | S→C | 策略更新 |
| `lca_update` | S→C | LCA计算更新 |
| `feedback_request` | S→C | 请求反馈 |
| `system_notification` | S→C | 系统通知 |
| `error` | S→C | 错误消息 |

### 8.4 对话示例

```javascript
const ws = new WebSocket('wss://api.ev-charging.example.com/ws/charging?token=xxx');

ws.onopen = () => {
  console.log('Connected');
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);

  switch(message.type) {
    case 'assistant_response':
      console.log('Assistant:', message.content);
      displaySuggestions(message.suggested_actions);
      break;
    case 'strategy_update':
      console.log('Strategy updated:', message.strategy);
      break;
    case 'feedback_request':
      showFeedbackModal(message.feedback_data);
      break;
  }
};

// 发送用户消息
function sendMessage(content) {
  ws.send(JSON.stringify({
    type: 'user_message',
    content: content
  }));
}

// 确认操作
function confirmAction(actionData) {
  ws.send(JSON.stringify({
    type: 'action_confirm',
    data: actionData
  }));
}
```

---

## 九、错误处理

### 9.1 错误响应格式

```json
{
  "code": 1006,
  "message": "Internal server error",
  "data": {
    "error_details": "Strategy generation failed: LCA calculation timeout",
    "request_id": "req_1234567890"
  },
  "timestamp": "2025-01-15T10:30:00Z"
}
```

### 9.2 常见错误

| 错误码 | HTTP状态 | 说明 | 处理建议 |
|--------|----------|------|----------|
| 1001 | 400 | 参数错误 | 检查请求参数格式 |
| 1002 | 401 | 认证失败 | 重新获取token |
| 1003 | 403 | 权限不足 | 检查用户权限 |
| 1004 | 404 | 资源不存在 | 确认资源ID正确 |
| 1005 | 429 | 服务限流 | 降低请求频率 |
| 1006 | 500 | 服务内部错误 | 稍后重试 |
| 2001 | 404 | 用户不存在 | 检查user_id |
| 2002 | 500 | 策略生成失败 | 稍后重试或联系支持 |
| 2003 | 500 | LCA计算失败 | 检查区域配置 |

---

## 十、限流规则

### 10.1 限流策略

| 接口类型 | 限制 |
|----------|------|
| 充电策略生成 | 30次/分钟/用户 |
| LCA评估 | 60次/分钟/用户 |
| 反馈提交 | 100次/分钟/用户 |
| 数据查询 | 300次/分钟/用户 |

### 10.2 限流响应头

```
X-RateLimit-Limit: 30
X-RateLimit-Remaining: 25
X-RateLimit-Reset: 1642234567
```

---

## 十一、SDK示例

### 11.1 Python SDK

```python
from ev_charging_sdk import ChargingEngineClient

# 初始化客户端
client = ChargingEngineClient(
    base_url="https://api.ev-charging.example.com/v1",
    api_key="your-api-key"
)

# 生成充电策略
strategy = client.generate_strategy(
    user_id="user_12345",
    current_soc=0.3,
    battery_capacity=75,
    target_soc=0.9,
    deadline="20:00",
    region="cn-east-shanghai",
    user_input="今晚8点前充满，尽量用绿色电"
)

print(strategy.explanation)
# 已为您安排19:00-21:27充电，预计碳减排15.8kg (56%)，节省电费$13.5

# 提交反馈
client.submit_feedback(
    user_id="user_12345",
    strategy_id=strategy.id,
    rating=4.5,
    text_review="整体不错"
)
```

### 11.2 JavaScript SDK

```javascript
import { ChargingEngineClient } from '@ev-charging/sdk';

// 初始化客户端
const client = new ChargingEngineClient({
  baseUrl: 'https://api.ev-charging.example.com/v1',
  apiKey: 'your-api-key'
});

// 生成充电策略
const strategy = await client.generateStrategy({
  userId: 'user_12345',
  currentSoc: 0.3,
  batteryCapacity: 75,
  targetSoc: 0.9,
  deadline: '20:00',
  region: 'cn-east-shanghai',
  userInput: '今晚8点前充满，尽量用绿色电'
});

console.log(strategy.explanation);

// 提交反馈
await client.submitFeedback({
  userId: 'user_12345',
  strategyId: strategy.id,
  rating: 4.5,
  textReview: '整体不错'
});
```

---

## 十二、Webhooks

### 12.1 Webhook配置

```http
POST /api/v1/webhooks
```

**请求体:**

```json
{
  "url": "https://your-server.com/webhooks",
  "events": ["strategy.completed", "lca.evaluated", "feedback.received"],
  "secret": "your-webhook-secret"
}
```

**响应:**

```json
{
  "code": 0,
  "message": "Webhook registered",
  "data": {
    "webhook_id": "webhook_12345",
    "events": ["strategy.completed", "lca.evaluated", "feedback.received"],
    "status": "active"
  }
}
```

### 12.2 Webhook事件

| 事件 | 触发时机 | payload |
|------|----------|---------|
| `strategy.completed` | 策略生成完成 | strategy对象 |
| `lca.evaluated` | LCA评估完成 | lca_result对象 |
| `feedback.received` | 收到用户反馈 | feedback对象 |
| `strategy.adjusted` | 策略被调整 | adjustment对象 |
| `strategy.cancelled` | 策略被取消 | cancellation对象 |

### 12.3 Webhook Payload示例

```json
{
  "event": "strategy.completed",
  "timestamp": "2025-01-15T10:30:00Z",
  "webhook_id": "webhook_12345",
  "data": {
    "strategy_id": "strategy_abc123",
    "user_id": "user_12345",
    "schedule": [...],
    "summary": {...}
  },
  "signature": "sha256=..."
}
```

---

## 十三、测试环境

### 13.1 Sandbox环境

- Base URL: `https://sandbox-api.ev-charging.example.com/v1`
- 测试Token: 有效期24小时
- 数据隔离: 测试数据不影响生产环境

### 13.2 测试账号

测试账号请在Sandbox环境中自助注册获取，或联系技术支持提供。

示例格式（非真实账号）:
```
Phone: +8613800000001
Password: [请使用注册时设置的密码]
```

### 13.3 Mock数据

测试环境提供完整的mock数据，包括:
- 虚拟用户画像
- 模拟碳强度数据
- 模拟电价数据
- 模拟LCA结果
