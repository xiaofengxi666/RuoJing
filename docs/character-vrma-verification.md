# VRMA 接入验证 · 2026-11-04

入口为画布 **3D 节点 → 3D 工作台 → 预览 VRM → VRMA 动作库**。快速工作台与角色工作流共用动作库和预览器，使用 `@pixiv/three-vrm-animation` 3.5.5。使用步骤见 [角色工作流指南](character-workflow.md#vrma-动作库)。

动作库接入后，已增加表情 / 视线导出、朝向 / 高度 / 脚底校正，以及将动作保存为新 Blender 工程和待验收版本。后续的真实文件与浏览器证据、153 项后端回归和 182 项前端测试见 [动作保存验证](character-motion-bake-verification.md)。下面保留动作库初次接入的验证记录，数量不与后续回归重复相加。

## 动作库接入时的验证

- 后端相关回归 **107 项通过**：新增 VRMA 格式与 API / Agent 工具、来源保护、导出复用、全部动作检查后再发布，以及既有角色流程、VRM、工作台、Blender、绑骨、3D 服务和画布生成。最终阶段提示调整后另复核相关 **30 项通过**，不重复计入 107 项。
- 前端相关回归 **23 项通过**：工作流门槛、任务恢复、同步时钟、比例编辑及画布生成。TypeScript 和生产构建通过。
- **真实 Blender 5.2.0 LTS**：从保存的着衣基础人形合成工程实际导出 `idle.vrma`、`walk.vrma`，文件包含真实骨骼采样，无网格或贴图；重新加载工程及角色进行交付检查。源 `.blend` 与已登记工程副本的文件摘要不变。
- **真实 Edge / Three.js**：同一动作在原角色和身高 1.35 倍、骨骼名字全部不同的角色上运行。0.25 秒时，hips 水平位移由约 **0.100 m** 缩放为 **0.135 m**；原角色和目标角色的腿部旋转均约 **0.220 rad**，与各自内置动作一致。
- **表情与物理**：STEP 旋转和 blink 表情保持阶跃；blink 关键帧实际达到 **0.8**，并作用到网格形态权重。暂停、手动表情覆盖及恢复不会清掉原动作表情。原地预览保留上下运动，关闭后恢复暂停帧的原始位移。VRMA 播放时摆动链仍有实际骨骼响应，运行时无 VRM / 动画绑定警告。
- **工作台 / 生产 API**：通过真实文件输入导入动作，保存独立项目资产；更换角色后复用选择；分别从 VRM 与实际 Blender 工程导出动作。整个角色工作流状态在导出前后完全一致；导出动作可下载并重新播放。
- **双窗口与界面**：同一 VRMA 在两角色间同步选择、播放、暂停和速度；移除后恢复模型自带动作。1600×1050 和 600×900 布局已检查，视角按钮与动画菜单分开，对比标题不覆盖控件，窄屏动作库显示完整表单。浏览器无未处理异常或控制台错误。
- 原有 VRM 流程另行复核：六阶段 GLB 实际验收、保留原版升级 VRM、MToon / 贴图 / 表情 / 物理播放、最终 Blender 检查、显式应用到画布、恢复旧版本及保留两份最终产物。

## 本机证据

- Blender 动作与角色：`.validation/vrma-real-full-v2/`，含 `.blend`、GLB / VRM、`idle.vrma`、`walk.vrma` 和 `report.json`。
- STEP 表情测试使用明确标注的 `expression-step.vrma`，是在真实导出动作上添加测试用表情与 STEP 曲线的独立合成文件。初次接入时仅用于播放验证；后续已用它验证真实 Blender 保存及表情曲线再导出，见动作保存记录。
- 最终构建的浏览器证据：`.validation/vrma-browser-1793785939173/`，含 `report.json`、快速工作台、双角色对比和窄屏截图。
- 原有 VRM 交付回归：`.validation/character-avatar-browser-1793785737410/`，含真实 Blender 最终检查、画布应用、版本回退及运行时报告。
- 后端测试：`core/tests/test_avatar_animations.py`；实际播放断言：`web/tests/vrma-runtime.ts`。

可在仓库根目录复现真实导出与浏览器验收：

```powershell
python core/scripts/verify_vrma.py --output .validation/vrma-real-full-v2 --blender D:/Blender5/blender.exe
cd web
npm run build
cd ..
node core/scripts/verify_vrma.mjs
node core/scripts/verify_character_avatar.mjs
```

浏览器脚本可通过 `RUOJING_PYTHON`、`RUOJING_BLENDER`、`RUOJING_BROWSER` 指定本机可执行文件；第一个参数可传已有的真实测试样本目录。使用隔离项目、端口和浏览器配置，不修改用户已有工程。

## 范围与限制

- 本轮使用明确标注的合成角色和动作，**没有调用付费图片、3D 或大模型服务**，不证明真实 AI 角色已达到 Charakuru 的造型或精修质量。
- 当前可导出人形旋转、hips 位移、可明确映射的表情与视线。导入的表情 / 视线需要目标角色的对应绑定；不明确的表情映射会报告原因。骨骼视线已在后续真实样本中验证，外部角色的不同表情式视线配置尚未全部验证。
- 当前支持独立 VRM Animation 1.0 的 LINEAR / STEP 采样。CUBICSPLINE、骨骼缩放、非 hips 位移与上级节点动画需要先烘焙为支持的动作。
- 预览本身不修改工程；点击「保存动作到 Blender」后会建立独立文件或新的待验收版本，并交付 Blender / GLB / VRM 和可选 FBX。VRMA 单独下载，未加入默认 GLB 游戏 ZIP，工作流仍需人工确认并显式应用。
- 已完成源码与网页构建；**未重新制作或发布桌面安装包**。
