# VRM 工作台整合验证 · 2026-11-04

本轮在已完成的六阶段工作台上增加可选 VRM 阶段，并与另一轮的参考图编辑、多视图输入、局部返工、比例编辑、同步对比和真实 Blender 检查整合。保留 `delivery` 作为 GLB/VRM 格式选择，`delivery_package` 作为原有 GLB ZIP 的下载记录。

## 已验证的结果

- 后端相关回归 **85 项通过**：角色流程、工作台、改进功能、VRM、3D 服务、绑骨、Blender 后端、建模与画布生成。
- 前端相关测试 **15 项通过**：阶段门槛、任务恢复、同步时钟、比例变换、撤销与画布生成；TypeScript 和生产构建通过。
- **真实 Blender 5.2.0 LTS**：生成明确标注的着衣基础体测试角色，包含 15 个人形骨骼、带权重的配饰链、blink/aa 形态键、内嵌棋盘格贴图及 idle/walk 动作。导出 GLB → VRM，重新实际加载；工程、贴图、UV、打包资源、尺度、脚底、权重及两个动作采样均通过。原 `.blend` 和 GLB 二进制几何保持不变。
- **真实 Edge + three-vrm 3.5.5**：载入 5 个 MToon 材质并解码内嵌贴图；blink/aa 改变实际网格的形态权重，walk 改变实际人形骨骼。轻推后 30 帧内的摆动峰值约 **0.606 rad**，关闭物理时旋转变化为 **0**；VRM 加载没有警告。
- **生产工作流 API + 浏览器操作**：完成六阶段 GLB 检查 → 在界面填写作者与使用条件 → 保留原版并升级七阶段 → VRM 登记与预览 → GLB/VRM 同步动作、慢速播放及骨架 → 真实 Blender 最终检查 → 人工确认 → 显式应用 VRM 到画布 → 恢复原 GLB 版本，同时保留两个最终产物。
- **界面**：1600×1050 与 600×900 截图已查看。表情与物理面板可以收起，完整角色仍可查看；浏览器没有未处理异常或控制台错误。

## 本次证据

- Blender 文件、配置与检查报告：`.validation/character-avatar-real-textured/`。
- 浏览器检查与运行时数值：`.validation/character-avatar-browser-1793783010367/report.json`。
- 桌面对比：`.validation/character-avatar-browser-1793783010367/01-vrm-comparison.png`。
- 最终交付：`.validation/character-avatar-browser-1793783010367/02-vrm-delivery.png`。
- 窄屏：`.validation/character-avatar-browser-1793783010367/03-vrm-narrow.png`。

测试服务只监听本机，数据写入独立测试目录，没有修改用户的角色工程。首次受限环境启动 Edge 的调试连接超时；最终验收在获准的本机进程环境中完成。测试中的阶段确认均针对明确标注的合成样本，不是用户对实际角色效果的确认。

## 重现

```powershell
python core/scripts/verify_character_avatar.py --output .validation/character-avatar-real-textured --blender D:/Blender5/blender.exe
cd web
npm run build
cd ..
node core/scripts/verify_character_avatar.mjs
```

浏览器脚本可使用 `RUOJING_PYTHON`、`RUOJING_BLENDER`、`RUOJING_BROWSER` 指定本机路径，第一个参数可指定已有的真实 Blender 测试目录。单元测试使用 `core/tests/test_character_avatar.py`，不依赖 Blender。

## 尚未验证或实现

- 没有调用付费图片、3D 或大模型服务；没有完成真实参考角色的 AI 制作与美术验收。这些结果证明功能与交付链路可运行，不能证明达到 Charakuru 展示角色的质量。
- 此轮 VRM 1.0 导出验证覆盖当前配置支持的人形、形态键、MToon、弹簧链与球形碰撞体。当时未包含 VRMA；后续接入与验证见 [VRMA 验证记录](character-vrma-verification.md)。胶囊碰撞体和所有外部 VRM 扩展的通用校验仍未实现。
- Blender 检查实际几何、源工程和动作，不代替 VRM 运行时的材质、表情与摆动物理播放验收。
- 默认 GLB 游戏 ZIP 保留原行为；VRM 版本提供冻结模型、Blender 工程及检查报告的独立下载。
- 已完成源码修改与网页构建，未重新制作或发布桌面安装包。
