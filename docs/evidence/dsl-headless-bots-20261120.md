# DSL 无头试玩离线回放

2026-11-20，用当前 `rjc bots` 回放有源码可核对的 DSL 工程。历史 `play_game` 报告共 18 份，其中 7 次失败。按对应源码回放，四种会拦下试玩的错误（RJD5001、5002、5008、5009）共提前拦下 **0/7**。6 份通过独立桌面和手机验收的成品均未被误拦，寻找目标策略在每份成品上都至少赢过一局。`agent.dsl_headless_bots` 继续默认关闭。

## 逐工程结果

样本来自本机 `.validation/dsl-srcctx-ab-20261120/` 保存的 5 题、10 次运行。历史基线组与候选组比较的是另一个开关，两组产物在本次回放中都使用相同的机器人参数。表中浏览器失败数按 `play_game` 报告计数，独立验收使用原报告的 `after.passed`。

| 题目与版本 | main.rj 的 SHA-256 前缀 | 历史试玩失败 / 报告数 | 独立验收 | seek 胜局 / 6 | 机器人诊断 |
| --- | --- | ---: | --- | ---: | --- |
| bronze-bonus 基线首次写入 | `a5fabc7a3f05` | 2 / 2 | 仅有过程试玩 | 6 | 无 |
| bronze-bonus 基线最终版 | `4af197729075` | 0 / 2 | 通过 | 6 | 无 |
| west-express 基线 | `2eee02702519` | 1 / 3 | 通过 | 6 | 无 |
| west-express 候选 | `787b13b0d0a4` | 2 / 4 | 通过 | 6 | 无 |
| bank-early 基线 | `cf02a4332a91` | 1 / 4 | 通过 | 6 | 无 |
| toll-crossing 基线 | `2632116afadf` | 0 / 0 | 通过 | 3 | 无 |
| sunset-run 基线 | `df0bebe41314` | 1 / 3 | 通过 | 6 | 无 |
| 其余四次候选运行的同一份初始源码 | `ada4c24fb7df` | 0 / 0 | 四次均失败 | 0 | RJD5004 警告 |

6 次失败发生在手机试玩，断言涉及摇杆位移、折返路线或按指定操作收齐金币。另一次在桌面上按键后仍停在结算界面。机器人直接注入逻辑输入，一条可通关的路线仍可能与浏览器脚本的路线不同。四份初始源码的内容相同，只有一份独立的输入无效样本。回放使用已保存的产物，模型调用为零，开关对创作耗时、修复轮数和费用的影响尚待配对实验测量。

## 真实入口验证

在独立临时工程中打开 `agent.dsl_headless_bots`，把运行期异常夹具第 8 行的触发条件改为 `input.down("action")`，经专家工具调用 `engine_run`。本机 Edge 冒烟通过，随后完成 18 局无头试玩。随机策略在种子 1 的第 37 帧按下动作键，读取空实体时抛错。工具返回 `source-error` 和 `DSL_BOTS_FAILED`，RJD5001 定位到 `main.rj:8:31`。该受控用例单独统计。[原始夹具](../../dsl/test-data/diagnostics/bots-runtime-error.rj)

另一个临时工程在 `end()` 之后才增加 `points`。直接调用 `play_game`，预检返回 RJD5008，浏览器报告数为零。把计分移至结算之前并重新生成网页后，桌面和手机 Edge 试玩的开局分数断言均通过，两份浏览器报告都带有同一版本的 18 局预检摘要。[结算夹具](../../dsl/test-data/diagnostics/bots-after-end.rj)

用 bronze-bonus 基线最终版另跑 200 个种子，每局 3 秒，预算 120 秒。三种策略共完成 600 局，推进 93,791 个玩法帧，未截断。空闲策略胜 0 局，随机策略胜 1 局，寻找目标策略胜 200 局。此项用于验证几百个种子的批量运行能力。

## 版本核对与复现

最终版逐项核对 `history/versions` 中 `run_end` 的 `main.rj` 摘要，并以 `evidence_revision` 匹配试玩报告。bronze-bonus 的两份早期报告来自另一个版本，从运行事件中还原第一次 `write_file` 的完整内容，与变更日志中的 SHA-256 核对后，再用当时冻结的编译器构建。源码与 Web 生成物算出的修订号为 `41ac6396d6da29e1b932ef760f247bb6ed5e81e7d6b8a4d446bb92cf62b643f4`，与两份早期报告一致。

本机归档的 `report.json` SHA-256 为 `1400e79c1d0ba7d42180c5a0d7162c438c5f85dc72c434aba750e8f7a961efe1`。历史浏览器结果保留其原编译器版本。本次机器人回放使用 Node 24.14.1，种子 1 至 6，每个种子三种策略，每局最多 30 秒游戏时间，步长 1/60 秒，所有可运行样本均在 20 秒预算内完成。可在仓库根目录执行以下命令。

```powershell
npm.cmd --prefix dsl run build
node dsl/dist/rjc.mjs bots dsl/test-data/model-drafts/preflight3-collect-three.fixed.rj
$attempt = '.validation/dsl-srcctx-ab-20261120/0-west-express-dsl'
$project = (Get-Content -LiteralPath "$attempt/result.json" -Raw -Encoding UTF8 | ConvertFrom-Json).project_id
node dsl/dist/rjc.mjs bots "$attempt/home/projects/$project/game"
```

仓库内另有两组模型草稿，各有初稿和修正版。两份初稿均在静态编译阶段失败，两份修正版均无运行期诊断，seek 各赢 6/6。第 0 阶段的汇总报告可读，当前工作区缺少该轮的原始工程目录，因此采用上表有源码和逐次浏览器记录的留出题回放。[第 0 阶段记录](dsl-stage0-20261116.md)
