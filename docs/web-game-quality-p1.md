# 若境 Web 游戏制作：整局对照与跨产品盲评

2026-12-12。本轮验证的是 Agent 能获取哪些实机信息，不是跨产品胜率。没有付费生成，也没有代替玩家投票。

## 让主创看见不同走法

原生单 Agent 制作有取舍或多关的完整 Web 游戏，开启 `agent.web_decision_probe` 且未指定强制 A/B 验收合同时，首次符合条件的 `play_game` 可自动触发一次建议性对照。以下模式共用预算，不叠加：

- 单次决定：标记 `choice`、`wait-turn` 或 `choice-result`，仍按[原有选择试验](agent-game-quality-field-study.md)处理。
- [跨关复用](web-level-transfer.md)：多关游戏有独立换关操作和可核对的共同目标时，分别看末关能否照搬，以及从第一关连续照搬能走到哪里。另有六题跨产品先导组 `--suite web-transfer-v1`。
- 整局：不标上述标签，指定种子，用真实输入在 `start` 断言 `phase=playing`，在首个 `ending` 断言 `phase=won`。中间至少两种不同输入，不能混入手写静音循环、组合按键、负向拦截检查或重开。结局后的重开仍按原方案验收，不进对照。

整局对照把作者实测通关当作熟练参照，不假定它是最优解。随机路线只打乱原有动作的顺序，保持各时段的计划时长；挂机路线在相同开局后把输入换成等待。它们用同设备、同种子和同一版本，另占两页，至少为正式验收保留 6/12 页。真实帧时和浏览器调度仍可不同。一次乱序不是玩家群体模拟，观察期内未结束也不算输。

`diagnostics.decision_probe.trials.baseline` 保存三条路线的输入、结果、报告位置和 `strategy_signal`。开局不一致、控件不能操作、观测无效或种子不匹配时报告 `unverified`。两条获胜路线若有可比的 `progress` 字段，`progress_difference` 指向最早观测到差异的步骤。不要为了提高区分度破坏合理的替代解。对照不进入 `playtests`、QA 或交付分数。

开启 `agent.web_playtest_polish` 后，给核心动作加 `purpose="core"`、状态断言和 `burst=true`。`polish.burst.changed_pixel_fractions` 是四个取样时刻相对动作前的画面变化比例，`response_ms` 是探针观测到断言字段变化的时间，不是显示延迟。重点查看主体落点、变化是否仅在文字上、镜头或闪光是否遮住目标。若已有触区、布局等更具体的建议，连拍只补数值。改表现后重用同一种子、输入和断言检查玩法有无改变。查看拼图另需开启[主专家直接看图](visual-review.md#主专家直接看图)。

## 六款模板实测

用 Edge 无头浏览器跑 6 款内置模板 × 2 种设备 × 3 种走法，共 36 次。桌面键鼠与手机触控模拟的结果逐项一致。每行只是一款游戏的一个种子，双端不是两个独立玩家。[复跑脚本](../core/benchmarks/strategy-probe.py)

| 游戏 | 作者路线 | 乱序 | 挂机 |
| --- | --- | --- | --- |
| 果酱分拣 | 胜 | 负 | 仍在局中 |
| 花房管线 | 胜 | 胜 | 仍在局中 |
| 盐丘推箱 | 胜 | 仍在局中 | 仍在局中 |
| 灯阵校准 | 胜 | 无法验证 | 仍在局中 |
| 风渠守护 | 胜 | 负 | 仍在局中 |
| 冰湖滑行 | 胜 | 仍在局中 | 仍在局中 |

**花房管线**：按 1→4→7 旋转，通水格数为 2→4→5；反过来按 7→4→1，格数为 1→1→5。首步实机截图也分别显示 2 格与 1 格。两条路线都能解题；优化重点是让玩家看清未通水的管子已经转动，而不是只允许一种顺序。**灯阵校准**：重排后第一面板尚未解开，`#next-panel` 尚未出现。两端均不能执行下一步，这两次记作缺少可比结果，不算玩家失败。

从仓库根目录用 PowerShell 运行，每次选新目录：

```powershell
$out = '.validation/strategy-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
& .\.venv\Scripts\python.exe -B -X utf8 core/benchmarks/strategy-probe.py --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --output $out --seed 123
```

## 四组同题盲评

从 `core` 目录运行。以下每次 1800 秒、10 CNY **只是建表演示，不是费用预测或消费授权**。三个命令不启动其他 Agent、不采集账号、不运行提交的游戏。正式生成前需另行确定每次上限、总预算、网络与素材边界及测试设备。

```powershell
$python = '..\.venv\Scripts\python.exe'
$run = '..\.validation\product-trial'
$blind = '..\.validation\product-review'
& $python -B -m ruojing.product_comparison plan --output $run --seconds 1800 --cost 10 --currency CNY --repeats 2
```

先走一遍小规模流程时，在 `plan` 命令中加 `--case frozen-lake` 并把 `--repeats 2` 换为 `--repeats 1`，只建四行、三对。单题选择写入 `limits.json`，建包和计分都会重新核对题目及全部四组。题目不属于所选题集时拒绝建表。单题结果不代表十题胜率，也不能拿含若境专用验收契约的旧作直接参赛。

1. `prompts.json` 只有十道[现有题目](../core/benchmarks/web-quality-v1.json)的自然语言要求和同一交付格式，不给若境独有的观测字段、路线或答案。`runs.json` 随机排列若境、Codex、Claude Code、Gemini CLI 四组共 80 次任务。每次使用空目录和独立会话，禁止把其他作品透露给参赛方。
2. 每行键为 `<题目>-<轮次>-<产品>`。将可分发的纯静态站点放入 `$run/runs/<行键>/game/index.html` 及同级资源目录。只放公开游戏内容，管理员先检查署名、联网依赖及无关文件；自动盲序不会删除游戏内部品牌。不要附制作记录、配置或凭据。
3. 用独立测试员按实际控件实玩。`desktop`、`mobile` 各记录是否能开始、操作、完成和重开，`choice` 记录用户要求的取舍是否产生可观察后果，均为布尔值，不因缺少若境私有接口判失败。`evidence` 填验证记录或失败原因，`version`、`model`、`seconds`、`cost` 记录实际产品版本、模型、耗时、同币种合计费用。工具信任这些人工登记，不能独立核实费用。未知成本不能填 0 冒充已核实。
4. 提交写 `status="submitted"`；崩溃、中断、未交付写 `failed`，仍记录实际用量。未运行的 `pending` 或缺失的行会阻止建包。超时、超费用、任一实玩项失败均算未交付。双败平局；仅一方达标则该方胜；双方通过才进入玩家投票。

```powershell
& $python -B -m ruojing.product_comparison prepare --input $run --output $blind
```

只向评审分享 `$blind/review`，按 `pairs.json` 随机顺序和 A/B 槽位实玩。管理员保管 `blind-key.json`，将投票录入 `votes.json`，如 `{"pair-003":{"玩家甲":"A","玩家乙":"B","玩家丙":"tie"}}`。问「剩下三分钟你更想继续哪款？是哪次操作让你这样选？」不要向玩家展示模型、成本或内部验收结果。

```powershell
& $python -B -m ruojing.product_comparison score --input $blind
```

`results.json` 分产品报告交付量、超预算次数与成本，分别对三个对手统计全配对胜负平及 `both_playable` 子集。每对至少三名不同评审，过半才胜；少票不出该对手胜率。游戏内容发生变化会拒绝计分。此十题集用于先导验证，不能据此宣称全面领先。
