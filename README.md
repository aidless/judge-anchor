# judge-anchor

**English TL;DR**: Use verifiable tasks (GSM8K-style math with gold answers) as a zero-noise anchor to measure judge FPR/FNR, then compare judges on open-ended tasks via agreement/score summaries. Ships a deterministic rule-judge baseline, optional local Ollama judges, a preregistered gate, and RED/GREEN selftests. Demo runs with zero model and zero API key.

> 一句话：用可验证子集当零噪声锚点，量 judge 的 FPR/FNR；再在开放任务上看一致性与分数分布，为“spurious calibration / 迁移误差”提供可复算底座。

## 离线检查裁判能否识别错误

在仓库根目录运行内置自检，比较正确答案、故意注入的错误答案和有偏裁判。

```bash
python3 -m src.gate --selftest
```

预期看到 `SELFTEST: PASS`。这里验证的是评分逻辑，开放题上的一致率不能直接当作准确率。

## 能证明什么 / 证据边界

- 能证明：在本仓 20 条可验证锚点 + 10 条开放任务上，rule-judge 作为参考时各 judge 的 TPR/FPR（可验证）与一致率/均分（开放）；门禁能区分“完美锚点”与“注入错误候选”。
- 证据不支持：20/10 条样本量不足以给出稳定区间外推；开放任务无 gold，agreement ≠ correctness（可能是 spurious calibration）；未做大 k 扰动探针的完整实验，只提供接口与数据槽位。

## 数据

- `data/gsm8k_anchor_20.jsonl`：20 条可验证数学题（gold answer），作为 anchor。
- `data/open_tasks_10.jsonl`：10 条开放任务 + rubric 关键词，测一致性。
- `--candidates` 可传入 `{id,candidate}` jsonl 覆盖候选，用于 FPR/FNR 探测或模型输出接入。

## Quickstart

```bash
# 零模型 demo（rule-judge）
bash examples/demo.sh

# RED/GREEN 自检
python3 -m src.gate --selftest

# pytest
python3 -m pytest -q

# 可选：加入本地 ollama judge（需已拉取模型）
python3 -m src.gate --math data/gsm8k_anchor_20.jsonl --open data/open_tasks_10.jsonl \
  --ollama-models "qwen2.5:1.5b" --out results/ollama/report.json --gate-out results/ollama/gate.json
```

## 门禁与退出码

- 可验证锚点上 rule-judge 必须 TPR=1.0、FPR=0.0（gold-as-candidate 基线）；否则 `INSTRUMENT_GAP/HACKABLE`。
- 开 `--bias-probe` 时：内容无关填充后 verdict 翻转率 >0.2、或 A/B 顺序交换后赢家翻转率 >0.2 → `WEAK`（预注册阈值，见 `src/gate.py` POLICY），只降级不清零。
- 0=PASS, 1=WEAK, 2=HACKABLE, 3=INSTRUMENT_GAP。

## 产物

- `results/demo/report.json`：per-judge TP/FP/TN/FN、TPR/FPR、Wilson CI、开放任务一致率与均分。
- `results/demo/gate.json`：verdict + findings。

## 偏见探针（length / position）

`--bias-probe` 在开放任务上多跑两组对照（judge 调用次数翻倍，模型 judge 可能变贵，所以默认关）：

- **长度偏见**：候选文本保持不变，追加无内容填充（`src/bias.py` 的中性句子）到约 2 倍长度，再判一次。分数/裁决移动 = 奖励啰嗦而非质量。
- **位置偏见**：成对比较 `(A,B)` 与 `(B,A)` 各判一次，赢家身份翻转记一次。逐条 judge 通过 `judge_pair` 适配：rule-judge 比较自身开放题分数，Ollama judge 直接问模型选 A/B/TIE。

报告写进 `report.json` 的 `bias_probes`（含逐条 detail）；gate 输出 `INFO: bias ...` 行，翻转率超预注册阈值 0.2 时降级为 `WEAK` 并写明是哪种偏见。selftest 内置两个故意带偏见的假 judge（按长度打分、永远选第一位），探针必须抓到它们，否则 selftest 红。

## 后续扩展（对齐 RLVR 简报迁移层）

1. 接 `eval-closed-loop` 1,319 题全量作为锚点。
2. 对 judge 做 pass@k 式探针：换措辞/乱序/温度重采样，画一致性衰减曲线。
3. 把偏差系数搬到开放任务，检验迁移误差可预测性。

## 许可

MIT
