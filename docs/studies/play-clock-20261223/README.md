# Play Lab 虚拟时钟试点

2026-12-23 · [真实时间记录](real.jsonl) · [虚拟时间记录](virtual.jsonl) · [同预算配对](pairs.jsonl) · [评测脚本](../../../core/scripts/benchmark_world_prediction.py) · [专项测试](../../../core/tests/test_play_lab_clock.py)

**三条固定路线在 60 Hz 虚拟时钟下都复现了起点和共同前缀。** 同机真实时间对照有 2/3 次起点漂移、8/12 次共同前缀漂移。虚拟时间分别为 0/3 和 0/12。雾潮是唯一进入独立复跑的路线，真实时间不一致，虚拟时间一致。本轮只验证这些版本和输入下的公开状态。保持严格签名，交付和锁定仍走真实时间试玩。

**在另外 15 组虚拟时钟配对里，排序将达标数从 2 组提高到 5 组。** 新增的 3 组来自同一条拾币路线的不同预算。邮差送达更多信件，仍未通关。建议继续保留原顺序为默认，优先增加独立关卡与种子验证收益。

后续[扩展评测与分桶旁路](../play-generalization-20261224/README.md)另测 4 张拾币地图、4 组邮差订单及雾潮的 10 种桶宽，结果与本轮分开统计。

## 六页旁路对照

每行先按真实时间、再按虚拟时间列数。两种时钟各自在新页面录制起点，随后独立重放同一条输入。比较的是**各自时钟内的复现**。没有要求虚拟页面与真实页面的状态相同。

| 固定路线 | 起点漂移 | 共同前缀漂移 | 独立复跑 | 真实时间候选首次不同的字段 |
| --- | ---: | ---: | --- | --- |
| 山间邮差 | 1/1 → 0/1 | 1/4 → 0/4 | 均未触发 | 第 2 步的 `tick` |
| DSL 拾币 | 1/1 → 0/1 | 4/4 → 0/4 | 均未触发 | 第 1 步的 `entities.0.pos.x` |
| 雾潮突围 | 0/1 → 0/1 | 3/4 → 0/4 | 漂移 → 一致 | 第 2 步的 `z`，其中一次还有 `particles` |

Windows，Edge 159.0.4402.78 无头模式。先跑虚拟时间，再跑真实时间。沿用[上轮固定输入、设备、种子和目标](../world-prediction-20261222/README.md#评测方法)。每种时钟、每条路线只跑一轮，先前的[按键等待试验](../play-timing-20261222/README.md)单独计量。三条路线的初态都一致。每次旁路决策均用当时的同一批历史重算原顺序，24/24 次输入相同。

每条候选都至少有一步相同输入。真实时间下邮差和拾币各有 1 条候选共享两步、3 条共享一步，雾潮 4 条都共享两步。虚拟时间下 12 条都共享两步。搜索会根据已有观测改变后续路线，因此分母中的候选不全是一一对应的输入。不能把这些共享起点的比较当成独立样本。起点重放与原录制不同会计入 `drift.seed`，候选能否确认仍由本轮起点、候选和独立复跑判定。

## 如何判断排序有没有帮助

另开临时工程，保留[原任务的输入、预算、独立目标和计时范围](../world-prediction-20261222/README.md#评测方法)。同一条路线的 3、5、6 页三档预算和三种模式共享一批新录制的虚拟预演。每次调用 `explore` 都复制工程，记录真实耗时。旁路复核及上面的六页对照不计入这批数据。三种模式各自在相同预算下比较，不能把本次用时和上次真实时间评测直接相减来估算加速。

| 模式 | 达标 | 页数 | 耗时，秒 | 建议换序 / 采用 / 回退 | 起点漂移 | 共同前缀漂移 | 独立复跑一致 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原顺序 | 2/15 | 60 | 305.903 | 未调用 | 0/15 | 0/40 | 5/5 |
| 旁路观察 | 2/15 | 60 | 323.402 | 11 / 0 / 29 | 0/15 | 0/40 | 5/5 |
| 按预测排序 | 5/15 | 58 | 299.364 | 8 / 8 / 25 | 0/15 | 0/35 | 8/8 |

45 次搜索都没有初态漂移。115 条候选全部有共同输入，18 次独立复跑均逐步一致。三条实时路线另录的起点摘要也与六页试点逐一相同。旁路与原顺序在 15/15 组的输入、状态摘要均相同，按当时历史重算的 40 次选路全部吻合。排序组比原顺序少用 2 页，耗时少 6.539 秒。其中雾潮每档的输入在三种模式间完全相同，排序与原顺序的合计耗时已相差 6.882 秒，单次测量不足以证明提速。

- **拾币**的排序组把 6 个候选中的第 4 项提前到第 2 页。向右 750 毫秒后把向下 500 毫秒改成向上 500 毫秒。第 3 页独立复跑，三档都满足胜利结算且得分至少为 1。原顺序和旁路均未达标。三个增益来自同一条输入，跨预算的完整输入和逐步状态摘要都相同。
- **邮差**的排序组最多送达 1、2、2 封，原顺序与旁路都是 0、0、0。消除共同前缀漂移后仍能看到这项进展，三种模式均未达到 3 封目标。
- **冰湖**桌面、触屏仍只有 6 页组达标。三种模式的输入一致。
- **雾潮**三档都找到了可复现的新状态，满足 Play Lab 的探索确认条件。没有候选同时满足跑动中、`tx = 0.6` 且 `x > 0` 的预设目标，均计未达标。原始行里的 `status` 与 `success` 需分开读。

配对结束后，在新工程单独用[真实时间普通试玩](coins-real.json)复核拾币。重新导出的版本、种子、设备与浏览器一致。用起点、向上候选和同输入复跑计算的完整操作摘要与三档排序记录相同。实测 `phase = over`、`result = win`、`states.score = 1`。此页没有加入配对、没有签署验收，也没有要求真实时间的每步坐标与虚拟页面完全相同。

## 哪些查询可能受益于坐标分桶

只统计旁路的 144 次通用一步查询。邮差的 5 次换序来自 QuickJS，拾币的 3 次来自 DSL，两者没有进入下表。

| 路线 | 未见输入 | 只有其他时长 | 同输入同时长，起点不同 | 其中仅差指定坐标 |
| --- | ---: | ---: | ---: | ---: |
| 冰湖桌面 | 0 | 8 | 40 | 离散格子 |
| 冰湖触屏 | 0 | 0 | 48 | 离散格子 |
| 雾潮 | 16 | 8 | 24 | 7 |
| 合计 | 16 | 16 | 112 | 7 |

雾潮的 **7/24** 次在去掉 `x`、`z` 后，其余严格签名与已有观测一致。5 次只有一份报告，2 次有至少两份。另 17 次还存在其他状态差异。上轮真实时间下的 0/14 与本轮 7/24 来自不同的实际搜索历史，不能逐条配对。去掉全部指定坐标给出的是可能覆盖的上限，尚未验证实际桶宽、同桶结果冲突或净收益。建议先做只读统计，分开核对车道和前进距离，不改变确认规则。

## 时钟如何接入

[浏览器驱动](../../../core/ruojing/playtesting.py)在页面游戏代码执行前注入仓库里的 [timeline.js](../../../core/ruojing/preview_assets/timeline.js)。只启用时钟和定时器队列。按键、鼠标、触摸仍由 CDP 派发，不合成 DOM 输入，不安装规则改写接口。原有种子控制 `Math.random`。资源加载、控件稳定检查、截图和超时保护继续使用真实时间，耗时统计也用真实时间。虚拟预演不生成混用两个时钟的 `input_intervals`。

资源就绪后推进 100 毫秒再读初态。左键点击后推进请求时长，按键按住到指定时刻再松开，每一步结束后都再推进 100 毫秒。按住组合键时沿用 100 毫秒前置时间。一次 CDP 请求最多推进 100 毫秒，内部按每秒 60 帧处理所有跨过的帧与定时器。每段核对游标和累计帧数，失败时停止该页。邮差两步在虚拟时间 400、2400 毫秒读状态，拾币在 950、1550 毫秒，雾潮在 310、710 毫秒。

只有本地评测显式传入同一时钟下的预演回执才会开启。虚拟录制、候选、复跑全部标为 `choice_preview`，与普通诊断历史隔离。每轮校验原报告和截图、版本、历史摘要及基线。虚拟探索与普通探索使用不同的结果文件，未向创作者 API 暴露开关。虚拟 `confirmed` 只表示该时钟下的独立复跑一致。它不能用来锁定、验收或证明实际帧率。临时工程结束后只留摘要。

时钟只替换主页面的 `performance.now`、`Date`、动画帧和 JS 定时器。浏览器事件自带时间戳、CSS 动画、音频设备、Worker 和异步资源完成时刻仍可能受真实时间影响。依赖虚拟定时器才能报告加载完成的页面可能超时。此试点不支持绝对定时输入、受控视觉场景、录制、连拍和交付断言。没有为这些情况放宽[状态签名](../../../core/ruojing/world/state.py)。

另用[三张独立页面](clock-audit.jsonl)检查实际动画帧回调及主页面创建的 `AudioContext`、`Worker` 和 `SharedWorker`。三张页面的输入及严格状态摘要均与未装探针的虚拟起点相同。三条路线均未观察到创建 Worker。下表计数按不同回调时间戳计算，最大相邻间隔均约 16.667 毫秒。

| 路线 | 回调帧数 | AudioContext 数 | 源码与实测 |
| --- | ---: | ---: | --- |
| 山间邮差 | 138 | 0 | [声音默认关闭](../../../core/ruojing/game_starters/tpl_00000000d311/game/src/audio.js)，点开始后[主循环](../../../core/ruojing/game_starters/tpl_00000000d311/game/src/main.js)才开始请求帧。 |
| DSL 拾币 | 93 | 0 | [每帧 50 毫秒上限](../../../dsl/src/gen/web.ts#L790)没有触发。首步横坐标约为 3，第二步纵坐标约为 −2。 |
| 雾潮突围 | 42 | 1 | [声音逻辑](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/audio.js)仍读取 `currentTime`。[玩法](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/rules.js)和[粒子](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/fx.js)使用各自的随机序列。此次公开状态可复现，声音时序未经验证。 |

## 复核

在仓库根目录用 PowerShell 复核已存结果，无需启动浏览器。第一条核对同版本、同浏览器、同种子和起点输入，并用摘要复算漂移。第二条汇总三种排序模式。旧配对中缺少时钟标记的行按真实时间处理，禁止混合汇总。

```powershell
$study = 'docs\studies\play-clock-20261223'
& .\.venv\Scripts\python.exe -B -X utf8 core\scripts\benchmark_world_prediction.py --compare-clocks "$study\real.jsonl" "$study\virtual.jsonl"
& .\.venv\Scripts\python.exe -B -X utf8 core\scripts\benchmark_world_prediction.py --summarize "$study\pairs.jsonl"
```

重新测量需要 Chromium 系浏览器、后端开发依赖及已构建的 DSL 编译器。下面的命令只写新文件。先比较三条路线，再单独重录历史跑配对。

```powershell
$run = Join-Path $env:TEMP ("ruojing-clock-" + [Guid]::NewGuid().ToString("N"))
$bench = 'core\scripts\benchmark_world_prediction.py'
& .\.venv\Scripts\python.exe -B -X utf8 -u $bench --cases courier coins fog --budgets 6 --virtual-clock --check-shadow "$run-virtual.jsonl"
& .\.venv\Scripts\python.exe -B -X utf8 -u $bench --cases courier coins fog --budgets 6 --check-shadow "$run-real.jsonl"
& .\.venv\Scripts\python.exe -B -X utf8 $bench --compare-clocks "$run-real.jsonl" "$run-virtual.jsonl"
& .\.venv\Scripts\python.exe -B -X utf8 -u $bench --virtual-clock --output "$run-pairs.jsonl"
```

本轮分批运行以下 11 个文件，按用例去重为 177 项通过、1 项跳过。本机无法创建符号链接，跳过的是 `test_profile_inventory_does_not_follow_links`。未运行全量后端。前四个文件合计 55 项，加上 `test_world_state.py` 的 12 项为 67 项。要查看独立页面的时钟探针读数，可在输出中查找 `CLOCK_AUDIT`。

```powershell
Push-Location core
try {
    $tmp = 'E:\vc' + [Guid]::NewGuid().ToString('N').Substring(0, 6)
    & ..\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -s -rs -p no:cacheprovider --basetemp $tmp `
        tests/test_world_prediction_benchmark.py tests/test_world_prediction.py tests/test_play_lab.py tests/test_play_lab_timing.py `
        tests/test_world_state.py tests/test_timeline.py tests/test_world_model.py tests/test_playtesting.py `
        tests/test_timed_playtesting.py tests/test_playtest_diagnostics.py tests/test_play_lab_clock.py
} finally {
    Pop-Location
}
```
