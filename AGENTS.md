# AGENTS.md

## Windows 环境说明

- 本机 bash/WSL 不可用，所有命令请使用 PowerShell。
- 运行后端 pytest 时，请在 `core\` 目录下执行，并使用短路径 `--basetemp`（例如 `E:\rjpt`）加上 `-p no:cacheprovider`。深层临时路径会在 character studio / game template / visual diff / visual review 等测试中触发 WinError 206（路径过长）失败。
- 完整后端测试套件约需 11 分钟。
- `core/scripts/verify_*.mjs` 浏览器验收（Edge headless + CDP）中，若点击会触发原生 `window.confirm`（例如脏编辑器点“关闭”），必须先异步应答 `Page.handleJavaScriptDialog`，否则 `Input.dispatchMouseEvent` 永久挂起、20 秒后报 `CDP timeout`。参照 `verify_development_ui.mjs` 的 `confirmPress` 写法。
