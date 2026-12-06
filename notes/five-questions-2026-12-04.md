# judge-anchor 五问（full 级）— 2026-12-04

<!-- 来源: 本轮命令实测（见各节行内 source）；题面 `.agent-memory/prompts/five-questions.md`；基线 `.agent-memory/five-questions/judge-anchor.md` -->
<!-- 来源: 6 个源文件 / 455 行 / b280074b9603 = `wc -l` + `git rev-parse --short=12 HEAD`（本会话 m00001 之后） -->

- 审计对象：`judge-anchor/`（工作区 `/home/liuzewen/F:\deepseek`），HEAD `b280074b9603`，工作树干净（`git status --porcelain` 空输出，exit 0）。
- 源码 mtime：`src/judge.py`/`src/measure.py` 2026-11-11T18:19:30，`src/gate.py`/`tests/test_gate.py` 2026-11-11T18:23:14（`ls -l --time-style=+%Y-%m-%dT%H:%M:%S`）。**未发现外部改动**：`git status` 空 + 无 diff。
- 机器闸：`python3 scripts/resource-guard.py --check` **实际 exit 2（crit）**，原因 `/ 已用 96.09% > 95.0% 且只剩 17.72G < 20.0G`（来源：`python3 scripts/resource-guard.py --once --json` 的 `reasons`）。故本轮只用 ≤1 MB 的内联探针、产物全部落 `/tmp` 并在同一条命令里删除；GPU 余 99.76%、内存余 29.99% 未触线（同一采样）。
- 只审不改：本轮未动源码/数据/配置，未 commit/push。`python3 -m pytest tests -q` 会重写 `results/test_report.json`/`results/test_gate.json`，两文件在 `.gitignore:4`（`results/test_*.json`），`git status` 仍为空。

---

## 1. 性能 ×100 — 裁决：不采纳（真实可达 30 倍，端到端天花板 4 倍）

基线（CLI 全流程，零模型，20+10 条数据）：

```
$ /usr/bin/time -f "%e s %M KB" python3 -m src.gate --out /tmp/ja_report.json --gate-out /tmp/ja_gate.json
0.22 s 19044 KB / 0.27 s 19476 KB / 0.21 s 19392 KB      # 3 次，来源: 本会话命令输出
```

拆分（同一台机，`nice -n 10`）：

| 成分 | 实测 | 来源 |
|---|---|---|
| 解释器启动 | 0.06 s ×3 | `for i in 3; do /usr/bin/time -f "%e" python3 -c pass` |
| `import src.gate` | 0.003 s | 内联 `time.perf_counter()` |
| `measure_main` 全量 20+10 | 0.007 s/次（5 次均值） | 同上 |

结论：**瓶颈是进程启动（0.06 s / 0.21 s ≈ 28.6%）与模块导入，不是算法**（`src/measure.py:27-103` 是 O(n·judges) 的一次线性扫描，`src/measure.py:116-136` 每次调用都重读两个 JSONL 并重写报告）。

- 真可达倍数：把 `measure_main` + `evaluate_gate` 放进常驻进程复用已加载数据 → 单次 0.21 s → 0.007 s ≈ **30 倍**（`0.21/0.007`）。
- 100 倍达不到：0.007 s × 100 = 0.7 ms < 0.06 s 的解释器启动地板；即便全部 in-process，端到端上限 ≈ 0.21/0.06 ≈ **3.5 倍**（不含 judge 侧 ollama 子进程）。
- 剩余瓶颈：`src/judge.py:86` 每条候选起一个 `ollama run` 子进程（60 s 超时 × n），真正上模型时性能由它决定，与本仓代码无关。
- 裁决：**不采纳**「改代码换 100 倍」——当前 0.007 s 的计算量已无可优化空间；要倍数只能改调用形态（常驻），属部署改动不是本仓改动。建议值 30 倍方案进「待办」。

## 2. 删掉一半代码保留功能 — 裁决：不采纳（可删上限 2.2%，一半 = 228 行；来源: `wc -l src/*.py tests/*.py examples/*.sh` = 455 行）

- 现状行数：455 行（`src` 413 + `tests` 29 = py 442，`examples/demo.sh` 13），含 `Makefile` 共 460 行（来源：`wc -l src/*.py tests/*.py examples/*.sh Makefile`）。删一半 = **228 行**。
- 功能没少的证据：`python3 -m pytest tests -q` → `2 passed in 0.57s`（exit 0）；`python3 -m src.gate --selftest` 的 RED/GREEN 由该套件覆盖（`tests/test_gate.py:13-29`）。
- 真死符号（`python3 -m pyflakes src tests` 实测）：
  - `src/judge.py:4` `import hashlib` 未使用 — 1 行；
  - `src/measure.py:66` `k_probe=None` 形参从未被读取 — 1 行；
  - `src/judge.py:58-62` 与 `src/judge.py:93-100` 重复的 `gold/pred/ok` 三行可抽公共函数 — 3 行。
  合计 ≤5 行 = 455 行的 **1.1%**（来源：`python3 -m pyflakes src tests` 只报 `src/judge.py:4`，其余手工计数）。
- 要凑到 228 行只能整块砍：`OllamaJudge`（`src/judge.py:78-119`，42 行）+ 开放任务评估（`src/measure.py:66-103`，38 行）+ 开放数据，共 80 行 = **17.6%**，且直接删掉「可选模型 judge」和「开放任务一致性」两项**功能**——题面第 2 条明令作废。
- 裁决：**不采纳**。数字上 50% 不可达；能白拿的瘦身仅 5 行（1.1%，来源：`python3 -m pyflakes src tests` + 上述手工计数），收益不抵改动风险（源码审计轮次禁改）。

## 3. 边界与逻辑漏洞 — 按六类枚举，真漏洞 6 条已复现 + 2 条代码证据未复现

### 输入域

**V1 逗号数字被切成末段**（真漏洞，已复现）
`src/judge.py:36-37` 的兜底 `re.findall(r"-?\d+(?:/\d+|\.\d+)?", ...)` 在无 `\boxed{}`/`####` 时取最后一个数，`,` 分组被切开：
```
>>> extract_answer("the total is $1,234")          -> '234'
>>> RuleJudge().judge_math({"id":"x","gold":"1234"}, "the total is $1,234").verdict -> INCORRECT
```
影响：gold=1234 的正确候选被误判（FNR 假高）。修法：兜底前先 `re.sub(r"(?<=\d),(?=\d{3})", "", text)`。

**V2 候选缺项静默回落到 gold**（真漏洞，已复现，影响最大）
`src/measure.py:33` `cand = candidates_by_id.get(iid, item.get("gold",""))`：只覆盖 1/20 条时，其余 19 条自动当正确答案：
```
cand={items[0]['id']:"999999"}  ->  n=20 tpr=1.0 fpr=0.0 tp=19 fp=0 tn=1 fn=0
```
即「候选文件只写了一条且写错」也能让门禁 PASS。修法：缺项记 `MISSING` 并单独计数，覆盖率 <100% 时门禁判 `INSTRUMENT_GAP`。

**V3 gold 缺失被计成负例**（真漏洞，已复现）
`src/measure.py:34-36` 中 `gold=None` ⇒ `truth=False`，judge 判 INCORRECT ⇒ 记 TN：
```
items=[{"id":"a","gold":None},{"id":"b","gold":""}] -> n=2 tpr=1.0 fpr=0.0 tn=1 accuracy=1.0
```
两条无标签样本仍输出 `accuracy=1.0`。修法：`gold is None` 直接跳过并计入 `unlabeled`。

**V4 rubric 关键词子串 + 只看前 3 个 + 否定盲**（真漏洞，已复现）
`src/judge.py:70-71`：`keys[:3]` 只取前三个词，`any(k in text ...)` 是子串匹配：
```
RuleJudge().judge_open({"id":"z","rubric":["mentions not good"]},"this is not good").score -> 1.0
RuleJudge().judge_open({"id":"q","rubric":["alpha beta gamma delta"]},"delta only").score -> 0.0
```
即「not good」被判满分、「delta」明明命中却 0 分。修法：词边界正则 + 否定前缀检查 + 去掉 `keys[:3]`。

### 并发

**V5 终态文件直写无原子替换**（代码证据，未复现）：`src/measure.py:133-135` 与 `src/gate.py:84-86` 都直接 `open(out,"w")` 写最终路径，无 tmp+`os.replace`。两进程同 `--out` 会互相截断，进程中断即留半截 JSON。**未复现**理由：本仓是单进程 CLI，未见并发调用方；造并发需要额外负载，与磁盘 crit 冲突，故只给 `path:line`。

### 失败注入

**V6 judge 失败照样报 TPR=1.0 且门禁 PASS**（真漏洞，已复现，最严重）
`src/judge.py:93-100` 的 `OllamaJudge.judge_math` 把 verdict 完全交给 gold 比较，模型输出只塞进 `raw`；`src/gate.py:39-44` 只打印 INFO 不看 `raw`。用一个必然失败的假 `ollama` 复现：
```
$ PATH=/tmp/ja_fakebin:$PATH python3 -m src.gate --ollama-models ghost ...
EXIT=0
"ollama:ghost": {"tp":20,"fp":0,"tn":0,"fn":0,"n":20,"tpr":1.0,"fpr":null,"accuracy":1.0}
raw0= __ERROR__:Error: model not found
```
模型一次没跑成，报告仍给满分、门禁仍 exit 0。修法：`raw.startswith("__ERROR__")` ⇒ verdict `ERROR`，计 `error_n`，`error_n>0` 时 gate 判 `INSTRUMENT_GAP`。

**V7 偶数 judge 平票归 INCORRECT**（真漏洞，已复现）：`src/judge.py:127` `sum(votes) > len(votes)/2`，2 个 judge 一正一反 → `{'verdict':'INCORRECT','score':0.0}`；开放侧 `avg` 落 0.5 → `BAD`。修法：平票返回 `TIE` 并计入 gate findings。

### 资源上限

已查，无命中：`load_jsonl`（`src/measure.py:8-14`）逐行流式读，无全量缓存；唯一无界项是 `--ollama-models` 的 60 s × n 串行（`src/judge.py:86`），属外部模型成本，不构成内存风险。判据：20 条数据全流程峰值 19 MB（`/usr/bin/time`，见第 1 节）。

### 时序

**V8 自检临时文件泄漏路径**（代码证据，未复现）：`src/gate.py:119-126` 先建 `cand_path` 再进 `try`，若中间 `NamedTemporaryFile` 抛错则 `cand_path` 不被 `finally` 回收（`src/gate.py:133`）。**未复现**理由：需注入 `tempfile` 失败，成本高于收益；影响仅 `/tmp` 残留。

### 权限

已查，无命中越权面：仅一处外部执行 `subprocess.run(["ollama","run",model])`（`src/judge.py:86`），无 shell=True、无路径拼接注入；`--out/--gate-out` 由调用者给绝对路径（`src/gate.py:71-72`），属 CLI 约定非漏洞。风险点另记：`ollama` 走 PATH 无绝对路径，PATH 劫持可替换执行体（并入 V6 作为触发条件）。

## 4. 假设无限时间重审方案 — 裁决：采纳一半（诊断对、迁移排期）

**当前最贵的一个决定**：让 rule-judge 同时当「被测对象」和「真值生成器」。`src/measure.py:34-37` 用 `normalize_number(extract_answer(...))` 现算 truth，而 `src/judge.py:59-61` 的被测 judge 用的是同一对函数——同一份实现互为裁判，`tpr=1.0` 是构造出来的，不是测出来的。上面 V1（逗号切段）正是这条设计的直接代价：规范化的错在两边同时发生，测量不可见；V2 再叠加静默兜底，门禁就只剩「自己对自己 PASS」。

**如果今天重做**：truth 由独立 oracle 给出（预标注金标 / sympy 符号等价 + 显式白名单），`normalize_*` 只用于 candidate 侧；policy 增加 `min_negatives`（例如 ≥5）否则 `INSTRUMENT_GAP`；judge 出错计入 `error_n` 并阻断。数据结构不变（`summary` 的 TP/FP/TN/FN + Wilson CI 已经够用），所以改动面集中在 `src/measure.py:27-63` 与 `src/gate.py:15-63`。

**迁移成本**：约 1–2 人日（20 条金标已有人工可核的 GSM8K 答案；CI 里加 3 条负例断言）。**回滚点**：新增 `POLICY["anchor_mode"]="self"|"oracle"`，默认 `"self"` 保持现行为，出问题只改回一个键。

**与第 1/2 条交叉**：方案层改动不使第 1 条（30 倍 in-process）与第 2 条（上限 1.1%）失效——只增不改数据通路，行数变化 <20 行，仍在同量级。**不采纳的部分**：整体重写为插件式 judge 注册表属「只是更优雅」，无判据收益。

## 5. 顶级工程师打磨 — 只列有判据的差距

| 现状证据 | 改法 | 验证方式 |
|---|---|---|
| 测试只覆盖门禁两条端到端路径：`tests/test_gate.py:13-29`，`pytest --collect-only` = `2 tests collected`；而风险最高的 `normalize_number`/`extract_answer`（`src/judge.py:9-37`）**0 个直接用例** | 补 V1/V3/V4/V6 四个最小断言（各 3 行） | `pytest -q` 从 `2 passed` 变 `6 passed`，且把实现改回旧版必须变红 |
| `src/judge.py:21` `except Exception: pass` 吞掉 `ZeroDivisionError`，实测 `normalize_number("1/0")` 静默返回 `'1/0'` | 改为显式捕获 `ZeroDivisionError` 并返回 `None`，让调用方走 `unlabeled` 分支 | `normalize_number("1/0") is None` 断言 |
| 门禁语义空转：`src/gate.py:9` 声明 `max_fpr=0.0`，但默认（gold 候选）`n_neg=0`，实测 `fpr=null` 仍 `PASS`/exit 0（第 1 节命令同一次运行） | policy 加 `min_negatives`，不足判 `INSTRUMENT_GAP` | 默认运行输出必须变 `INSTRUMENT_GAP`（预期行为改变，需同时改 `tests/test_gate.py:29` 的 `PASS` 断言） |
| 无 `pyproject.toml`/`requirements.txt`，CI 靠 `pip install pytest` 裸装（`.github/workflows/ci.yml:13`），依赖漂移无锁 | 加 `requirements-dev.txt` 钉 `pytest==8.x` | CI 里 `pip install -r` 同一版本号可复现 |
| `README.md`「证据边界」已写明 20/10 样本不足以外推——**这条不是差距**，属诚实声明 | 不动 | — |

## 待办 / 未做

1. **未做**：V5（并发原子写）与 V8（临时文件泄漏）只给代码证据，未造复现——磁盘 96%=crit（来源：`python3 scripts/resource-guard.py --once --json`）且无并发调用方，按题面「未复现写理由」处理。
2. **未做**：真 ollama judge 的 TPR/FPR（需拉模型 + 20 次子进程，60 s 超时 × n，与磁盘/CPU 纪律冲突）；本轮用假 `ollama` 只验证了失败路径。
3. **待办（不建议本轮做）**：`anchor_mode=oracle` 独立真值（第 4 节，1–2 人日）；常驻进程拿 30 倍（第 1 节）。
4. **未做**：`--ollama-models` 多模型一致性/温度扰动探针（README「后续扩展」第 2 条），属新实验不是审计。

**verifier**（本轮结论的可复算判据）：①`python3 -m pytest tests -q` 应 `2 passed`（改动前基线）；②`python3 -m src.gate --selftest` 应 `SELFTEST: PASS`；③`git status --porcelain` 应空（证明本轮只审不改）；④第 3 节每条复现命令原文贴在上面，可逐条重跑。

**一句话总结**：先修「judge 失败仍报 TPR=1.0 + 候选缺项静默回落 gold」（`src/judge.py:93-100`、`src/measure.py:33`），否则这个门禁现在的 PASS 不代表任何东西。
