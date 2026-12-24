# 雾潮突围 · 用操作历史重建首门加成

2026-12-24 · [原版记录](routes.jsonl) · [读取副本前保存的预测](forecasts.json) · [副本读数](probes.jsonl) · [核对结果](summary.json) · [重建实现](../../../core/ruojing/world_gate_history.py) · [复核脚本](../../../core/scripts/verify_fog_history.py) · [测试](../../../core/tests/test_world_gate_history.py)

**8 组新历史的决策时门值均重建成功，全部与浏览器内部读数精确相同。** 将换左或等待各自推演到过门当步，16 条分支的门值、选门和兵力均与浏览器相符。仅用决策时已有的门值计算收益，8 组中有 2 组会判错方向。两组在操作之后都还能继续向左门射击。

**保持精确状态验证，并保留完整操作历史。** 两条新路线在第 100 步的 24 个公开字段相同，继续向左 7 步后分别有 11 和 14 人，等待均为 12 人。继续用严格签名检查同一输入的复现。不同输入历史即使当前页面完全相同，也不能直接共用门值。

## 采集前固定的验证方案

使用[上轮首门试验](../fog-gate-20261224/README.md)的同版桌面模板，种子 17，640 × 400，Play Lab 60 Hz 虚拟时钟，游戏 30 个逻辑步/秒。下面 8 组历史都从新点击时长开始，上轮首门试验均在第 5 步后首次按方向键。新路线未使用上轮过门记录作为输入。仅验证本版第一道门。

每项数字是该次操作结束后的累计逻辑步。每个前缀分成向左和等时等待，均在第 107 步过门时结束。各用一张新页面，第二轮反序独立重放。另在临时副本为每条路线读取分支时和过门时的门值，要求每步公开状态都与原版一致。只允许读取，禁止设置内部状态。

| 组 | 历史 | 检验重点 |
| --- | --- | --- |
| plain | 开始 9，右 59，右 100 | 持续靠右 |
| prior | 开始 9，左 59，右 100 | 与 plain 比较早期射击 |
| late | 开始 9，左 59，右 102 | 加成已高但只剩 5 步 |
| grow | 开始 12，右 38 | 选择后仍能射击门 |
| edge | 开始 13，左 38，右 93 | 内部值接近取整边界 |
| boost | 开始 13，左 24，脉冲 38，右 93 | 与 edge 比较早期脉冲 |
| turns | 开始 8，右 25，左 42，右 55，左 69，右 99 | 多次往返 |
| active | 开始 8，右 35，脉冲 56 | 分支时脉冲仍有效 |

先用决策前完整输入和时钟重建加成，记录覆盖、弃权和与副本内部值精确相符的组数。再单独推演一次换左或等待到过门，比较门值、所选门、兵力及相对等待的差值。另记录只按分支时门值结算、忽略后续射击的误差。两条分支和独立复跑不作为更多独立历史。保留所有反例。

## 重建与验真如何分开

1. **原版核对。** Windows，Edge 159.0.4402.78 无头模式。原版共 32 页，16 次独立复跑全部一致。合并得到 38 个不同的非空输入前缀，共同前缀无漂移。每页在采集时核对回执、截图和输入，离线再核对版本、视口、时钟、采样时刻和[逐步严格签名](../../../core/ruojing/world_state.py)。未将复跑当成更多样本。
2. **历史重建。** [重建函数](../../../core/ruojing/world_gate_history.py)接收从点击开始至分支点的输入、虚拟采样时刻和各次公开状态。按[帧时钟](../../../core/ruojing/world_steering.py)保留余数，将方向键、等待和空格键映射到本版规则。QuickJS 从初始状态按原始顺序运行，逐个前缀运行两遍，轨迹摘要一致后读取 `gates[0].left.value`。按[页面精度](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/main.js#L389)比对坐标和其余规则可核对字段。粒子、画质、声音、音乐继续参加浏览器之间的精确比较。
3. **单次操作推演。** 重建当前值时不需要候选动作。若传入换左和等待，分别从同一历史重放，并各自多执行这一次动作。核对[过门事件](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/rules.js#L87)的索引、方向和前后人数。保存的预测中 `outcomes` 按换左、等待排列。推演不接收分支后的公开状态、内部读数或过门结果。
4. **独立读数。** 预测保存后，另开 16 页。仅在临时副本的入口追加一个只读函数，复制决策时和过门当步的内部状态。规则文件保持原样。逐步公开状态与原版完整相同，每组两个副本在分支前的内部状态摘要也一致。以副本中的数值核对重建，以原版的 `gatesPassed` 和 `squad` 核对所选门和兵力。每次离线复核也重算预测，与预存文件逐项比对。

## 8 组结果

表格仅为阅读缩短小数，核对使用 JSON 原始数值，未设置误差容限。两列门值均指左门的内部加成值。各组分支前都是 6 人，等待全部走右门，过门为 12 人。收益按换左后的兵力减去同组等待兵力计算。固定门值对照沿用相同的选门预测，仅忽略分支后对门值的影响。

| 组 | 决策步 | 决策时门值 | 换左过门时门值 | 换左实走的门 | 换左兵力 | 固定门值预测收益 | 完整推演收益 | 实测收益 |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| plain | 100 | 5 | 5 | 左 | 11 | −1 | −1 | −1 |
| prior | 100 | 8.6667 | 8.6667 | 左 | 14 | +2 | +2 | +2 |
| late | 102 | 8.6667 | 8.6667 | 右 | 12 | 0 | 0 | 0 |
| grow | 38 | 5 | 7.7333 | 左 | 13 | −1 | +1 | +1 |
| edge | 93 | 6.999999999999993 | 6.999999999999993 | 左 | 12 | 0 | 0 | 0 |
| boost | 93 | 8.2667 | 8.2667 | 左 | 14 | +2 | +2 | +2 |
| turns | 99 | 7.0667 | 7.0667 | 左 | 13 | +1 | +1 | +1 |
| active | 56 | 5 | 8.0667 | 左 | 14 | −1 | +2 | +2 |

覆盖 8/8，弃权 0。决策时门值吻合 8/8，过门时门值、侧别和兵力各吻合 16/16，收益吻合 8/8。固定门值对照的收益吻合 6/8。与等待相比，换左后兵力增加 5 组，持平 2 组，减少 1 组。

- **同一公开状态，不同历史。** `plain` 和 `prior` 的当前公开状态完全相同。分别在第 9 步后向右和向左，直到第 59 步后都按右键。早期射击留下了 5 与约 8.6667 的差别。两条历史的输入和规则轨迹摘要均不同。
- **同一加成，不同过门时机。** `prior` 还剩 7 步，进入左门。`late` 只剩 5 步，在第 107 步的横坐标为 0.07，已经走了右门。
- **相同起始加成，后续射击不同。** `grow` 和 `active` 分支时都是 5，两组向左后仍有机会射击门。`active` 在分支时还有 39 步脉冲。[开火规则](../../../core/ruojing/game_starters/tpl_00000000cb01/game/src/rules.js#L100)同时取决于所在侧、敌群、射程和脉冲。这两组若直接沿用当前加成，都会把正收益判断成负收益。
- **取整边界。** `edge` 在过门时的原始值略小于 7，向零取整只增加 6 人。`boost` 在相同换道时刻之间增加了一次脉冲，实际增加 8 人。两组进入的都是左门。

## 边界

仅覆盖本版桌面首门、种子 17、640 × 400 和虚拟时钟。安装版和模板各核对完整文件版本，安装版多 3 个随项目分发的 Three.js 文件，其余 27 个文件相同。时钟、版本、历史、输入映射、状态和步数无法核对时弃权。候选须在过门当步采样。没有放宽位置容差或改变既有状态签名。

这 8 组是预先选定的条件对照，部分前缀共享。浏览器与 QuickJS 使用同一份规则源码，结果支持这版的输入映射和历史重建，不能外推为跨游戏准确率。没有接入默认排序、路线拼接、确认、体验锁或交付验收。临时工程保留在测量期间，存档只有公开状态、关键内部读数和摘要，无法仅凭这些文件重新观察原页面。

## 复核与重跑

在仓库根目录用 PowerShell 执行。以下命令仅读取存档并重跑 QuickJS，标准输出应与[汇总](summary.json)一致。

```powershell
$study = 'docs\studies\fog-history-20261224'
$scriptPath = 'core\scripts\verify_fog_history.py'
& .\.venv\Scripts\python.exe -B -X utf8 $scriptPath --routes "$study\routes.jsonl" --forecasts "$study\forecasts.json" --verify "$study\probes.jsonl"
```

重新采集时沿用上面的脚本变量，先录制未改动的原版，再生成预测，最后运行只读副本并核对。输出文件只能新建。

```powershell
$run = Join-Path $env:TEMP ('rj-history-' + [Guid]::NewGuid().ToString('N'))
& .\.venv\Scripts\python.exe -B -X utf8 -u $scriptPath --output "$run-routes.jsonl"
if ($LASTEXITCODE -ne 0) { throw '原版预演未完成' }
& .\.venv\Scripts\python.exe -B -X utf8 -u $scriptPath --routes "$run-routes.jsonl" --forecasts "$run-forecasts.json"
if ($LASTEXITCODE -ne 0) { throw '门值重建未完成' }
& .\.venv\Scripts\python.exe -B -X utf8 -u $scriptPath --routes "$run-routes.jsonl" --probe "$run-probes.jsonl"
if ($LASTEXITCODE -ne 0) { throw '副本测量未完成' }
& .\.venv\Scripts\python.exe -B -X utf8 $scriptPath --routes "$run-routes.jsonl" --forecasts "$run-forecasts.json" --verify "$run-probes.jsonl"
```

本轮在 `core` 下分两批跑过 13 个原有测试文件和 1 个新增文件，185 + 22 项共 **207 项通过**，有 1 条 Starlette 测试客户端依赖弃用提示。另复核上轮首门 52 页、换道 46 页和边界干预 12 页。没有运行完整后端、前端套件或真实时间交付验收。

```powershell
Push-Location core
try {
    $tmp = 'E:\fh' + [Guid]::NewGuid().ToString('N').Substring(0, 6)
    & ..\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -p no:cacheprovider --basetemp $tmp `
        tests/test_world_prediction_benchmark.py tests/test_world_prediction.py tests/test_play_lab.py tests/test_play_lab_timing.py `
        tests/test_play_lab_clock.py tests/test_world_state.py tests/test_world_prediction_expansion.py tests/test_world_rule_evidence.py `
        tests/test_world_experiments.py tests/test_world_steering.py tests/test_web_rule_simulation.py tests/test_rule_batch.py `
        tests/test_world_gate.py tests/test_world_gate_history.py
} finally {
    Pop-Location
}
```
