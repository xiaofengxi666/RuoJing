# VRMA 动作保存与优化验证 · 2026-11-04

入口：画布 **3D 节点 → 3D 工作台 → 预览 VRM → VRMA 动作库 → 保存动作到 Blender**。使用说明见 [角色工作流指南](character-workflow.md#将预览动作保存到工程)。

## 完成与验证

- **工程保存**：选择 VRMA 片段、朝向、hips 高度、原地运动和脚底校正后，保存独立 Blender 工程、GLB、内嵌动作的 VRM 和可选 FBX；保留来源与已有动作。保存进度、文件和检查报告可以重新打开查看。
- **工作流**：动作保存建立新的 VRM 阶段分支，保留前六阶段确认和原最终模型。新分支必须重新人工验收，再应用到画布；恢复原版会保留两份交付物。普通交付重查保留逐格式动作误差、采样设置和来源摘要，不能覆盖失败的动作检查。
- **表情与视线**：逻辑控制曲线与唯一可逆的形态键绑定可导出为 VRMA；不明确的绑定给出原因。实际 Blender 保存后的 STEP 表情、视线曲线分别从 VRM 与工程再次导出，重新播放后与采样一致。
- **后端回归：153 项通过**。覆盖 VRMA、动作保存任务、请求复用、文件来源变化、工作流新版本与回退、失败动作的确认门槛、视线配置，以及既有角色工作台、Blender、绑骨、模型检查与 3D 服务。仅有一条已有的 Starlette 测试客户端弃用提示。
- **前端测试：182 项通过**，TypeScript、Vite 生产构建和离线采样组件构建通过。Three / Pixiv 完整许可证随采样组件分发；Python 包数据与桌面暂存脚本包含相关文件。
- **真实浏览器与生产 API**：独立工程保存、文件下载入口、后台状态、新版本、人工作业确认、显式应用到画布、恢复旧版本均通过。1600×1050 与 600×900 截图已检查；展开的动作名称、工程来源、帧率和导出表单无横向溢出，无浏览器异常或控制台错误。

## 真实文件与播放比对

使用本机 **Blender 5.2.0 LTS**、Node.js 和 Edge；所有角色均为明确标注的着衣合成校准几何。不是 AI 生成角色质量实测。

| 样本 | 检查重点 | 结果 |
| --- | --- | --- |
| `expression` | 对应 Blender 工程、STEP 眨眼 / 张嘴曲线、近阶跃边界采样、原有动作保留 | 73 个时刻；BLEND / GLB / FBX 重开通过；VRM 与工程再导出 VRMA 通过 |
| `corrected-tall` | 身高 1.35 倍、不同原骨骼名、从 VRM 建工程、朝向 35°、hips 下移 0.03 m、原地运动与脚底 IK | 49 个时刻；4 个实际识别的接地区间；三种文件重开通过 |
| `gaze` | 添加真实双眼骨骼和骨骼式 lookAt 配置、视线曲线保存及再次导出 | 73 个时刻；三种文件重开通过；VRMA 视线轨道与播放通过 |

原始 walk 校准动作的接地区间太短，因此脚底检查另用明确标注的 `grounded-slide.vrma`：移除 hips 上下浮动，构造足够长的接地滑动片段。断言必须识别出接地区间，避免把“未执行脚底校正”当成通过。它不代表自然走路的最终视觉质量。

离线采样与浏览器共用官方重定向、校正和表情运行时。浏览器分别播放内嵌动作、再导出的 VRMA，以及原始 VRMA 加实时校正，逐时刻对比骨骼、形态键和视线；还检查暂停姿态不会累积偏移。三种模式均通过，运行时无绑定警告。

交付文件重新加载后的容差为位置 **2 mm**、旋转 **0.5°**、形态键 / 控制曲线 **0.015**，最多检查 121 个时刻。检查期间与发布前核对交付文件摘要，并核对源模型、动作和工程未改变；原文件字节不被替换。

## 本机证据

- 基础角色与动作：`.validation/vrma-real-full-v2/`。
- 三组真实文件：`.validation/motion-bakes-real-c/`，包含 `report.json`、各组 `job.json`、`samples.json`、`.blend` / GLB / VRM / FBX 及两种来源的 VRMA。
- 最终构建的浏览器验收：`.validation/motion-bakes-browser-1793790774488/`，包含 `report.json`、`server.log`、独立工程保存、待验收版本及完整窄屏表单截图。该验收也通过当前生产 API 执行真实 Blender 保存和交付检查。
- 后端测试：`core/tests/test_avatar_motion_bakes.py`、`test_avatar_animations.py`、`test_character_avatar.py`；播放断言：`web/tests/motion-bake-runtime.ts`。

在仓库根目录复现真实文件与浏览器验证，输出目录请使用新的名称以保留旧证据：

```powershell
cd web
npm run build
cd ..
python core/scripts/verify_motion_bakes.py --fixtures .validation/vrma-real-full-v2 --output .validation/motion-bakes-check --blender D:/Blender5/blender.exe --node D:/dev/Nodejs/node.exe
node core/scripts/verify_motion_bakes.mjs .validation/vrma-real-full-v2 .validation/motion-bakes-check
```

尚无基础样本时，先按 [VRMA 验证记录](character-vrma-verification.md) 生成。浏览器脚本支持 `RUOJING_PYTHON`、`RUOJING_BLENDER`、`RUOJING_BROWSER`；使用独立项目、端口和浏览器配置。源码依赖已安装时，后端回归可以在 `core/` 运行：

```powershell
python -X utf8 -m pytest -q tests/test_avatar_animations.py tests/test_character_avatar.py tests/test_avatar_motion_bakes.py tests/test_character_workflow.py tests/test_character_studio.py tests/test_character_improvements.py tests/test_modeling.py tests/test_rigging.py tests/test_model_validation.py tests/test_blender_backend.py tests/test_blender_rt.py tests/test_blender_gui.py tests/test_model3d_rigging_api.py tests/test_model3d_providers.py --basetemp .validation-motion-check -o cache_dir=.validation-motion-bake-cache
```

前端回归在 `web/` 运行 `npm test`。

## 当前限制

- 保存需要 Blender **4.4+**，支持 24 / 30 / 60 fps，最长 120 秒、最多 16,000 个采样时刻。实际整体验证使用 Blender 5.2.0 LTS；未逐版本测试所有 Blender 版本。
- 对应 `.blend` 需要匹配当前模型的静止骨架；存在活动约束 / 驱动器时需要预烘焙，或选择从 VRM 建立工程。不改动正在打开的 Blender 场景。
- 脚底校正为启发式两骨 IK；未识别接地或超出可达范围时提示。文件重开和有限时刻比对不能证明外观、接地质量或不存在穿插。
- VRM 保留实时弹簧物理；Blender / GLB / FBX 中可保存固定采样的配饰运动。VRMA 不包含通用配饰骨骼或布料模拟。播放速度、临时手动表情和交互拨动不写入动作。
- BLEND / GLB / VRMA 在适用通道保留显式 STEP；FBX 在阶跃前增加密集线性采样，任意外部引擎的插值行为仍需复核。
- 真机样本验证了骨骼式 lookAt，尚未覆盖所有外部表情式视线配置。含重叠、二值或不一致形态键绑定的导出会明确报告限制。
- **未调用付费 AI 服务，未重新制作或发布桌面安装包**。这些测试验证软件流程与文件一致性，不证明真实生成角色已达到 Charakuru 的美术效果。
