# 角色画布改进验证记录

日期：2026-11-04。入口：画布 **3D 节点 → 打开 3D 工作台 → 角色工作流**。

本轮覆盖参考图编辑输入、Meshy 多视图、局部返工、同尺度模型对比、比例编辑、Blender 实际检查与 GLB 交付包。使用方式见 [角色工作流](character-workflow.md)。

## 执行结果

| 检查 | 结果 | 范围 |
| --- | --- | --- |
| 后端工作流 / 服务回归 | 55 passed | 阶段确认、局部返工与外部交接、版本、比例保存、图片 / 3D 适配器、普通画布生成 |
| 远程任务恢复 / 服务状态 / 绑骨适配器回归 | 50 passed | 旧单图流程、多阶段任务回执、恢复后复用原任务、服务状态与绑骨接口 |
| 前端单元测试 | 10 passed | 阶段门槛、工作台恢复、同步播放、共同尺度、比例变换与撤销历史 |
| 网页生产构建 | 通过 | `tsc -b` 类型检查与 Vite 构建 |
| Edge 浏览器验收 | 11 项通过 | 生产 API、真实浏览器操作、桌面 / 600 px 窄屏布局；页面异常与控制台错误均为 0 |
| 本机 Blender 5.2.0 LTS | 通过 | 真实工程读写、比例变换、源文件保护、GLB 尺度、蒙皮及动作采样 |

两组后端测试共 **105 项通过**。两次 pytest 执行各有一条既有 Starlette / httpx 弃用提示，没有测试失败。

Blender 校准模型调整后的实际高度为 **1.8499999046325684 m**，原始工程 SHA-256 保持一致。`idle`、`walk` 各完成五帧采样；采样使用 glTF 的 Y 向上坐标，排除了导入器创建的骨骼显示辅助物。

## 运行命令

在 `core` 目录运行后端检查：

```powershell
python -m pytest tests/test_character_workflow.py tests/test_character_studio.py tests/test_character_improvements.py tests/test_model3d_providers.py tests/test_canvas_generation.py -q -p no:cacheprovider --basetemp .validation-character-upgrades-final-c
python -m pytest tests/test_remote_recovery.py tests/test_operation_status.py tests/test_model3d_rigging_api.py -q -p no:cacheprovider --basetemp .validation-character-provider-regression-d
```

在 `web` 目录运行前端检查：

```powershell
node --test tests/model-inspection.test.ts tests/character-workflow.test.ts tests/character-studio.test.ts
npm run build
```

在仓库根目录运行浏览器与真实 Blender 检查：

```powershell
node core/scripts/verify_character_workflow.mjs --studio
python core/scripts/verify_character_editing.py --output .validation/character-improvements-blender-final --blender D:/Blender5/blender.exe
```

本机 Edge 在文件沙箱内初始化超时；通过批准的本机执行权限完成了上述浏览器验收，没有改变浏览器安全设置。

## 本地证据

以下为本轮生成的本地文件，位于 `.validation`，不作为产品角色资产：

- [浏览器验收报告](../.validation/character-workflow-1793781268017/report.json)
- [同尺度模型对比截图](../.validation/character-workflow-1793781268017/08-synchronized-models.png)
- [比例编辑截图](../.validation/character-workflow-1793781268017/10-proportion-editor.png)
- [窄屏布局截图](../.validation/character-workflow-1793781268017/06-narrow-workflow.png)
- [真实 Blender 检查报告](../.validation/character-improvements-blender-final/report.json)

## 证据范围

浏览器测试使用隔离项目、明确标注的合成 GLB、脚本 Agent 和 Blender 通道适配器；它证明操作与状态衔接，不证明真实生成角色的美术质量。真实 Blender 检查使用简单校准几何和可打开的 `.blend`，证明文件与几何操作，不是对实际 AI 角色精修效果的展示。

参考图编辑和 Meshy 多视图通过离线 HTTP 传输测试验证实际图片字节、请求参数与任务恢复，**没有调用付费图片 / 3D 服务**。线上模型可用性、多视图角色一致性与真实生成质量尚未验证，使用前需配置相应服务。普通快速生成节点的输入规则保持原样。

本记录验证 GLB 流程。与 VRM 相关的覆盖仅包括分支扩展时清除旧 GLB 交付包、保留原版本下载记录；不将其他 VRM 功能计入本轮验证结论。
