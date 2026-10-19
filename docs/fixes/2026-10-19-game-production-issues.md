# 若境游戏制作问题修复总结

## 修复日期
2026-10-19

## 问题描述

若境在制作网页游戏时遇到三类问题：

1. **资源加载失败**：index.html 的 importmap 引用外网 unpkg.com 的 three.js，试玩环境无外网访问导致模块加载失败
2. **3D建模师角色缺少写文件权限**：无法创建 MODEL_NOTES.md 等协作文档
3. **输出长度截断**：大文件一次性写入导致模型回复超出长度限制，工具调用未执行

## 修复内容

### 1. 3D 建模师添加文件写入能力

**文件**：`core/ruojing/roles/modeler.md`

**变更**：在 `tools` 列表中添加 `write_file`

```yaml
tools: [read_project, read_file, write_file, list_assets, ...]
```

**测试结果**：✅ 加载成功，modeler 现在拥有 write_file 权限

### 2. 明确 Web 游戏必须本地化 three.js

**文件 A**：`core/ruojing/engines/guides/web.md`

**变更**：重写 "3D (three.js)" 章节，明确两种离线方案：
- 方案 A：用 `import_asset` 导入 three.js 到 `assets/lib/`，配置相对路径 importmap
- 方案 B：用原生 WebGL2 自建渲染器

**文件 B**：`core/ruojing/roles/web_engineer.md`

**变更**：第 13 行改为明确禁止 CDN：
```markdown
- 2D 使用 Canvas 2D，3D 必须本地化 three.js（用 import_asset 导入库文件到 assets/lib/ 并配置相对路径 importmap）或自建 WebGL2 渲染器。试玩环境禁止访问外网，不得使用 unpkg.com 等 CDN。
```

### 3. 强化大文件分段写入指导

**文件**：`core/ruojing/roles/_shared.md`

**变更**：在第 8-9 行之后添加新段落：
```markdown
- **大文件写入策略**：单次 write_file 或 edit_file 参数过长会导致回复被截断、工具调用不执行。遇到长文档（>500 行）或大量代码时，分多步写入：第一步用 write_file 创建骨架（frontmatter + 章节标题 + 关键框架），后续步骤用 edit_file 逐段补充内容。每次回复只做一小步，避免超出输出长度限制。
```

**已有机制**：`agent.py` 的 NUDGES 已有 "model_length" 提示，这次补充了预防性指导

### 4. 创建项目记忆

在 `.claude/projects/.../memory/` 创建三个记忆文件：

- `web-three-offline.md`：试玩环境禁外网的问题根因和解决方案
- `modeler-write-permission.md`：建模师新增 write_file 权限的变更记录
- `large-file-strategy.md`：大文件分段写入的方法论

并更新 `MEMORY.md` 索引。

## 预期效果

1. **3D 建模师**现在可以直接创建 MODEL_NOTES.md、材质规范等协作文档，不再需要通过 post_note 让其他角色代写
2. **Web 工程师**在制作 3D 游戏时会主动本地化 three.js 或使用 WebGL2，避免外网依赖导致试玩失败
3. **所有专家**在遇到长文档任务时会采用"骨架+分段补充"策略，降低输出截断概率

## 相关测试

- ✅ `pytest tests/test_agent.py::test_role_cannot_use_foreign_tools` 通过
- ✅ `load_roles()` 验证 modeler 正确加载 write_file 工具

## 未来改进方向

1. **自动 three.js 本地化**：考虑在资产库预置 three.min.js（v0.180.0 或更新版本），让 import_asset 可直接引用
2. **文件大小预检**：在 write_file 工具执行前检查内容长度，超过阈值时自动提示"请分段写入"
3. **试玩环境诊断增强**：当 engine_run 报 404 时，检查 HTML 是否引用了外部 URL，给出针对性提示

---

**负责人**：Claude Code (Opus 5.5)  
**分支**：`feat/workspace-routing-knowledge` （建议合并到 main）
