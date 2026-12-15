# GameMind 开工美术建议对照实验

## 本地预检

从仓库根目录运行以下 PowerShell 命令。使用一个新目录保存源码快照和模拟回执。预检使用模拟响应，验证首轮请求和分组设置，不生成可用于评分的游戏，也不请求模型服务。

```powershell
$study = 'docs\studies\mind-guidance-20261214'
$root = '.validation\guidance-probe'
& .\.venv\Scripts\python.exe -I -B -X utf8 "$study\generate.py" --root $root --freeze
& .\.venv\Scripts\python.exe -I -B -X utf8 "$study\generate.py" --root $root --probe --amount 1
& .\.venv\Scripts\python.exe -I -B -X utf8 "$study\generate.py" --root $root --probe --resume --amount 1
```

## 中断后继续

在同一实验目录、同一运行模式下使用 `--resume`。程序核对冻结的源码、协议、浏览器和生成脚本。旧版生成脚本的历史样本可以离线分析，不能混入新版生成结果。`--amount` 限制本次新启动的任务数。正式模式 `--live` 会消耗模型额度。

- 已有完整回执的任务会跳过。缺少审计文件且开场请求、调用记录和最终回执齐备时，程序从本地文件补审。
- 缺少最终回执时，程序保留原目录并跳过该任务，继续下一项。它不会重发可能已经计费的请求。中断任务不补记为已交付。
- 旧版实验报告按原始文件保留。新分析会复核原始报告与截图哈希，再核对实际按键、结局字段、数值和重开。仅明确的浏览器断连允许另存复验记录。节拍题另存无截图对照，不替换原始取图成绩。

## 读报告

`records.py` 导出匿名数据，`report.py --allow-partial` 可分析尚未收齐的样本。参见 [实验协议](protocol.json)。

| 字段 | 统计范围 |
| --- | --- |
| `generation_ledger` | 每个已启动的制作任务，包括未能配对的任务。请求日志和最终回执重叠的用量只计一次。 |
| `recorded_tokens` | 已记录的输入和输出 Token 合计。出现 `incomplete_usage` 时，仅代表能够核实的用量，实际账单以服务商为准。 |
| `unaudited` | 未形成完整审计的任务，保留在成本统计中。 |
| `matched_first_requests`、`cost` | 能核对两份首轮请求的配对样本和对应制作消耗。评审请求另计。 |

模型评审用于比较画面。玩家偏好和重玩意愿需要另行收集真人反馈。
