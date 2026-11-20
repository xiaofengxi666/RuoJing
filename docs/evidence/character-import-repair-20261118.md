# 外部 GLB 导入修复验收

2026-11-18，Windows。用合成的蒙皮角色模拟外部工具导出的厘米、Z 向上、脚底悬空及非标准剪辑名。以下验证的是回到工作台后的文件处理，不是 UE / Unity 导出器实机验收。

| 验证 | 结果 |
| --- | --- |
| 登记前诊断 | Edge 中同一个文件列出单位、轴向和动作名三项修复。`Walking` 唯一对应 `walk`，`Take 001` 不会被猜成 `idle`；手选之前修复按钮不可用。见[登记前的诊断与动作选择](character-import-check-20261118.png)，图中间是此前登记的模型，右栏是新导入文件的实测。 |
| 修复后交付 | 快速和自由路线均新增第 3 次尝试，前两次尝试不变。重载的 GLB 与 Python 测得的尺寸均约为 `1.089922 × 1.850000 × 0.541376 m`。动作阶段直接选上一步确认的修复件，播放 `idle`、`walk`，完成勾选、导出 ZIP 并显式应用到画布。两份 ZIP 内 `character.glb` 的 SHA-256 均与修复记录一致；文件选取器模拟，无付费调用。见[修复后的预览与验收记录](character-import-repaired-20261118.png)。 |
| 桌面与手机预览 | 快速路线的 Playwright 检查在 1600 × 1050 和 390 × 844 两种视口验证拼装比例预览非空、无边缘裁切。切换正面 / 右侧，以 128 像素高采样分别有 1770、1736 个像素改变。此项检查的是画布，不是对手机完成全流程的声明。 |
| Blender 独立对照 | 另一份合成模型同时引入四类错误，其中脚底偏移 0.370 m。修复前后核对导入文件 SHA-256。用 Blender 重新导入修复件，与 Python 静止边界的最大差为 `4.77e-7 m`；与未引入错误的模型对照，`idle`、`walk` 各 5 个采样帧的边界最大差也为 `4.77e-7 m`。 |
| 来源与历史 | API 回归覆盖精修路线、当前阶段较早的 Blender 产物、非 Blender 工程未同步提示、来源工具不一致、旧文件摘要不一致及重复请求。修复必须另存，不覆盖工程，不自动确认阶段。 |

本机原始报告在 `.validation/character-quick-1795006139338/report.json`、`.validation/character-free-1795006142962/report.json`、`.validation/character-import-parity-rj18/report.json`。两份浏览器报告的 `deliveredRepairSha256` 均为 `f958817623b51c34ea86894ef599c9ccd56a066245a2b0f25c76bc25d6590843`。截图与复验脚本随仓库保存，临时工程与 GLB 不入库。

## 如何复验

从仓库根目录在 PowerShell 中执行。`--basetemp` 使用新的短路径；Blender 和浏览器路径按本机安装位置调整。

```powershell
cd core
..\.venv\Scripts\python.exe -m pytest tests/test_character_repair.py -q --basetemp=../.rjcheck1 -p no:cacheprovider
..\.venv\Scripts\python.exe scripts/verify_character_editing.py --output ../.validation/character-import-repeat --blender D:/Blender5/blender.exe
cd ..\web
npm.cmd test
npm.cmd run build
cd ..
node core/scripts/verify_character_routes.mjs --playwright
node core/scripts/verify_character_routes.mjs --free
```

`--playwright` 需要 Node 能解析 `playwright-core`；也可通过 `NODE_PATH` 指向已有的 `node_modules`。省略此参数会用本机 Edge 的 CDP 驱动走同一流程，但不做桌面 / 手机像素比较。

角色朝向、穿插和实际引擎中的动画质量仍须人工检查。这次导入修复使用的是合成导出错误，没有在 UE / Unity 真机导出模型或调用 MCP。后续对 UE 真机布光、PNG 序列回传和交付包的独立验证见[外部渲染验收](character-external-render-20261118.md)。
