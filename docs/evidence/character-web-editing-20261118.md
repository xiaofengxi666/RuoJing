# 快速 / 自由路线：网页拼装与比例写回

2026-11-18，Windows。仅使用合成几何与本机工具；没有购买生成、绑骨或动作服务。此记录与[此前全部外部回填的浏览器验收](character-tool-independent-20261117.md)分开。

| 验证层 | 已观察的结果 |
| --- | --- |
| 角色后端 | 57 项通过。快速和自由均从确认的头身候选拼装、保存比例，再用合成蒙皮夹具继续到最终 ZIP；验证来源工具、历史摘要和重复请求。未勾选运动中的头颈接缝时，即使测量通过也拒绝最终确认。 |
| three.js 与 Python | 实际 `GLTFLoader` 和工作台的变换函数在 Node 中载入不同贴图的头、身合成 GLB，嵌套选择头组与子部件，调整到 1.85 m。240 个顶点逐个对照，最大空间误差 0 m；草稿与重载文件的尺寸均为 `[1.4354639421, 1.85, 0.7711300531]` m。此项对照几何，不包含 GPU 或纹理显示；内嵌贴图字节、材质引用与 UV 由后端另测。 |
| Blender 对照与精修 | Blender 5.2.0 LTS 和 Python 读取同一份网页写回的静态校准 GLB：Python 高 1.85 m，Blender 高 1.8499999046 m，脚底均为 0；三轴边界及尺寸最大差 `9.54e-8 m`。实际精修 `.blend` 读写、源文件保护及 `idle` / `walk` 各 5 帧深检查也通过。本机原始报告：`.validation/character-editing-parity-20261118/report.json`。 |
| Web / 共享模块 | 前端 275 项通过，生产构建通过。动作合并、精灵图和视觉审阅相关 49 项通过，另有 1 项本机 Edge 实测：无 Blender 时合并合成动作文件、渲染四视图和 13 帧精灵图，检查逐帧变化、透明度、脚底锚点与根位移。共享试玩探针和引擎执行的非真实浏览器回归 33 项通过；共享探针的截图 / 固定种子用例在沙箱内失败，获准转到本机 Edge 后 1 项通过。这些不是完整后端套件结果。 |
| 快速路线整链 | 本机 Edge 真实点击 `manual:web`，拼装后高 1.675 m，调整头部、偏移和身高后，网页预览、后端写回、文件重载高度均为 1.85 m，误差 0 m。继续回填合成蒙皮资产、播放 `idle` / `walk`、检查并确认、导出 ZIP、显式应用到画布。无 JavaScript 异常或控制台错误。报告：`.validation/character-quick-1794991786020/report.json`。 |
| 最终布局与参数回显 | Playwright 在真实 Edge 上只读打开有既有拼装记录的另一演示项目，实际读取到头部占比 26%、Y 偏移 −0.025 m。桌面 1600 × 1050、手机 390 × 844 的正侧面轮廓均非空且无边缘裁切。采样到 128 像素高比较：桌面 1732、手机 1702 个像素改变；手机画布宽度超过视口的 85%。无页面异常，工作流前后相同；唯一控制台错误来自探针主动禁止的画布自动保存 PUT。报告：`.validation/character-preview-20261118/read-only-1794993389238/report.json`。见[桌面截图](character-web-assembly-desktop-20261118.png)及[手机截图](character-web-assembly-mobile-20261118.png)。 |
| 自由路线整链 | 最终构建在真实 Edge 中手动选择网页工具；拼装参数回显、三轴尺寸对照、实际 `idle` / `walk` 播放、最终检查、导出 ZIP 和应用到画布均通过，身高误差 0 m。无 Blender / 付费调用，无页面异常与控制台错误。报告：`.validation/character-free-1794993662429/report.json`。 |
| 精修 Studio | 原精修工作台的 11 项浏览器检查通过，含逐项授权、独立工程回填、比例撤销 / 重做、最终 Blender 报告门槛、工程随 ZIP 交付、版本恢复与窄屏。无页面异常和控制台错误。此处 Blender 通道为模拟，真实 Blender 文件读写另见上面的校准验收。报告：`.validation/character-workflow-1794993789256/report.json`。 |

## 复验

从仓库根目录执行（每次 pytest 使用新的、短的临时目录）：

```powershell
cd core
..\.venv\Scripts\python.exe -m pytest tests/test_character_web_editing.py -q --basetemp=E:\2\RuoJing-main\.test-tmp-web -p no:cacheprovider
..\.venv\Scripts\python.exe scripts/verify_character_editing.py --output ../.validation/character-parity-repeat --blender D:/Blender5/blender.exe
cd ..\web
npm.cmd run build
npm.cmd test
cd ..
$env:RUOJING_PYTHON = (Resolve-Path '.venv/Scripts/python.exe').Path
node core/scripts/verify_character_routes.mjs
node core/scripts/verify_character_routes.mjs --free
node core/scripts/verify_character_workflow.mjs --studio
```

两条无 Blender 路线还可加 `--playwright`。需要可解析的 `playwright-core`（或将其所在的 `node_modules` 目录设置为 `NODE_PATH`）和本机 Edge / Chromium；可用 `RUOJING_BROWSER` 指定可执行文件。此模式只允许测试页访问当前本地服务，检查桌面与 390 × 844 窄屏上的画布像素、边缘裁切和正侧面变化，成功后保存截图与 `report.json` 到独立 `.validation/character-*` 目录。

## 限制

静态模型比例误差和自动动作采样不能证明实际角色没有头颈开缝、穿插或权重问题。真实 Tripo/Meshy 质量、压缩网格的离线解码、外部引擎出图回传和一键修复均未在此验收。精修的 `.blend` 与 Blender 深检查门槛没有降低。
