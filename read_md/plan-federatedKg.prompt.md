## Plan: 联邦图谱联合训练 (子任务2) 代码设计

基于任务书子任务2的要求以及现有的 `local_parser.py` 解析逻辑，后续代码设计的核心在于实现本地异构图的构建与训练、差分隐私与安全聚合机制，以及最终给强化学习提供状态向量的接口。

### Steps
1. **构建图数据定义与GNN模型**：新建 `kg_federated/local_gnn.py`。定义异构图结构（用户节点、时间节点，边为灵活性裕度），并使用 PyTorch Geometric 编写一个小型的 GNN（如GCN/GraphSAGE）将其表示压缩至 $16 \times 16$ 的权重张量。
2. **实现差分隐私与拉普拉斯噪声掩码**：在 `local_gnn.py` 中增加掩码函数，在本地模型训练完备后，向输出权重注入满足差分隐私的拉普拉斯噪声。
3. **编写云端安全聚合 (FedAvg) 逻辑**：新建 `kg_federated/server_aggregator.py`，接收 VPP 传来的加噪张量并执行联邦平均，下发全局知识图谱模型。
4. **设计特征推理接口服务**：新建 `kg_federated/knowledge_api.py`，实现加载全局模型，输入 `user_id` 和当刻全局时间 `time_of_day` 等环境因子，瞬间输出8维环境与画像先验向量，为子任务3大脑提供直接接口。
5. **集成到主干流程**：更新入口文件（如 `main.py`），串联从 `LocalDataParser` 解析到本地训练，再到差分安全聚合以及知识库上线的完整周期。

### Further Considerations
1. **框架选择**：在实现本地网络时，推荐使用 `torch` 和 `torch_geometric` 进行轻量化构图与图表示学习。
2. **离散节点映射**：在 `local_parser.py` 中目前直接使用 `Episode_ID` 映射给 `user_id`，建议考虑在构建图中确保节点的类别哈希对齐，以保证云端聚合时多个VPP站点的索引一致性。
