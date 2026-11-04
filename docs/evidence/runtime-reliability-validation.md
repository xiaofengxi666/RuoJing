# 运行可靠性验收 · 2026-11-01

本轮更新源码与 Web 生产构建，未重打包或覆盖已安装的桌面客户端。

| 检查 | 结果 |
| --- | --- |
| 后端相关回归 | 77 passed，1 项已有 Starlette/httpx 弃用提示 |
| 前端全量测试 | 112 passed |
| TypeScript 与 Vite 生产构建 | 通过 |
| 浏览器：跨项目待处理 | 桌面和 390×844 手机尺寸通过；点击待处理事项打开较旧的目标运行，未误选最新已完成运行 |
| 浏览器：丢失提交响应 | 服务端保存后模拟客户端丢失响应，界面重试沿用同一编号，仅保存一条运行，显示排队状态 |
| 浏览器：事件溢出 | 同一事件循环产生队列积压后，页面收到同步信号并恢复最终状态，无需手动刷新 |

后端命令（在 `core/`）：

```powershell
python -m pytest tests/test_events.py tests/test_runtime_reliability.py tests/test_canvas.py tests/test_workspace_runtime.py tests/test_dream_reports.py tests/test_harness.py tests/test_team.py -q -x
```

实际运行使用本轮独立 `--basetemp` 与缓存目录，验收后移除这些临时目录。后端测试覆盖汇报写入失败后重启恢复、已写入但关联确认失败的去重、原请求重试保留画布快照、旧 Harness 请求兼容及既有团队流程。

前端与浏览器命令（在仓库根目录）：

```powershell
npm --prefix web test
npm --prefix web run build
$env:RUOJING_BROWSER = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
node core/scripts/verify_runtime_ui.mjs
```

浏览器在获准的本机执行环境运行；沙箱内首次尝试停在 CDP 初始化，未计作成功。测试服务中新增夹具路由的位置修正后，最终三项场景全部通过，无页面运行异常。全部数据位于独立目录，记录和界面明确标注为合成夹具，不调用真实模型、支付或外部通知。

最终浏览器结果位于 `.validation/runtime-browser-1793518428456/result.json`；同目录保留 `inbox-desktop.png`、`inbox-mobile.png`、`resynced-run.png` 和测试服务日志。这些界面验收不代表真实游戏生成质量、真人试玩、支付联调或安装包升级已验证。

行为与后续范围见 [运行可靠性](../runtime-reliability.md)。
