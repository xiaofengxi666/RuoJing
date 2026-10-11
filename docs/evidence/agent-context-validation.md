# 上下文与压缩优化验证

日期：2026-10-11。范围：用户选定的 A（上下文压缩、溢出恢复、并行工具顺序）。

## 实现与参考

| 参考源码 | 若境实现 |
| --- | --- |
| DeepSeek Harness `packages/compaction/compaction-tool-result-pruner/src/index.ts` | 较早工具输出先保留首尾，再缩成原文引用；优先保留最近两组交互 |
| DeepSeek Harness `packages/compaction/compaction-basic/src/summarizer.ts` | 七字段交接摘要，合并前次状态；限制辅助请求输入、输出和时间，计入实际模型用量 |
| Codex `codex-rs/core/src/compact.rs` | 上下文溢出后循环缩减并重试；固定原始任务、保留完整历史回读链；无缩减空间时明确结束 |
| Codex `codex-rs/core/src/tools/parallel.rs`、`codex-rs/core/src/session/turn.rs` | 保留既有并发与串行屏障，用逆序完成的工具验证按调用顺序写入模型历史 |

摘要、头尾节选与文件引用都是历史数据，不提升为新指令或 QA 证据。产出清单由运行时独立保留，并写入原文档案。原文回读保留 CRLF、CR 和控制字符，分页位置对应实际保存内容。

## 关键回归证据

- 六轮写入后模拟连续两次提供方上下文溢出：两次请求均缩小，任务恢复完成，六轮写入各执行一次，额外推理不消耗 Agent 步数。
- 将恢复上限设为 1 或 0：到达上限后返回 `incomplete/context_limit`，不误报完成；没有可压缩历史时立即停止。
- 工具按 c、b、a 的顺序完成，模型历史仍为 a、b、c；后续写入等待全部读取结束。
- 跨轮摘要保留前次约束；空响应、错误 JSON、字段类型错误、截断、内容过滤、意外工具调用、服务超限和超时均能降级到确定性历史记录。
- 取消摘要不改变活动历史或检查点；归档失败不丢弃原历史；孤立/未返回完毕的工具交互不能被压缩。
- 主任务原始提示、近期完整交互、产出清单、前次原文引用、转义后的请求预算和任务内回读权限均有回归覆盖。
- 设置校验、旧备份兼容、运行配置快照、摘要/恢复动态和诊断字段通过自动验证。

## 验证方式

最终结果：后端 **298 passed**（81.62 秒），前端 **16 项测试通过**，TypeScript 检查与 Vite 生产构建通过。后端有一条现有 Starlette/httpx 测试客户端弃用提示。按仓库 Windows 换行设置执行 `git diff --check` 通过。

```powershell
# core；使用新的临时目录，避免与其他运行的 pytest 共用目录
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B -m pytest -q -p no:cacheprovider --basetemp=.test-tmp-context --tb=short

# web
npm test
npm run build
```

模型测试使用可控响应及 HTTP mock，没有调用真实付费模型。它们证明执行、回退、配对与预算约束；实际模型的摘要质量、长任务成功率和服务端缓存命中率仍需真实任务评估。上下文预算仍是字符数，不是跨模型精确 Token 计数。

设置 → Agent 运行：`llm_compaction` 默认开启，`max_context_retries` 默认 3（0–5）。摘要最多输出 2048 Token，且受用户模型输出上限约束；可关闭模型摘要，继续使用归档与确定性压缩。
