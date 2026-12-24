# 主脚本漏写提醒（2026-12-22）

## 问题

第九轮实测中，《云端风闸》在制作阶段写了 `assets/plane.svg`、`tuning.json`（第 4 批）和 `index.html`、`style.css`（第 5 批），但 `src/main.js` 始终是初始移动示例。第 5 次请求后制作预算用尽（构建余量 25,480），运行进入验证阶段。验证阶段的工具集里没有写入工具，游戏只能以示例脚本交付，正式交付失败。

## 改动

- 新增 `core/ruojing/runtime/starter_main.py`：
  - `remember`：创作预载成功读取 `src/main.js` 后，记录其内容摘要（`execution["starter_main"]`）。
  - `check`：每批工具执行后，在制作阶段检查。只有同时满足以下条件才提醒：本批写了 `src/main.js` 以外的文件且已记入 `file_changes`；`src/main.js` 摘要未变；`index.html` 仍加载 `src/main.js`。提醒只发一次，内容是一条运行时用户消息，说明主脚本仍是示例、下一批先写 `src/main.js`、进入验证后不能写文件。同时写入 `diagnostics["starter_main"]` 并发出 `agent.recovery`（kind `starter_main`）。
  - 主脚本已改、页面不再加载它、出现用户插话、进入验证或修复阶段时，清除记录，此后不再检查。游戏构思起草中（`mind_drafting`）暂不检查。
  - 不拦截、不改工具集、不改预算。
- `starter_context.py`：创作预载就绪且读到 `src/main.js` 时调用 `remember`。
- `agent.py`：在 `opening_watch` 检查之后调用 `check`。

## 验证

### 单元测试

`core/tests/test_starter_main.py`，11 项通过。覆盖带构思和不带构思两种开局，以及以下场景：只写素材（提醒一次）、先写主脚本、同批写主脚本、编辑主脚本、页面不加载主脚本（均不提醒）、验证阶段、未记录摘要。

### 离线回放（`replay.py`，不调用模型）

用第八轮（f22c）和第九轮（f22d）各 4 个案例的存档，从运行前版本还原文件，按批重放存档中的写入，每批后用当前代码执行 `check`。结果在 `evidence.json`。

| 案例 | 制作阶段写入批次 | 提醒时机 | 后续是否写了 main.js |
|---|---|---|---|
| 第九轮 风闸 | 4：svg、tuning；5：html、css | 第 4 批后 | 否（本次要修的情况） |
| 第九轮 织机 | 4：html、css；5：main.js | 第 4 批后 | 是，下一批 |
| 第九轮 电台 | 2：html、css；3、4：main.js | 第 2 批后 | 是，下一批 |
| 第九轮 邮戳 | 6：html | 不提醒 | 页面不加载 main.js |
| 第八轮 风闸 | 3：html、css、tuning、svg；4：main.js | 第 3 批后 | 是，下一批 |
| 第八轮 织机 | 4：html、css；5、7：main.js | 第 4 批后 | 是，下一批 |
| 第八轮 电台 | 2：html、css、main.js 同批 | 不提醒 | 是，同批 |
| 第八轮 邮戳 | 6：html | 不提醒 | 页面不加载 main.js |

结论：

- 第九轮风闸会在第 4 批后、第 5 次请求前收到提醒。当时制作余量 62,928，第 5 次请求实际输出 4,439，有余量改写主脚本。模型收到提醒后是否照做，需要实测确认。
- 另有 4 个案例也会收到提醒，但它们本来就会在下一批写 `src/main.js`。提醒内容与它们的实际做法一致，每次约 120 字。这算多余提醒，不算误导。按批次看，先写页面、后写脚本是常见顺序，单凭文件状态无法区分"下一批就写"和"不会写"。
- 邮戳两轮都把逻辑写进 `index.html`，页面不加载 `src/main.js`，所以不提醒。这符合设计。

### 回归测试

用 `core/.venv` 逐个文件串行运行，全部通过，合计 366 项：

| 文件 | 通过 |
|---|---|
| test_starter_main | 11 |
| test_starter_context | 30 |
| test_mind_entry_scene | 54 |
| test_mind_opening_context | 26 |
| test_play_repair | 12 |
| test_first_play_recovery | 49 |
| test_first_play_inputs | 36 |
| test_free_delivery | 10 |
| test_mind_delivery | 27 |
| test_runtime_budgets | 111 |

## 未验证

没有付费实测。提醒能否让风闸类案例在预算内写出主脚本，要等下一轮华为云 Flash 四案例实测。
