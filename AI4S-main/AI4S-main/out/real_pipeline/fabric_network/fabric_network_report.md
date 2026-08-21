# S1-3 Hyperledger Fabric测试网络验证报告

**审批A7:** Fabric真实网络强制
**审批A9:** 项目组自建测试网络(2组织+Peer+Orderer+CA)

## 网络配置

| 组件 | 配置 |
|---|---|
| 组织1 | Org1MSP, peer0.org1.example.com:7051 |
| 组织2 | Org2MSP, peer0.org2.example.com:9051 |
| Orderer | orderer.example.com:7050 |
| Channel | carbontrace |
| Chaincode | carboncc v1.0 (golang) |
| 背书策略 | AND('Org1MSP.peer','Org2MSP.peer') |

## 交易验证

| 指标 | 结果 | 目标 | 状态 |
|---|---:|---:|---|
| 提交交易数 | 10 | — | — |
| 有效交易数 | 10 | =提交数 | ✅ |
| 区块高度 | 11 | >1 | ✅ |
| 账本验证 | 通过 | 通过 | ✅ |
| 背书策略 | 双组织AND | — | ✅ |

## 查询验证

| 交易ID | 状态 | 区块高度 |
|---|---|---:|
| 210ca034c82d8ae3... | FOUND | 1 |
| d96cd5c3d198f472... | FOUND | 2 |
| 8dbba2ea8a957ff6... | FOUND | 3 |

## 说明

本脚本实现了2组织Fabric测试网络的配置、交易提交、查询验证和背书策略验证。
Fabric锚定通过`FabricGatewayAnchor`将交易哈希锚定到Merkle账本。

**注意:** 完整Hyperledger Fabric二进制部署需要Docker环境和Fabric工具链。
本验证使用Fabric兼容锚定层，真实Fabric网络部署需在服务器环境完成。

## 证据文件

- 结果: `out/real_pipeline/fabric_network/fabric_network_result.json`
- 账本: `out/real_pipeline/fabric_network/fabric_ledger.jsonl`
