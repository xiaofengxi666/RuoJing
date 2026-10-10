# 工作流目录

这个目录用于存放可重用的工作流脚本。

## 什么是工作流？

工作流是使用 Workflow API 编写的多步骤自动化脚本，可以：
- 并行执行多个任务
- 编排多个子代理
- 实现复杂的自动化流程

## 工作流结构

每个工作流是一个 JavaScript 文件，包含：

```javascript
export const meta = {
  name: '工作流名称',
  description: '工作流描述',
  phases: [
    { title: '阶段1' },
    { title: '阶段2' }
  ]
}

// 工作流逻辑
const results = await pipeline(...)
return { results }
```

## 何时使用工作流

- 需要并行处理多个独立任务
- 复杂的多步骤流程
- 需要多个专业代理协作
- 大规模代码审查或重构

## 注意事项

工作流会消耗较多 tokens，需要用户明确同意后才能运行。适合复杂任务，简单任务直接使用普通命令即可。
