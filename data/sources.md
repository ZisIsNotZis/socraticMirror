# 知识来源与阅读边界

更新：2026-11-13。本页是按主题检索的来源入口，不含旧 WP 执行日志；仅打开当前回合相关条目。完整旧清单、抓取记录与验收原文保存在 [历史快照](../docs/history/2026-11-13-before-redesign/data/sources.md)。

## 当前使用边界

[回合审计](episode_audit.json)记录当前包的覆盖、来源阅读范围与内容限制；[知识图审计](graph_audit.json)记录结构检查、低置信节点及可疑依赖。实际回合与概念引用以 episodes.json 的 source_refs、concepts.yaml 的 source.ref 为准。旧 scenarios.yaml 的关联覆盖不是当前回合验收。

来源能锚定概念或机制，不代表正文支持每一编者设定。思考实验中的故障、数字、对照与对话由编者设计，均非实测或来源原题；结构推导也不冒充论文实验。课程目录、摘要、正文入口和全文的阅读范围分别保留，不能升级解释成“全文已审完”。requires 是稀疏编者依赖，尚未经逐边外部证明；已知可疑边不作为强制补课前置。

## 按当前目标取相关来源

下表浓缩自 episode_audit.json 的 source_review，具体阅读记录以该工件为准。本页整理没有额外扩大核验范围。

| 主题 | 来源入口 | 本轮记录的阅读范围与限制 |
|---|---|---|
| masked softmax | [D2L 11.3](https://d2l.ai/chapter_attention-mechanisms-and-transformers/attention-scoring-functions.html) | 官方章节页面；回合伪代码与权重例子为编者设定 |
| FlashAttention | [原论文](https://arxiv.org/abs/2205.14135) | 摘要，精确目标、分块与 IO；未读内核代码 |
| KV cache | [PagedAttention/vLLM 论文](https://arxiv.org/abs/2309.06180) | 摘要；容量公式来自张量形状推导，不是论文实测 |
| 偏好训练 | [DPO](https://arxiv.org/abs/2305.18290)、[Llama 3 报告](https://arxiv.org/html/2407.21783v3) | DPO 摘要；Llama 章节/正文入口，涉及 SFT、DPO、数据与污染；微型场景非报告实测 |
| 检索与生成 | [RAG](https://arxiv.org/abs/2005.11401)、[DPR](https://arxiv.org/abs/2004.04906) | 两篇摘要；报销轨迹为虚构，不据引用硬定错误根因 |
| 视觉与定位 | [CLIP](https://arxiv.org/abs/2103.00020)、[Llama 3](https://arxiv.org/html/2407.21783v3) | CLIP 摘要；Llama 视觉章节入口；定位设计非原文方案 |
| Agent 权限边界 | [Google ADK safety](https://adk.dev/safety/) | 官方安全页面（旧入口跳转）；付款状态机为思想实验，非某支付 API 契约 |
| 图像 token 与 DiT | [DiT](https://arxiv.org/abs/2212.09748) | 摘要；面积/配对项倍率是形状推导，不是整体开销保证 |
| 量化与分组评估 | [AWQ](https://arxiv.org/abs/2306.00978)、[HELM](https://arxiv.org/abs/2211.09110) | 两篇摘要；子任务退步是回合设定，原因须调查 |
| 跨领域结构样本 | [NIST 实验设计入门](https://www.itl.nist.gov/div898/handbook/pri/section1/pri11.htm) | 官方 DOE 入门；咖啡例子为编者设计，只验证领域接口 |

## 单条反馈和配对偏好

- 讨论处境里，每条回复只有自己的赞或踩。题设没有同题候选的直接比较，也没有指定谁在什么条件下点了反馈。先按这些已知条件聊，需要时把其他数据当作一种可能条件。
- 单条赞踩直接给的是一元反馈。配对训练需要比较关系，例如同一输入下哪个候选更受偏好。单条反馈仍可以用于后训练，KTO 就使用输出是否合意的二元信号。有没有适合的训练目标，以及这批反馈能否代表想优化的质量，是两个问题。这里只核对了 KTO 原论文摘要对输入信号的定义。 [KTO 原论文](https://proceedings.mlr.press/v235/ethayarajh24a.html)

## 仍薄的三块

1. **后训练细分算法**：过程奖励、偏好噪声/奖励集成等直接证据不足；旧 PEFT/QLoRA 官方页曾不可达。能辨识名称不代表能认证细机制。
2. **持久知识与 Agent 可靠执行**：LLM Wiki、插件、错误恢复等跨系统抽象含 model/low；并发副作用和外部状态一致性缺完整复盘材料。
3. **具身/驾驶与生成媒体交叉**：VLA、动作 token、BEV、闭环多为摘要级锚定；sim2real、安全控制、视频生成与 flow matching 不足以支持专家级判断。

当前新回合是代表切片，不覆盖全部 282 个概念，也没有证明任意知识体系诊断效度。需要新主题时先取该主题材料并补来源与审计，不自动回退旧 75 题。
