# 角色外部渲染回传验收

2026-11-18，Windows。验收对象是合成校准角色：证明已确认 GLB 可在真实 UE 中布光出图、经工作台回传并进入游戏交付包，不评估角色美术质量。工作台不通过 MCP 拍这批图片，也不把预渲染灯光写回 DSL。

![从 UE 返回的三帧透明精灵图](character-external-atlas-20261118.png)

| 验证 | 结果 |
| --- | --- |
| UE 实机 | UE `5.8.4-58902052` 从交付 ZIP 加载相同 SHA-256 的 GLB，得到 10 个骨骼网格。固定正交相机，保持补光不变，主光强度由 0 调到 3；相同机位的 Alpha 逐像素一致，128 × 128 图上有 **3,174 个像素**的亮度差至少为 8。0°、25°、50° 三个机位的轮廓不同，输出分别有 3,182、3,824、3,422 个非透明像素。这是角色展示序列，不是 UE 动作播放验收。 |
| 工作台回传 | 快速路线在 Playwright 驱动的 Edge 中，从文件输入框乱序选择三帧，确认数字排序、上传、图集预览与清单下载。对每一格逐像素比较实际图集与原 PNG；重新导出 ZIP 后，GLB、PNG、JSON 的 SHA-256 均与各自记录相同。自由路线用三张合成 PNG 独立通过同一回传与下载路径。没有发起付费生成或 Blender 调用。 |
| 布局 | [桌面 1600 × 1050](character-external-desktop-20261118.png)；[手机 390 × 844](character-external-mobile-20261118.png) 中图集宽 345 像素，回传区横向溢出为 0。该项不代表整个流程已使用触屏执行。 |
| 兼容与失败 | API 测试验证透明度原样保留、不同动作各占一行、尾格透明、游戏导入生成同名 JSON；不接受伪 PNG、无透明背景、全空、尺寸不一致、非项目图片、超限或旧版本请求。两个文件任一被改，重新打包拒绝交付。重复请求不多登记；生成期间有并发修改则不发布图集。 |
| MCP 边界 | 已在 Edge 打开两份草稿：UE 预填回环 HTTP 地址；Unity Gateway 的本机命令留空，此时不能保存。默认关闭、不信任，不会因打开或取消草稿而连接编辑器。实机读取 UE MCP 工具目录的脚本已提供；本次启动审批未完成，不计为发现通过。没有对 Unity 编辑器做实机连接或渲染，也没有通过 MCP 调用场景编辑工具。 |

**本轮回归**：角色路线、导入修复和渲染专项 39 项通过；动作分支与 MCP 客户端、授权专项 23 项通过；前端 277 项通过，生产构建通过。后端全量 2,454 项通过、6 项跳过、1 项失败。唯一失败是 `test_auto_direct_web_keeps_changes_to_existing_files_local[False]`：新增网页任务提示词不再包含测试断言的原句。上一轮全量报告已出现相同失败，不计入角色功能通过项，也未改动这项无关测试。

原始证据在 `.validation/cr-ue3/proof.json`、`.validation/character-quick-1795010941294/report.json` 和 `.validation/character-free-1795009841615/report.json`。本次最终模型摘要为 `f958817623b51c34ea86894ef599c9ccd56a066245a2b0f25c76bc25d6590843`，上图 PNG 摘要为 `6e3caad8e0bf98881faf516539880b943bbaef85407cfefcb4b520ed5089b88e`。

## 复验

在仓库根目录使用 PowerShell。先运行一遍快速路线取得校准角色的 `character-delivery.zip`；脚本最后打印其所在目录。选择新的证据目录，不覆盖旧工程。

```powershell
cd web
npm.cmd run build
cd ..
node core/scripts/verify_character_routes.mjs
$delivery = Read-Host '刚生成的 character-delivery.zip 完整路径'
$editor = Read-Host '本机 UnrealEditor-Cmd.exe 完整路径'
.\.venv\Scripts\python.exe -B core/scripts/verify_character_unreal_render.py --editor $editor --delivery $delivery --output .validation/ue-render-repeat
node core/scripts/verify_character_routes.mjs --playwright --render-frames .validation/ue-render-repeat
```

`--playwright` 需要 Node 能解析 `playwright-core`，可用 `NODE_PATH` 指向已安装的 `node_modules`；不提供则走 Edge CDP，仍比对图集像素和 ZIP，但不做手机视口检查。要单独验证 MCP，可显式运行 `core/scripts/verify_character_unreal_mcp.py --editor <路径> --output <新的隔离目录>`。它只请求本机目录发现，不调用场景工具，不写入用户的扩展配置。
