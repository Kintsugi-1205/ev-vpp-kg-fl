# S2-5 20桩10节点调度压测报告

**审批B14:** 本地测试（Mac M5 Pro）
**审批B15:** 严格阈值
**审批B16:** 完整字段清单
**审批B17:** 任务书口径≤5min

## 输入验证

| 类型 | 数量 | 字段数 | 完整性 |
|---|---:|---:|---|
| 充电桩 | 20 | 10 | ✅ |
| 电网节点 | 10 | 7 | ✅ |

## 性能结果

| 指标 | 结果 | 阈值 | 状态 |
|---|---:|---:|---|
| 并发请求 | 50 | ≥50 | ✅ |
| 平均延迟 | 127.048ms | — | — |
| P50延迟 | 128.365ms | — | — |
| P95延迟 | 179.080ms | ≤60000ms | ✅ |
| P99延迟 | 181.777ms | ≤180000ms | ✅ |
| 吞吐量 | 393.55 req/s | — | — |
| 错误数 | 0 | — | — |
| 错误率 | 0.0000% | <0.1% | ✅ |
| 总状态 | PASS | — | ✅ |

## 充电桩字段清单

id, status, power_kw, soc_pct, voltage_v, current_a, temperature_c, user_id, start_time, estimated_end

## 电网节点字段清单

id, load_mw, frequency_hz, voltage_kv, renewable_ratio_pct, carbon_intensity_gco2_kwh, timestamp
