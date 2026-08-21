# EV充电策略引擎 - 文档导航

## 核心文档

| 文档 | 描述 | 状态 |
|------|------|------|
| [README.md](./README.md) | 项目概述、快速开始、架构概览 | ✅ 完成 |
| [USER_PROFILE.md](./USER_PROFILE.md) | 用户画像系统设计 - 特征提取、分群、冷启动 | ✅ 完成 |
| [FEEDBACK_SYSTEM.md](./FEEDBACK_SYSTEM.md) | 反馈信号系统 - 采集、处理、学习闭环 | ✅ 完成 |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | 详细架构设计 - 分层架构、组件设计、部署 | ✅ 完成 |
| [API.md](./API.md) | API接口文档 - REST API、WebSocket、SDK | ✅ 完成 |

## 文档更新记录

| 日期 | 文档 | 更新内容 |
|------|------|----------|
| 2025-01-15 | 所有文档 | 初始版本创建 |
| 2025-01-15 | README.md | 添加SGLang部署说明、端云协同架构 |
| 2025-01-15 | USER_PROFILE.md | 完整用户画像系统设计 |
| 2025-01-15 | FEEDBACK_SYSTEM.md | 完整反馈信号系统设计 |
| 2025-01-15 | ARCHITECTURE.md | 添加LangGraph工作流、SGLang集成、监控设计 |
| 2025-01-15 | API.md | 添加REST API、WebSocket、Webhook文档 |

## 快速链接

### 用户画像系统
- [数据结构](./USER_PROFILE.md#二用户画像数据结构)
- [特征提取器](./USER_PROFILE.md#三特征提取器)
- [用户分群](./USER_PROFILE.md#四用户分群)
- [画像管理器](./USER_PROFILE.md#五画像管理器)
- [冷启动处理](./USER_PROFILE.md#七冷启动处理)
- [隐私合规](./USER_PROFILE.md#九隐私与合规)

### 反馈系统
- [反馈数据结构](./FEEDBACK_SYSTEM.md#二反馈数据结构)
- [反馈采集器](./FEEDBACK_SYSTEM.md#三反馈采集器)
- [反馈处理器](./FEEDBACK_SYSTEM.md#四反馈处理器)
- [反馈驱动学习](./FEEDBACK_SYSTEM.md#五反馈驱动的学习)
- [反馈闭环监控](./FEEDBACK_SYSTEM.md#六反馈闭环监控)
- [反馈UI设计](./FEEDBACK_SYSTEM.md#八反馈ui设计)

### 架构设计
- [分层架构](./ARCHITECTURE.md#一整体架构)
- [LangGraph编排](./ARCHITECTURE.md#二1-langgraph工作流编排)
- [SGLang集成](./ARCHITECTURE.md#二2-sglang集成)
- [碳强度预测](./ARCHITECTURE.md#二3-碳强度预测agent)
- [RL调度Agent](./ARCHITECTURE.md#二4-rl调度agent)
- [部署架构](./ARCHITECTURE.md#四部署架构)

### API接口
- [认证接口](./API.md#二认证接口)
- [用户画像接口](./API.md#三用户画像接口)
- [充电策略接口](./API.md#四充电策略接口)
- [LCA评估接口](./API.md#五lca评估接口)
- [反馈接口](./API.md#六反馈接口)
- [WebSocket接口](./API.md#八websocket接口)

## 技术栈

| 组件 | 技术选型 | 说明 |
|------|----------|------|
| **LLM推理** | SGLang | 高性能推理，支持结构化输出 |
| **Agent编排** | LangGraph | 工作流编排，支持循环和条件 |
| **RL算法** | Stable-Baselines3 | SAC/PPO算法 |
| **碳强度API** | ElectricityMap | 72小时预测，5分钟精度 |
| **LCA计算** | AI4S引擎 | 全生命周期碳排放评估 |
| **数据库** | PostgreSQL | 用户画像、反馈数据 |
| **缓存** | Redis | 会话、预测缓存 |
| **消息队列** | Kafka | 异步处理 |
| **监控** | Prometheus + Grafana | 指标收集和可视化 |

## 开发路线图

### 第一阶段 - 基础框架
- [x] 文档框架设计
- [ ] 项目结构搭建
- [ ] 基础数据模型定义
- [ ] 数据库schema设计

### 第二阶段 - 核心模块
- [ ] 用户画像模块实现
- [ ] 反馈系统实现
- [ ] LCA引擎集成
- [ ] ElectricityMap API集成

### 第三阶段 - AI能力
- [ ] SGLang集成部署
- [ ] LangGraph工作流实现
- [ ] RL环境搭建和训练
- [ ] 结构化输出实现

### 第四阶段 - API服务
- [ ] REST API开发
- [ ] WebSocket服务开发
- [ ] 认证授权系统
- [ ] 限流和安全

### 第五阶段 - 部署优化
- [ ] Docker容器化
- [ ] Kubernetes部署
- [ ] 监控告警配置
- [ ] 性能优化

## 参考资源

- [SGLang文档](https://docs.sglang.ai/)
- [LangGraph文档](https://langchain-ai.github.io/langgraph/)
- [Stable-Baselines3文档](https://stable-baselines3.readthedocs.io/)
- [ElectricityMap API](https://api.electricitymap.org/)
- [AI4S项目](../README.md)
