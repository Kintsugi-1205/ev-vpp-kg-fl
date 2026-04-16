import os
import matplotlib.pyplot as plt
import numpy as np
from sklearn.manifold import TSNE

# 设置全局支持中文字体，防止保存绘图变为方块
plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False

def evaluate_and_visualize_tsne(knowledge_api, output_dir="output_viz"):
    """
    通过 T-SNE 可视化 8 维状态向量的聚类效果，验证知识图谱的有效性。
    生成多组模拟输入，观察同一用户或同一天气条件下的隐状态分布。
    """
    os.makedirs(output_dir, exist_ok=True)
    print("\n>>>> 启动知识图谱有效性验证 (T-SNE 聚类分析) <<<<")

    users = [f"U_{i}" for i in range(5)]  # 提取 5 个典型测试用户
    times = list(range(0, 24, 2))         # 全天采样时间
    weathers = [0, 1, 2, 3]               # 四种天气

    vectors = []
    labels = []
    weather_labels = []

    # 1. 批量推演获取图谱状态向量
    # 为不同的虚拟用户和天气条件，循环从全连接特征API提取8D特征用于评估
    for u in users:
        for t in times:
            for w in weathers:
                vec = knowledge_api.get_context_vector(user_id=u, time_of_day=t, weather_extreme=(w // 2))
                vectors.append(vec)
                labels.append(u)
                weather_labels.append(f"天气_{w}")

    vectors_np = np.array(vectors)

    # 2. T-SNE 降维
    print("[验证模块] 正在执行 8D特征 -> 2D 的 T-SNE 降维...")
    # perplexity通常在5-50之间，代表有效领域的大小，n_components=2表示映射为二维坐标点
    tsne = TSNE(n_components=2, perplexity=30, random_state=42)
    embedding_2d = tsne.fit_transform(vectors_np)

    # 3. 绘制用户聚类散点图
    # 根据不同用户的标签来着色验证联邦参数是否能在隐藏层分出人群
    plt.figure(figsize=(10, 8))
    unique_users = list(set(labels))
    colors = plt.cm.get_cmap('tab10', len(unique_users))

    for idx, u in enumerate(unique_users):
        indices = [i for i, label in enumerate(labels) if label == u]
        plt.scatter(embedding_2d[indices, 0], embedding_2d[indices, 1],
                    c=[colors(idx)], label=f"用户簇: {u}", alpha=0.7, s=40)

    plt.title("联邦图谱特征 T-SNE 验证：用户维度聚类一致性\n(相同颜色的点代表同一种画像簇，在不同时间/环境下的特征漂移)")
    plt.legend(bbox_to_anchor=(1.05, 1), loc='upper left')
    plt.tight_layout()
    plt.savefig(f"{output_dir}/tsne_user_clustering.png")
    plt.close()

    # 4. 绘制天气条件分类散点图 (验证环境协变量有效性)
    plt.figure(figsize=(10, 8))
    weathers_unique = list(set(weather_labels))
    colors_w = plt.cm.get_cmap('Set2', len(weathers_unique))

    for idx, w in enumerate(weathers_unique):
        indices = [i for i, label in enumerate(weather_labels) if label == w]
        plt.scatter(embedding_2d[indices, 0], embedding_2d[indices, 1],
                    c=[colors_w(idx)], label=w, alpha=0.7, s=40, marker='^')

    plt.title("联邦图谱特征 T-SNE 验证：天气协变量维度分布\n(图谱能否将 晴/多云 与 极端天气 的环境信号有效推演)")
    plt.legend(bbox_to_anchor=(1.05, 1), loc='upper left')
    plt.tight_layout()
    plt.savefig(f"{output_dir}/tsne_weather_impact.png")
    plt.close()

    print(f"[验证模块] 聚类检验完成！画像聚类图和环境特征分布图已保存至 {output_dir}")
