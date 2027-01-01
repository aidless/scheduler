# scheduler 五问审计（2026-12-05）

- 项目：`scheduler`（`/home/liuzewen/F:\deepseek/scheduler`）
- 审计前 HEAD：`a7095bf2fa09`（`ci: 让 PR 检查真正跑测试…`），工作树 clean
- 审计范围：167 个 tracked 文件 / 9,727 行（`git ls-files | wc -l`、`git ls-files | xargs wc -l`），其中 `.py` 3,939 行；其余是校准/实验证据（`calib_*/judge_verdicts.json`、`gold_classify_*.json`、`ab_work*`、`smoke*`）与文档
- 环境：Python 3.12.3，离线，未连 host、未起服务、未占 GPU；`python3 scripts/resource-guard.py --check` → exit 0（在仓库父目录跑）
- 纪律：只做亚分钟 CPU 活；示例脚本 `agents/*`、`examples/*` 会写产物，未执行；本轮改动只本地 commit，零 push

## 0. 基线与 README 承诺核对

| 命令 | 实测 | 结论 |
| --- | --- | --- |
| `python3 -m pytest -q`（审计前） | `4 passed in 0.22s` | 绿 |
| `python3 eval/run_cases.py` | `20/20 cases passed` | 绿，含 `--selftest` 反证机制（文件头 :18-20） |
| `python3 test_plan_executor.py` | `ALL PASS`（13 checks） | 绿，与 README 一致 |
| `python3 ask.py --check-routes` | `PASS`（7 presets / 46 keywords / 无二义） | 绿 |
| `python3 -m compileall -q .` | exit 0 | 语法绿 |

README 承诺「Python 3.10+、纯标准库、无需 pip」——实测成立（pytest 为开发依赖，运行代码不 import 第三方）。README 的 host 路由（`127.0.0.1:3080/api`、7 个 preset、模型映射）**未实测**：本轮禁联网/禁起服务，归入「未测量」。

## 第 1 节 性能 ×100

### 先测量

同一台机器、热身后取三次，命令与输出：

| 对象 | 实测 | 备注 |
| --- | --- | --- |
| `python3 -c pass` | 0.05–0.06 s | 解释器启动底 |
| `python3 -c "import dispatcher"` | 0.09–0.11 s | 导入 RPC/分类模块 |
| `python3 ask.py --check-routes` | 0.08–0.11 s | 纯离线路由自检 |
| `plan_executor.verify_plan`（4 子任务） | 20.3 µs/call（20,000 次） | 纯 CPU |
| `plan_executor.extract_plan_json`（约 5 KB 回答） | 9.2 µs/call（20,000 次） | 纯 CPU |
| `plan_executor.execute_plan`（4 子任务，stub dispatch） | 13.6 µs/call（5,000 次） | 纯 CPU，不含网络 |
| 真实 dispatch 端到端 | **未测量** | 需要 host + LLM 调用，默认 `--timeout 600` |

### 100 倍目标判定

- CLI 级 0.08 s → 0.8 ms：低于 `python3 -c pass` 的 50–60 ms 启动底，**不可达**。
- 函数级 20.3 µs → 0.2 µs：低于 CPython 函数调用/字典校验的固定开销，**不可达**；本轮 `verify_plan` 的守卫只增加约 1–2 µs（未单独测，属噪声量级）。
- 端到端真实瓶颈不是本地 CPU，而是 host 往返 + 模型生成。`dispatcher.py:55-79` 与 `dispatcher.py:221-245` 每次轮询都 `all_events(sid)` 拉**全量**事件历史（2 s / 5 s 一次），长会话下传输量随事件数增长，是 O(n²) 级浪费；要改需 host API 支持 `since_seq` 增量读，本轮不联网、不猜接口，**未采纳**。

### 裁决

不采纳「100 倍」。本地已测路径无可砍的 100 倍热点，真实耗时在网络上；若后续允许联网，先测「单次 dispatch 的 RPC 轮询次数 × 每次事件体积」，再决定是否改为增量游标（预期收益是减少轮询流量，不是 CPU）。

## 第 2 节 删掉一半代码、保留功能

### 现状

- `.py` 总计 3,939 行（含审计新增 67 行测试）；核心运行时代码约 1,315 行：`dispatcher.py` 456、`ask.py` 248、`plan_executor.py` 242、`classify_run.py` 241、`sched_sessions.py` 128。
- 其余 2,624 行是验收/校验/实验脚本（`eval/run_cases.py`、`test_plan_executor.py`、`validate_*`、`probe_*`、`classify_gold_gen.py`、`coding_model_ab.py`、`ab_work*`）。

### 死代码扫描

对仓库顶层 33 个 `.py` 的每个 `def` 做全仓 `grep -rwn --include=*.py <name>`，`refs ≤ 1`（只有定义行）的函数：**0 个**。即审计前没有可安全删除的顶层死函数（类方法未逐一扫）。

### 删一半的可行性

要删 1,970 行，只能删：①`eval/` + `tests/` + `validate_*`（约 700+ 行，删掉就没有可执行验收）；②`classify_gold_gen`/`coding_model_ab`/`ab_work*`/`smoke*`（约 1,500 行，删掉实验不可复算）；③`dispatcher.py` 的关键词预路由/模型映射或 `plan_executor` 的 DAG/保护层（删功能）。三项都违反「保留所有功能」。

唯一真实的重复是 `dispatcher.py:41-103` 与 `dispatcher.py:221-265` 的 turn 轮询逻辑（约 40 行近似重复），抽 helper 可减约 30 行 = **0.8%**，远不到 50%。

### 裁决

不采纳「删一半」，删除比例 **0%**；没有为凑数删测试/实验/功能。待办里保留「抽 `_await_turn` helper」作为可验证的 30 行级简化。

## 第 3 节 找出所有边界与漏洞

### 已修（每条都有 RED→GREEN）

1. **非对象计划/子任务让确定性校验器崩溃**（已修）
   - 复现（修前）：`verify_plan({"subtasks": ["oops"]})` → `AttributeError: 'str' object has no attribute 'get'`；`verify_plan("not a plan")` 同样崩。
   - 修后：`plan_executor.py:67-79` 先判 `plan` 是 dict、`subtasks` 是非空 list 且全为 dict，返回 `['存在非对象的子任务']` / `['计划不是 JSON 对象']`，不再抛异常。
   - 测试：`tests/test_plan_validation.py::test_verify_plan_non_dict_subtask_returns_error`、`..._non_dict_plan_returns_error`。

2. **非字符串/空 id 崩溃或绕过**（已修）
   - 复现（修前）：`verify_plan({"subtasks":[{"id":["x"],...}]})` → `TypeError: unhashable type: 'list'`；空 id `""` 通过校验（`any(i is None)` 只挡 None）。
   - 修后：`plan_executor.py:78-79` 要求 id 为非空 str，否则返回 `['存在 id 缺失、非字符串或为空的子任务']`。
   - 测试：`..._unhashable_id_returns_error`、`..._empty_id_is_error`。

3. **`extract_plan_json` 只试「首个 `{` 到最后一个 `}`」**（已修）
   - 复现（修前）：`extract_plan_json('先说明 {"foo": 1} 再给计划 {"subtasks":[{"id":"s1",...}]}')` → `None`；docstring 却写「多候选解析，不取首个花括号」。
   - 修后：`plan_executor.py:47-65` 用 `json.JSONDecoder().raw_decode` 从每个 `{` 起点扫描，跳过无关对象，返回首个含 `subtasks` 的对象；非 str 入参显式 `raise TypeError`（保持 `pp-02` 语义）。
   - 测试：`..._scans_past_non_plan_object`；eval `pp-01/pp-02` 仍绿。

4. **缺输入被记为成功（fail-open）**（已修）
   - 复现（修前）：`dispatch_single("审这篇论文 /nope/missing.pdf", "paperreview-agent", 5)` → `status="ok"` + 「未找到 PDF 路径…」；composite 会把它当 ok 上游，下游继续执行。
   - 修后：`dispatcher.py:200-203` 返回 `status="needs-input"`；`dispatcher.py:436-443` 让单域汇总对非 ok 结果也显示状态与回答（原先只显示 ok 的转录）。
   - 测试：`tests/test_dispatch_missing_input.py`。

### 未修（附复现/代码位置 + 理由）

| 边界 | 证据 | 为什么不本轮修 |
| --- | --- | --- |
| 账本并发丢条目/崩溃截断 | `dispatcher.py:108-120` 与 `sched_sessions.py:25-35` 是「整文件读-改-写」，无锁、非原子；两个 dispatcher 同时登记会丢一条，写一半崩溃会截断 JSON | 需要跨平台锁（`fcntl` 在 Windows 不存在）与 `os.replace` 原子写，属结构性改动；本轮只提不改 |
| `ts` 缺失/None 崩溃 | `sched_sessions.py:51,80` `e.get('ts','?')[:19]` 对 None 抛 TypeError；`sched_sessions.py:36-40` 只捕 `KeyError/ValueError`，naive timestamp 会抛 TypeError | 当前 45 条 ts 全为 `+00:00` 带时区，未复现；一行可修，留待办 |
| `execute_plan` 对未清洗 plan 崩溃 | `plan_executor.py:180` 读 `meta_s["protection"]`，若 `state["plan"]` 未过 `verify_plan` 会 KeyError | 调用方 dispatcher 保证先清洗；`--resume` 也信任 state 文件。属「前置条件未文档化」，加校验会改变 API |
| 关键词预路由劫持代码任务 | `dispatcher.py:40-46` 的 `KG_RETRIEVAL_KEYWORDS` 含「调度器」、`AIGC_KEYWORDS` 含「电影」，子串命中即改路由（顺序 AIGC > KG > paperreview） | 设计取舍（宁可预路由也不猜），但「帮我写调度器代码」会被送 kg-retrieval；要改需加词边界/上下文规则，属产品决策 |
| 保护层关键词子串误报 | `plan_executor.py:22-23` 含「覆盖」，`plan_executor.py:94` 用 `k in text`；「分析测试覆盖面」会被标 protection 停在 awaiting-user | 保守方向（宁可多问），本轮不改；若改需词表/短语规则 |
| `--resume` 不能恢复 plan-only | `dispatcher.py:290-310` 要求 state 同时有 `plan` 与 `subtasks`；`--plan-only` 只写 `plan` | 语义上 plan-only 本就不该「续跑执行」，可接受；文档未写清 |
| `--resume` 依赖 state 结构 | 缺 `subtasks`/`plan` 时打印「无法续跑」exit 1；但 `plan` 内子任务 id 与 `subtasks` 键不一致会 KeyError | 迁移/手改 state 的边界，未复现；加 schema 校验属下一层改造 |

### 边界覆盖清单（查了什么）

- 输入域：空需求（argparse 允许 `""`，会交给分类器，未联网测）、超长需求（`need[:200]` 进账本，未测截断行为）、非 UTF-8（忽略）。
- 计划域：缺 `subtasks`、空列表、非 dict、id 缺失/重复/空/非 str、未知 preset、`depends_on` 非 list/引用不存在/自依赖、环——除「id 重复」原有覆盖外，本轮补齐前四类。
- 执行域：上游 fail→skip、protection→awaiting-user、dispatch 非 ok→fail、缺 PDF→needs-input、checkpoint 写盘；并发（未测）、进程被杀（未测）。
- 路由域：7 preset、46 关键词、跨表二义（`--check-routes` 覆盖）、子串误命中（未修，见上）。
- 账本域：45 条、purpose 21/21/3、retire dry-run/confirm（代码读，未执行 confirm 以免改数据）。

## 第 4 节 假设无限时间，重审方案

### 如果今天重做

1. **计划用类型而不是字典约定**：`Plan`/`SubTask` dataclass + JSON Schema 校验，`verify_plan` 从「手写 if」变成 schema + 语义规则两层；现在 `depends_on` 字段名、id 类型、protection 注入都靠约定，测试只能逐条补。
2. **规划器输出用结构化输出**（tool/function calling 或 `response_format`），而不是从散文里 `extract_plan_json`；本轮修好的扫描器只是把「解析失败」概率降低，没有消除「模型在正文里写计划样例」的歧义。
3. **事件用游标增量读**：`since_seq` + 长轮询/SSE，去掉 2 s/5 s 全量 `all_events`；这是端到端延迟与 host 负载的真正大头。
4. **账本换 SQLite 或 append-only JSONL + 文件锁**：现在整文件读改写，既不能并发也不能原子恢复；笔数少时 SQLite 足够。

### 当前最贵的决定

把「确定性调度语义」（路由、保护层、计划校验）建在**字符串关键词 + 自由文本 JSON** 上。它让 20 条验收题很好写，但也带来三类长期成本：路由可被词面劫持（「调度器」→kg）、计划解析要不断补边界、保护层靠子串（「覆盖面」误报）。这是架构级取舍，不是 bug；重做应换结构化协议。

### 真该改 vs 只是优雅

- 真该改：事件增量读（性能/稳定性）、账本锁（数据完整性）、结构化计划（可验证性）。
- 只是优雅：把 `verify_plan` 拆成多个小函数、把 7 个 preset 常量搬进配置——不改变失败模式。

### 迁移成本与回滚

结构化计划 + 游标读预计 1–2 天（含 host API 确认）；回滚点：保留 `extract_plan_json`/`verify_plan` 作为 v1 适配器，新增 `PLAN_V2=1` 开关，默认关；账本改 SQLite 可先双写一个版本再切。本轮不做，只记录。

## 第 5 节 顶级工程师打磨

| 优先级 | 项 | 现状证据 | 改法 | 验证 |
| --- | --- | --- | --- | --- |
| P0 | 校验器不崩 | 本轮 4 条 RED 复现 | 已修 `plan_executor.py:67-79` | `pytest tests/test_plan_validation.py -q` 5 passed |
| P0 | 缺输入不算成功 | 本轮复现 `status=ok` | 已修 `dispatcher.py:202` + 汇总分支 | `pytest tests/test_dispatch_missing_input.py -q` 1 passed |
| P1 | turn 轮询重复 40 行 | `dispatcher.py:41-103` vs `221-265` | 抽 `_await_turn(rpc, sid, timeout, before_seq)`，两处复用 | 现有 `test_plan_executor`/eval 全绿 + 新增单测 |
| P1 | 账本并发安全 | 见第 3 节表 | `flock`（POSIX）/`msvcrt`（Windows）+ `os.replace` 原子写 | 两进程并发 append 200 次，条数 = 200 |
| P2 | `ts` 边界 | `sched_sessions.py:36-51` | `age_hours` 捕 `TypeError`；`cmd_list` 用 `str(e.get('ts') or '?')[:19]` | 单测：`ts=None`/naive ts 不崩 |
| P2 | `--resume` 前置条件 | `dispatcher.py:290-310` | README 写清「只恢复已清洗且含 subtasks 的 state」；state 加 schema 版本 | 文档 + 一条坏 state 单测 |
| P3 | 状态词表文档 | 新增 `needs-input` 未写 README | README 补 dispatch status 枚举 | 文档 review |
| P3 | 验收题覆盖新边界 | eval 仍 20 条，新边界只在 pytest | 加 `pv-04`（非 dict）、`pp-03`（双 JSON 对象）等 2–3 条 | `eval/run_cases.py` 23/23 |

## 五条裁决

1. **性能 ×100**：不采纳。本地 0.05–0.11 s/命令、20.3 µs/校验，100 倍低于解释器/调用底；真实瓶颈是 host 全量事件轮询（`dispatcher.py:55-79`、`221-245`），未联网未测。
2. **删一半**：不采纳，删除 0%。3,939 行里核心仅 1,315 行，其余是验收/实验证据；死函数扫描 0 个，唯一重复约 40 行（抽 helper 可减 30 行）。
3. **边界与漏洞**：采纳并修 4 类（校验器崩溃、id 类型、计划提取、缺输入 fail-open）；另列 6 类未修边界及理由。
4. **无限时间重审**：采纳「结构化计划 + 事件游标 + 账本锁」为真改动项；不重写现有确定性执行/汇总。
5. **顶级工程师打磨**：P0 已做，P1/P2 进待办；没有为好看改邻近代码。

**一句话最该先做**：把 `all_events` 全量轮询改成 `since_seq` 增量读——它是唯一同时影响端到端延迟与 host 负载的结构性瓶颈。

## 待办

- [ ] 抽 `_await_turn` helper，消除 `dispatcher.py` 两段约 40 行重复（改完跑 `pytest -q` + `eval/run_cases.py`）
- [ ] 账本加跨平台锁 + 原子写（`sched_sessions.save`/`dispatcher.register_session`），用两进程并发 append 200 次验证条数
- [ ] `sched_sessions.py` ts 边界：`age_hours` 捕 TypeError，`cmd_list`/`cmd_retire` 用 `str(... or '?')`；补单测
- [ ] `--resume` state schema 校验与文档：缺 `subtasks`/plan 内 id 不一致时给明确错误而非 KeyError
- [ ] README 补 dispatch 状态枚举（`ok`/`needs-input`/`timeout`/`turn-error`/`agent-error`/`retries-exhausted`）
- [ ] eval 增 `pv-04`/`pp-03`/`dt-04` 等 2–3 条，把本轮 pytest 边界升级为验收题
- [ ] 联网后测真实 dispatch 端到端：RPC 次数、事件体积、单次耗时；再评估增量游标收益
- [ ] 关键词预路由加词边界/上下文规则，避免「调度器」「电影」劫持代码任务（产品决策后再动）
- [ ] protection 关键词改短语/白名单，消除「覆盖面」误报（需与用户确认误报容忍度）

## 附：本轮验证记录

```
$ python3 -m pytest -q
..........                                                               [100%]
10 passed in 0.39s

$ python3 eval/run_cases.py
20/20 cases passed

$ python3 test_plan_executor.py
ALL PASS

$ python3 ask.py --check-routes
PASS
```
