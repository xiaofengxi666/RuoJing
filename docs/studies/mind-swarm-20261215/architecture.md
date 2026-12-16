# 若境蜂群架构建议（复核版）

2026 年 12 月 15 日。本文复核了同目录 [README.md](README.md) 的实验，并对照若境现有代码给出架构建议。全程只读，未改产品代码。所有引用的路径和行号都经过逐条核对：核对器确认 52 条，发现 1 条事实错误、1 条错误前提，均已在本文更正。

## 结论

蜂群值得加，但只能做成 GameMind「体验目标」旁边的可选「探索玩法」工具，不宜做成核心能力或默认流程。它的实际形态是一个有上限的候选池：几个提案者轮流出候选，由非模型代码负责判定，所有结果写进同一份共享证据登记。它不是多个模型一起讨论。

- **适合**：有显式数据（波次、数值、关卡布局）且能离线判定规则的游戏，用来做关卡和数值取舍。其次是机制小样，最多 2 个真正不同的方向。
- **不适合**：美术方向（没有自动判定依据）、任意脚本改写、整款游戏并行生成、靠多开浏览器加速试玩。

## 为什么是这个形态：现有代码的硬约束

| 约束 | 代码依据 | 对蜂群的影响 |
| --- | --- | --- |
| 同一项目同时只能有一个制作运行 | `core/ruojing/runtime/team.py:978` 进程内锁，`:1001` 跨进程 `RunLease` | 不能并行生成多份完整游戏，候选只能在暂存副本里跑 |
| 浏览器引擎通道并发为 1 | `core/ruojing/config.py:79` `"engine": 1` | 多个试玩者并行不会缩短实际耗时，必须先离线筛选，再把少量候选送进浏览器 |
| 每个任务最多 12 页试玩，且要给交付留页数 | `core/ruojing/tools/playtest.py:43`、`:469` `delivery_page_reserve`（至少 6 页，路线多时更多）、`:508` GameMind 分支用 `mind_page_hold` | 探索可用页数必须按剩余额度动态计算，不能写死 6 页 |
| JiuwenSwarm 只接了单任务模式 | `core/ruojing/runtime/adapters.py:138-141`：`modes=("agent",)`、`run_budget=False`、`reports_usage=False`；`runtime/jiuwenswarm_acp.py:1` | 它不报用量、不受预算控制，不适合承载需要严格计费的探索 |
| 运行级 Token 默认不设上限 | `core/ruojing/config.py:93` `"max_run_tokens": 0` | 启用模型提案者前必须要求设上限 |
| 发布要求正式工程在制作期间没变 | `core/ruojing/run_staging.py:314-322` | 创作者中途改了工程，所有候选作废，只能单个胜者发布，不做合并 |
| 一个项目只有一个体验目标 | `core/ruojing/experience_goals.py:40-43` | 多目标只存在于单次探索会话里，不改目标结构 |

真正缺的是一份**共享登记**。现有十几个搜索模块（`evolution_search`、`rule_evolution`、`cohort_search`、`twin_search`、`fusion`、`play_lab_search` 等）都在各自写自己的 `runtime/last-*.json`，没有共享的候选去重、反例复用和证据来源记录。`run_staging.list_candidates`（`run_staging.py:201`）注释里写着它是多候选选版的基础，但产品代码还没有调用它，只有测试在用。

## 架构

```mermaid
flowchart TD
    A[创作者设定体验目标与本次 objectives] --> B{G0 原版是否已满足}
    B -- 满足 --> R1[结论：保留原版，附证据]
    B -- 不满足 --> C{闸门<br/>有 QuickJS 规则模型且抽检与浏览器一致<br/>页数不侵占交付预留<br/>启用模型时 max_run_tokens 大于 0}
    C -- 不满足 --> R0[退回现有单路 evolution 或 fusion]
    C -- 满足 --> D[提案者轮流出候选<br/>evolution_search / rule_evolution / fusion / mechanics<br/>第三阶段起可加模型提案者]
    D --> E[白名单数据变换，计算 content_hash]
    E --> F{登记查重：已见候选或已证伪的反例}
    F -- 命中 --> D
    F -- 新候选 --> G[一级：QuickJS 规则检查，遇错即停]
    G -- 失败 --> H[登记反例]
    H --> D
    G -- 通过 --> I[二级：浏览器复验<br/>run_staging namespace=swarm，按页记账]
    I --> J[三级：重放全部体验锁与回归基线]
    G & I & J --> K[(共享登记 registry.jsonl)]
    K --> L{停止条件}
    L -- 枚举完无解 --> R2[结论：目标冲突，列出冲突的约束]
    L -- 有候选通过 --> M[平行宇宙 A/B/C 与试玩时光机对照]
    M --> N[创作者点击采用，单次写回]
    N --> O[其余候选标为 superseded 并清理副本]
```

输出只有三种结论，都用创作者听得懂的话写：「现在这样就好」「这两个目标冲突，原因是 X」「这里有 1 到 3 个可试玩的改法，各自的代价是 Y」。

## 组件与复用

| 组件 | 复用的现有代码 | 需要新增 |
| --- | --- | --- |
| 目标与锁 | `experience_goals.py`、`project_baselines.py` | 单次会话的 `objectives[]` |
| 规则判定 | `web_rules.py:134` `simulate_rules`、`:148` `check_rules`；`rule_batch.py:16-17`（最多 32 个候选、8192 局） | 原版体检入口；规则模型与浏览器的一致性抽检 |
| 提案者 | `evolution_search.py` 的 `neighbors`、`rule_evolution.py`、`fusion.py`、`mechanics.py` | 约百行的轮流调度器和白名单变换表，不新增变异逻辑 |
| 候选隔离 | `run_staging.py` 的 `begin`、`diff_summary`、`list_candidates`、`clear_candidate`；`preview.py` 的 `snapshot(overrides=…)` | 使用独立的 `swarm` 命名空间 |
| 页数记账 | `runtime/visual_polish.py:375-422` 的复制再写回记账方式；`tools/playtest.py` 的 `available_playtest_pages` | 抽成可复用函数，探索池按剩余额度动态计算 |
| 停止判定 | `runtime/evolution.py:34` `DEFAULT_PATIENCE`、`:598` `check_saturation_stop` | 改为读登记驱动 |
| 证据完整性 | `tools/playtest.py:690` `verified_playtest_report`、`verification.py:38` `assert_revision`；`fusion.py:196-199` 拒绝重复使用同一份试玩报告 | 登记写入时校验报告哈希，验证类证据不得复用旧报告 |
| 唯一写入者 | `co_play.py:119` `adopt`、`fusion.py:386` `apply_fusion`、`run_staging.py:287` `publish`、`game_tuning.py:132` `apply_tuning` | 采用后把其余候选标为 superseded，不做合并 |
| 界面 | `ExperienceGoalPanel.tsx`、`ParallelStudioDialog.tsx`、`web/src/parallel-play.ts` 的 A/B/C 三槽 | 三种结论卡片；证据与模型意见分栏显示 |

## 共享登记格式

`runtime/swarm/<session_id>/registry.jsonl`，只追加，每行一个事件。现有 `last-*.json` 照常写入，不替换。

```text
session:        session_id, base_revision, goal_snapshot, locks[], objectives[],
                budget{pages, tokens, rule_calls, candidates≤32}, gates{...}, manifest{script_shas, output_dir}
candidate:      candidate_id, parent_id, proposer{kind: rule|model|human, strategy, seed, model_id?},
                transform{op, paths[], before_sha, after_sha, summary}, content_hash, isolation{namespace:"swarm"}
check:          candidate_id, tier: rule_sim|browser_desktop|browser_touch_emulated|twin|human,
                check_name, route_fingerprint, revision, expected, observed, passed,
                evidence_id, report_sha, cost{rule_steps, pages, tokens, seconds}
counterexample: rule_id, minimal_route, first_seen_candidate, confirmed_in_browser
claim:          text, tier: evidence|model_opinion, evidence_ids   // model_opinion 不参与任何通过判定
decision:       candidate_id, status: proposed|pruned_dup|rule_fail|rule_pass|browser_fail|browser_pass|adopted|superseded|stale,
                outcome?: keep_original|conflict|options, conflict_constraints?
```

`assert_revision` 失败或目标快照变化时，相关记录标为 `stale`，不再参与判定。每次会话写一份 manifest，记录脚本哈希和输出目录，保证证据能追到一次具体的运行。

## 三个里程碑和停止条件

每个里程碑都预先写好失败条件。命中任一条，就停在当前阶段，不进入下一阶段。

**M1：目标体检加共享登记（不搜索，不用模型）**

- 内容：原版体检、闸门记录；现有 `evolution`、`fusion`、`mind_balance`、`play_lab`、`rule_evolution` 运行结束时向登记追加记录；体验目标面板显示三种结论。
- 测试集：仓库里带 `src/rules.js` 的 8 款游戏。`core/ruojing/examples/` 下 3 款（fog-tide、merge-drop、tile-stack），`core/ruojing/game_starters/` 下 5 款（ad01、ca01、cb01、d311、ec01），每款设 2 个目标。
- 失败条件：同一种子跑两次结论不同；规则结论与浏览器复跑不一致；每个目标平均用页超过当次可用的探索额度；查重命中省下的页数低于 10%（此时只保留谱系记录，放弃共享证据方向）。

**M2：多策略离线搜索加平行宇宙选版**

- 内容：白名单变换，遇错即停，最多 2 个决赛候选进浏览器复验，单次发布。
- 预先登记三组对照：现有流程、单路 `rule_evolution` 加遇错即停、三路轮流加遇错即停。三组的候选上限、页数上限和验收清单相同。
- 规模：至少 10 个游戏与目标组合，每个组合 20 种以上提案顺序。8 款内置游戏都参与过开发，需要先补充新生成的项目，否则结论只能写成「内置样本」。
- 失败条件（命中则删除多路调度，只保留单路）：三路在「每个通过浏览器复验且无回归的候选所需检查次数和页数」上不优于单路；出现规则判为通过、浏览器判为失败的候选；出现任何体验锁回归。

**M3：模型提案者（2 个）对比单次 `design_lab`**

- 前提：`max_run_tokens` 大于 0，两组 Token 总额和验收清单相同。
- 失败条件（命中则保留单次调用，不改默认值）：每百万 Token 得到的已验证且不重复的方案数不高于对照组；至少 20 组成对真人盲玩中，理解度或重玩意愿低于对照组；出现新回归；每个被采用版本的总费用更高（单独成立即判失败）。

## 上一轮实验证明了什么

**证明了（仅限《风渠守护》一道题的规则层面）**

- 在 1,440 种波次排法里，「通关必须换位，且保住原攻略和补救路线」的只有 `[[3,3,0],[2,0,2],[1,1,3]]` 一种。要求第一波不变时无解。本机重跑 `search.py`，这些数字成立。
- 直接把屏障降到 2，会破坏原有的「重开后屏障为 3」检查。改波次版保留了这项检查。
- 原版固定西东能通关并引流 13 点。是否需要改，取决于创作者的目标。

**没有证明**

- **没有证明蜂群或多模型有效。** 「三个搜索器」是同一个排序函数轮换优先级，单线程执行，没有调用模型（README 第 7 行已写明）。
- **没有证明共享反例有效。** 共享组平均检查 82.2 次，比单路遇错即停的 76.2 次还多。在无解目标上，共享组要 2,153 到 2,156 次，单路只要 1,460 次。
- **26.5% 不是通用结论。** 这个节省只在 6 种顺序中的 4 种成立，主要来自「遇错即停」，和多个搜索器协作无关。
- **没有验证 QuickJS 规则路径。** 风渠守护（`tpl_00000000100d`）没有 `src/rules.js`。实验用的是 `search.py` 里的 Python 重写，没有走 `web_rules.simulate_rules`。所以这次实验不能证明「若境的规则模型加浏览器复验」这条闸门可行。
- **没有证明对费用、耗时或真人体验的影响。** 检查次数不含浏览器、Token 和等待时间，实验也没有真人参与。

上一轮对话里给出的「五大蜂群功能」「四类蜂群」「按复杂度自动启动蜂群」，README 里都没有，也都没有经过测试。

## 主要风险

1. **规则模型与真实游戏不一致。** `template_tuning.py:3-4` 写明不把修改后的游戏当作与原规则等价。每个决赛候选都要做浏览器复验并重放全部体验锁。
2. **样本少。** 有规则模型的游戏只有 8 款，而且都参与过开发。
3. **目标写错，优化了不是问题的问题。** 先做原版体检，采用必须由创作者点击确认。
4. **成本失控。** 没有 Token 上限时拒绝启动模型提案者，离线候选不超过 32 个，探索页数按剩余额度动态计算。
5. **说法超出证据。** 用 `tier` 字段强制标注证据等级。对外介绍时，只把风渠守护实验称为「一道题的规则实验」。比赛申报材料 `docs/submission-disclosure.md:15` 写的是 jiuwenswarm 仅作「设计参考」、「未引入 openJiuwen 的完整 Agent runtime」，但代码里已有 `jiuwenswarm` ACP 运行时选项（`runtime/adapters.py:138`）。如果对外宣传「蜂群」，需要先把这两处口径对齐。
