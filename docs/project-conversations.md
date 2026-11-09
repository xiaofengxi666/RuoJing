# 项目聊天与上下文续接

游戏项目的「专家团」顶部提供聊天选择框与「新聊天」。一个项目可以包含多个聊天，每个聊天包含多轮运行；继续发送需求默认沿用当前聊天。切到工程、试玩等页面再返回，或关闭后重新打开项目，会恢复上次选择的聊天及其最新运行。通过任务入口定位某次运行时，先打开它所属的聊天，该定位只使用一次。

「新聊天」从当前聊天生成一份有长度上限的交接摘要，并继续共享项目背景和已启用的项目记忆。新话题有自己的运行列表，旧聊天及完整运行回放仍可切回查看。聊天标题取第一条需求；新需求输入框中未发送的文字在当前页面内按聊天分别保留，刷新页面不恢复未发送草稿。有未发送附件时，先发送或移除附件再切换聊天。

## 参考设计与实现范围

设计参考用户提供的 `deepseek-harness-master`：

- `docs/architecture.md` 的 Session log：持久记录作为模型历史的来源，模型可见的历史输入应能从保存记录还原。
- `packages/session/session-persistence/README.md`：会话独立于一次执行，明确持久化、恢复和写入顺序。
- `packages/compaction/compaction-basic/README.md`：给历史上下文设置预算，保留近期交流，并使用摘要承接较早记录。

若境沿用现有 Python Storage、运行 JSON、事件 JSONL 和专家检查点，在项目与运行之间增加聊天关联。未引入 Cordis 或 DeepSeek Harness 的运行依赖，也不复制其会话格式。聊天上下文直接从已保存的需求、补充要求和结果中选取，不额外调用模型生成摘要；专家单次执行内部仍使用原有的长上下文压缩机制。

## 持久化与恢复

项目内部数据目录新增 `conversations.json`，保存格式版本、默认聊天、当前聊天、标题、提交序号及新聊天创建时的交接摘要。写入复用原子文件发布和存储锁。旧运行没有聊天编号时，显示在该项目的默认聊天中，不改写旧运行文件和回放日志。

新运行保存 `conversation_id` 和 `conversation_sequence`。同一聊天按提交序号排列，即使多次提交时间相同也能保持先后关系。运行索引版本升级到 2，首次读取旧索引时从原记录重建缓存。聊天列表与分页仍使用索引，查看列表不加载工具日志。

界面明确提交当前聊天编号；旧客户端、CLI、MCP 和其他未指定聊天的入口进入默认聊天。CLI 可使用 `--conversation-id`，MCP `submit_task` 可传 `conversation_id`。同一项目的运行继续串行执行，新聊天不会取消其他聊天的任务。

## 每轮实际使用的历史

运行拿到项目执行锁后、首次调用模型前，才选取历史并将结果冻结到 `run.context.conversation`。因此排队中的后续需求能读到前一轮刚完成的结果，同时不会读取比自己更晚提交的需求。恢复已保存的运行时继续使用原快照，不因新聊天、后续结果或聊天切换而重写。

每轮优先选择最近两轮、与本轮需求相关的较早轮次，以及聊天的初始需求；新聊天还包含创建时的交接摘要。历史预算最多 12000 字符，并受本轮 Agent 上下文字符预算的五分之一约束。较长的单轮内容分别节选需求、最新修正、结果和未完成事项，避免长需求挤掉结果。撤回的补充要求不加入快照。

快照记录来源运行、保存时间、未选入轮数和节选标记。「本次参考 → 聊天上下文」可查看保存的历史文本；完整需求、结果和工具过程继续保存在原运行中。这里提供的是有限预算下的上下文续接，不能保证模型每次收到全部历史细节，也不能把历史计划、失败或取消的任务当作当前工程的完成状态。

## API

| 方法 | 路径 | 行为 |
| --- | --- | --- |
| GET | `/api/projects/{pid}/conversations` | 返回 `items`、`active_id`、`default_id`；首次读取建立默认聊天 |
| POST | `/api/projects/{pid}/conversations` | `{source_id?}` 新建并选择聊天；传入本项目的来源聊天时保存交接摘要，省略时只共享项目级背景 |
| POST | `/api/projects/{pid}/conversations/{cid}/activate` | 保存当前聊天选择，不执行任务 |
| POST | `/api/projects/{pid}/runs` | 可选 `conversation_id`，仍使用统一提交与重复请求处理 |
| GET | `/api/projects/{pid}/runs/page?conversation_id=...` | 仅分页该聊天的运行；游标同时绑定项目与聊天 |

聊天编号不属于当前项目、分页游标不匹配或聊天元数据无法解释时返回错误，不将错误数据重置为空聊天。完整项目数据备份须包含 `conversations.json` 和原有运行目录；下载游戏工程不包含这些内部记录。

## 验证

`core/tests/test_conversations.py` 覆盖旧记录兼容、恢复、聊天关联、交接摘要、提交顺序、预算、最新修正保留及模型实际接收的历史。`web/tests/run-history.test.ts` 覆盖同时间提交的顺序和切换聊天后的迟到分页。

`core/scripts/verify_conversations.mjs` 使用真实前端、独立后端与明确标注的合成模型检查新聊天、页面内草稿、连续提交、刷新恢复、页面切换及桌面/手机布局，不调用外部模型。构建前端后，可传入已安装 Chromium 的路径与一个尚不存在的输出目录运行：

```powershell
node core/scripts/verify_conversations.mjs --browser "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --output "E:\temporary\conversation-check"
```
