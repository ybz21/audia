# 声纹自学习与自适应调优技术方案

## 1. 问题定义

在真实多轮录音与多人对话场景下，即使采用大尺寸预训练声纹模型（当前为 `ERes2Net-Large + CAM++ Advanced` 704 维融合），仍会出现两类典型偏差：

1. **同一人被分裂为多个说话人（False Split / 漏合并）**
   - 诱因：同一说话人在不同录音中的麦克风距离、音量、语速、情绪、房间混响或背景噪声不同，导致声纹向量在特征空间中呈多模态分布，单质心与固定阈值无法完整覆盖。
2. **不同人被误合为同一说话人（False Merge / 串人）**
   - 诱因：声线相近、短句重叠或低信噪比片段导致余弦相似度越过全局固定阈值。

当用户手动将分裂出的多个说话人**合并为同一人**，或将某条误判字幕**改标为另一人**时，系统不应只做一次性数据库改名，而应将用户的每一次人工纠偏转化为**持续自学习信号**，使声纹库、判定阈值和特征空间越用越准。

---

## 2. 总体架构：五层闭环自学习体系

```
用户人工纠偏（合并说话人 / 改标单句 / 设为本人）
        │
        ▼
[1] 反馈信号捕获层 (Must-Link 正样本对 / Cannot-Link 负样本对)
        │
        ├──► [2] 多原型子聚类表征 (Per-Speaker Multi-Prototype Sub-Centroids)
        ├──► [3] 个性化自适应阈值 (Per-Speaker Adaptive Threshold + 安全裕量)
        ├──► [4] 轻量在线度量学习 (双模型权重校准 + 残差投影适配层)
        └──► [5] 质量门控与历史回溯 (Anti-Drift 护栏 + 全库增量重算)
```

---

## 3. 核心算法设计

### 3.1 反馈信号捕获（Feedback Logging）

新增 `voiceprint_feedback` 表，持久化每次人工纠偏的原始现场数据：

| 字段 | 说明 |
| :--- | :--- |
| `id` | 反馈唯一 ID |
| `feedback_type` | `must_link`（分裂合并/正纠偏）或 `cannot_link`（误合拆分/负纠偏） |
| `query_embedding` | 触发纠偏的 704 维原始声纹向量 |
| `target_speaker_id` | 用户确认的正确说话人 ID |
| `wrong_speaker_id` | 原先误判的说话人 ID（仅 `cannot_link` 有效） |
| `original_score` | 纠偏前系统计算出的匹配相似度（用于阈值学习） |
| `segment_duration` | 对应音频片段时长（用于质量门控） |
| `created_at` | 记录时间 |

- **合并场景（A 并入 B）**：提取 A 下所有时长 $\ge 1.2\text{s}$ 的有效片段向量，计算其与 B 原有原型的相似度 $s_{\text{miss}}$，写入 `must_link` 反馈。
- **改标场景（某句由 X 改为 Y）**：同时写入 `(seg, Y)` 的 `must_link` 反馈和 `(seg, X)` 的 `cannot_link` 反馈。

---

### 3.2 多原型子聚类表征（解决“同一人多状态”分裂）

#### 为什么单质心不够用
同一说话人在“近麦清晰”与“远场带混响”下的声纹往往落在超球面上相邻但分离的两个子区域。若将所有样本简单平均为 1 个质心，质心会漂移到两区域的中间低密度区，反而降低后续匹配分。

#### 方案：每个说话人维护 $K$ 个子原型（$1 \le K \le 5$）
- 新增 `speaker_prototypes` 表，每个说话人维护最多 $K_{\max}=5$ 个 L2 归一化子原型 $\{c_{i,1}, \dots, c_{i,K}\}$ 及其权重 $n_{i,k}$（支撑样本数）。
- **合并时的自学习更新**：
  1. 当用户把分裂的 `说话人 B` 合并到 `张三` 时，计算 B 的代表向量 $e_B$ 与 `张三` 现有子原型的最大相似度 $s_{\max} = \max_k \cos(e_B, c_{i,k})$。
  2. 若 $s_{\max} \ge 0.72$：说明属于同一发声状态，按样本数加权融合进最接近的子原型 $c_{i,k^*}$。
  3. 若 $s_{\max} < 0.72$：说明这是该说话人在**新声学环境/新发声状态**下的有效表征，**不稀释原有质心**，而是将其作为一个**新的子原型**加入 `张三` 的原型集合（若已达上限 $K_{\max}=5$，则对全部人工确认样本运行带权 K-Means++ 重聚为 5 个子原型）。
- **推理打分升级**：
  $$\text{Score}(q, \text{spk}_i) = 0.50 \cdot \max_{k} \cos(q, c_{i,k}) + 0.35 \cdot \text{TopK-KNN}(q, S_i) + 0.15 \cdot \cos(q, \bar{c}_i)$$
  其中 $\bar{c}_i$ 为全局质心，$S_i$ 为该说话人的高置信样本池。

---

### 3.3 个性化自适应阈值（Per-Speaker Adaptive Threshold）

全局固定阈值无法兼顾不同说话人的声线辨识度与麦克风习惯。为每位已建档说话人维护独立阈值 $\tau_i$（存放在 `speakers.match_threshold`，默认继承全局 $\tau_0 = 0.48$）。

#### 动态更新规则（带防串人安全边界）
1. **计算异人安全上界（Impostor Upper Bound）**：
   $$s_{i,\text{neg}} = \max_{j \neq i,\; k, l} \cos(c_{i,k}, c_{j,l})$$
   若存在历史 `cannot_link` 反馈，再取 $\max(s_{i,\text{neg}}, \max s_{\text{false}})$。
2. **当发生 `must_link`（同一人被拆成多个，人工合并）**：
   记录当时未命中的相似度 $s_{\text{miss}}$，将 $\tau_i$ 向 $s_{\text{miss}} - 0.02$ 方向平滑下调（学习率 $\alpha = 0.25$）：
   $$\tau_i^{\text{raw}} = (1 - \alpha)\tau_i + \alpha (s_{\text{miss}} - 0.02)$$
   施加强制安全裁剪，**确保永远不侵入异人混淆区**：
   $$\tau_i^{\text{new}} = \text{clip}\Big(\tau_i^{\text{raw}},\; \max(0.36,\; s_{i,\text{neg}} + 0.05),\; 0.78\Big)$$
3. **当发生 `cannot_link`（不同人被误合，人工拆分）**：
   立即收紧该说话人的阈值：
   $$\tau_i^{\text{new}} = \text{clip}\Big(\max(\tau_i,\; s_{\text{false}} + 0.03),\; 0.36,\; 0.78\Big)$$
4. **全局聚类阈值联动**：
   根据最近 20 次 `must_link` 与 `cannot_link` 比例，用指数移动平均（EMA）微调全局 `cluster_distance_threshold`（范围锁定在 $[0.38, 0.60]$），逐步收敛到当前团队最合适的聚散粒度。

---

### 3.4 轻量在线度量学习（双模型权重校准 + 残差投影适配）

当声纹库积累到一定反馈量后，可在本地 GPU（RTX 4070）上运行秒级增量适配，直接优化特征空间本身：

#### 阶段 A：双模型融合权重自适应（低样本即可生效，零过拟合风险）
当前 704 维向量由 `ERes2Net-Large`（512 维，默认权重 $w_1=0.62$）与 `CAM++ Advanced`（192 维，默认权重 $w_2=0.38$）拼接而成。
- 利用库中所有已建档说话人的正负样本对（含人工 `must_link` / `cannot_link`），分别计算两个子模型在当前麦克风环境下的 **正负类分离度（Margin = $\mu_{\text{pos}} - \mu_{\text{neg}}$ 或 ROC-AUC）**。
- 自动求解最优融合比例 $(w_1^*, w_2^*)$（网格搜索 $w_1 \in [0.2, 0.8]$ 步长 0.05，耗时 < 20ms），使当前环境下的 EER（等错误率）最小化。

#### 阶段 B：残差线性度量投影层（中后期生效，样本 $\ge 40$ 且已建档 $\ge 2$ 人）
在融合后的 704 维向量 $e$ 上引入极轻量残差投影矩阵 $W \in \mathbb{R}^{704 \times 704}$（或低秩分解 $W = U V^T$，$r=64$，参数仅 ~90K / 360KB）：
$$z = \frac{e + U(V^T e)}{\|e + U(V^T e)\|_2}$$
- **训练目标**：Cosine Margin / Triplet Loss + 向零矩阵强正则化（防止小样本偏离预训练主干）：
  $$\mathcal{L} = \sum_{(a,p,n)} \max\big(0,\; m + \cos(z_a, z_n) - \cos(z_a, z_p)\big) + \lambda (\|U\|_F^2 + \|V\|_F^2)$$
- **触发与验证机制（Shadow Validation）**：
  - 每次累计新增 $\ge 5$ 条人工反馈时，在后台线程用 5-Fold 留出验证训练新投影层（RTX 4070 耗时 < 1 秒）。
  - **仅当验证集 EER 严格优于旧版本（或提升 $\ge 1\%$）时才原子切换生效**；否则保持原模型不变，确保自学习“只进不退”。

---

### 3.5 质量门控与防漂移护栏（Anti-Drift）

自学习系统最大的隐患是**脏数据自我强化（模型漂移）**，因此必须设置四道护栏：

1. **时长与信噪比门控**：
   - 仅当音频片段有效语音时长 $\ge 1.2\text{s}$ 且信噪比高于阈值时，才允许进入 `speaker_prototypes` 与度量学习训练集；短词（如 0.5 秒的“好的/嗯”）仅更新字幕标签，不写入原型。
2. **人工样本优先权**：
   - `speaker_samples` 区分来源标记 `source = 'manual' | 'auto'`。
   - 自动匹配回填的样本必须满足超高置信度（$\ge \tau_i + 0.12$），且单个说话人的自动样本占比不超过 50%，防止边界误判滚雪球。
3. **跨人安全间距锁定**：
   - 任何自适应阈值下调都受 $s_{i,\text{neg}} + 0.05$ 硬下限保护；若两说话人声纹本身极度接近，系统宁可保留待确认状态也不盲目降阈值导致串人。
4. **可观测性与一键回滚**：
   - 在声纹库界面展示每位说话人的当前**子原型数、自适应阈值 $\tau_i$、最近纠偏次数**，并提供「重置该说话人自适应参数」按钮。

---

## 4. 数据结构与接口演进规划

### 新增表结构（SQLite）
1. `speaker_prototypes (id, speaker_id, prototype_index, embedding, weight, source, updated_at)`
2. `voiceprint_feedback (id, feedback_type, query_embedding, target_speaker_id, wrong_speaker_id, original_score, segment_duration, created_at)`
3. `speakers` 表新增列：`match_threshold REAL`（为空时回退全局阈值）、`prototype_count INTEGER DEFAULT 1`
4. `speaker_samples` 表新增列：`source TEXT DEFAULT 'auto'`（`manual` / `auto`）、`duration_sec REAL DEFAULT 0`

### 核心执行链路
1. **用户合并/改标** (`PUT /api/speakers/{id}/identify`、`PUT /api/segments/{id}/speaker`)：
   - 同步记录 `voiceprint_feedback`（含纠偏前原始相似度）；
   - 执行多原型增量更新（`update_speaker_prototypes`）；
   - 执行个性化阈值自适应更新（`adapt_speaker_threshold`）；
   - 异步触发全库历史未标识片段回溯关联（`propagate_speaker_globally`）；
   - 当反馈计数器达到阈值时，异步触发双模型权重校准 / 低秩残差投影层影子训练与原子切换。

---

## 5. 分阶段落地建议

| 阶段 | 内容 | 收益 | 风险与成本 |
| :--- | :--- | :--- | :--- |
| **Phase 1（立即可落）** | 反馈表 + **多原型子聚类（最多 5 个子原型）** + **个性化安全自适应阈值 $\tau_i$** + 样本时长门控 | 直接解决 80% 以上“同一人因环境/距离不同被拆成多个”的痛点 | 零训练开销，纯数学逻辑，可解释性强，不会过拟合 |
| **Phase 2（短期进阶）** | **双模型融合权重自动校准**（ERes2Net-Large vs CAM++）+ 声纹库自学习状态展示与重置 | 自动贴合你的实际麦克风与办公室声学特性 | 计算耗时 < 20ms，无需额外依赖 |
| **Phase 3（长期演化）** | **低秩残差度量投影层**（本地 RTX 4070 影子验证增量训练） | 随着长期积累（数十小时录音），特征空间本身针对团队成员持续锐化 | 需影子验证集把关，样本充足后自动激活 |
