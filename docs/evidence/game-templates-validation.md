# 创作模板验证记录 · 2026-11-04

本轮验证第一期「保存为模板 → 首页创作库 → 独立新项目」及现有 Skill 候选流程的接入，未重建桌面安装包。

## 后端

在 `core` 目录运行：

```powershell
python -B -m pytest tests/test_game_templates.py tests/test_examples_community.py tests/test_creation_delivery.py tests/test_skill_distill_usage.py tests/test_workspace_runtime.py tests/test_history.py -q --basetemp=.pytest-game-templates-regression-v1 -p no:cacheprovider
```

结果：**52 passed**。包括 11 项新模板测试，覆盖固定源文件、源项目修改与删除后的复用、技能版本冻结、已验收来源筛选、过期版本冲突、独立复制、Web 试玩、Godot 引擎信息保留、AI 草稿及调用账本、移除模板不影响项目、复制失败清理。Godot 测试只验证工程复制与元数据，不代表已运行 Godot 引擎。

## 前端与浏览器

`npm --prefix web run build` 通过 TypeScript 检查和 Vite 生产构建。

使用本机 Chromium 执行 `core/scripts/verify_templates_ui.mjs`，以下流程通过：

1. 在生产界面选择已验收版本，生成可编辑模板草稿；提炼 Skill 并保存候选，原项目已启用技能数量不变。
2. 保存含选定 Skill 的模板，在首页看到创作库卡片，并试玩固定副本；试玩不增加项目。
3. 填写新名称、主题及补充要求后创建独立工程；输入框包含改造要求，没有自动提交模型制作；复制的技能归属新项目，初始版本未继承验收通过状态。
4. 390 × 844 手机布局无横向溢出，弹窗及按钮位于视口内，Esc 可关闭弹窗。浏览器没有脚本异常或 console error。

最终本机证据目录为 `.validation/templates-ui-1793786008201/`，包含 `report.json`、桌面模板编辑和创作库截图、桌面及手机复用窗口截图。已逐张检查模板说明页和手机复用窗口的实际渲染。

受限执行环境中的浏览器子进程未能启动；经执行权限批准后，在沙箱外使用独立浏览器资料目录完成相同脚本。该脚本使用临时项目、明确标注的合成来源验收记录及受控模型，未读取现有用户项目，未调用真实生成模型或进行在线发布。验证证明操作流程和数据隔离行为，不证明真实模型提炼质量或跨游戏泛化效果。
