# 2026-11-03 CI 配置与本地回归

本轮补充夜间全量回归、手动 Windows 安装包验证工作流，以及使用说明。已有工作区包含其他未提交的产品改动；以下结果针对执行时的整个工作区，不代表干净提交或发布产物。

## 实际结果

| 检查 | 结果 |
| --- | --- |
| 两个工作流 YAML 解析 | 通过 |
| 安装工作流内嵌 PowerShell AST 语法检查 | 通过 |
| 本轮已跟踪文件的 git diff --check | 通过 |
| 前端提交、事件连接、进度、历史分页 | 16 项通过 |
| 后端全量首次在沙箱外执行，遇错即停 | 1291 passed、6 skipped、1 failed；276.24 秒 |
| 修正后的存储 API 测试 | 13 passed；1.10 秒 |
| 从存储 API 文件起补跑剩余 15 个测试文件 | 173 passed、5 skipped；59.50 秒 |

前段已通过用例与修正后的后段合并，覆盖全部后端用例，共 **1464 passed、11 skipped**。这是分段覆盖结果，存储 API 的单独 13 项属于后段重复验证，未重复计数；没有声称一次完整运行全部通过。

11 个跳过项分别为：2 项未开启 AOT 实际集成、1 项缺少 Godot 源码、2 项系统不支持符号链接、6 项解释器未安装可选 MCP SDK。保留现有 Starlette/httpx 弃用警告。

## 发现与修正

受限沙箱中的 Edge 在 `Page.enable` 前断开，浏览器日志报告 GPU 子进程拒绝访问并退出；相同的原始浏览器验收用例在沙箱外通过（1 passed，12.14 秒）。临时启动参数实验未保存为产品改动。

全量回归随后发现存储测试仍假定新启动的数据目录没有文件。启动恢复已经创建 `run-index.sqlite3`，统计接口正确将其 24576 字节计入其他数据。修正 `core/tests/test_storage_api.py`，读取实际索引字节数、保持分类与总量的精确断言，并检查清缓存后索引内容不变。未改变生产存储统计语义。

## 运行方式

后端在 `core` 目录执行，设置 `PYTHONUTF8=1`、`RUOJING_UPDATE_SNAPSHOTS=0`，为每次运行分配新的系统临时目录：

```text
python -m pytest tests -x -q -rs -p no:cacheprovider -o faulthandler_timeout=45 --basetemp <独立临时目录>
python -m pytest tests/test_storage_api.py -q -rs -p no:cacheprovider --basetemp <独立临时目录>
```

补跑使用相同参数去掉 `-x`，按文件名排序选择 `test_storage_api.py` 及其后全部测试文件。前端在 `web` 目录执行：

```text
node --test tests/run-submission.test.ts tests/event-socket.test.ts tests/progress.test.ts tests/run-history.test.ts
```

## 未执行的检查

- 本机没有 actionlint，完成的是 YAML 解析和 PowerShell 语法检查。
- 尚未推送或触发 GitHub Actions；没有本轮 Windows 安装器构建、安装、重装、卸载的实测结果。
- 未运行跨版本升级、桌面窗口首次启动、完整创作界面流程、真实付费模型或支付退款联调。

安装器工作流本身只定义同版本覆盖安装和数据哨兵保留检查，详细范围见 [CI 与安装包验证](../ci-validation.md)。
