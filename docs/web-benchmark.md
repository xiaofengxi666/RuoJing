# Web 真实任务基准

入口为 `core/scripts/benchmark_web.py`，固定任务定义在 `core/benchmarks/web-v1.json`。包含四个独立任务：新建《星格寻路》、在已知可运行版本上追加暂停/继续、修复重开后计步不清零、以及按项目知识库实装护盾补给与中央裂隙抵消机制（`add-shield-hazard`）。追加与修复从固定夹具出发，避免前一个生成失败导致后续任务无法比较。

这是小规模功能基准，不代表多题材、复杂工程、趣味性或竞品排名。真实模型运行与判定器自检分别记录，不能混算成功率。

## 本地自检，不调用模型

在 `core` 目录执行，输出路径必须为全新目录：

```powershell
python -B scripts/benchmark_web.py --mode self-check --output ../.validation/web-baseline-new
```

自动查找已安装的 Chromium、Edge 或 Chrome；也可指定 `--browser '<浏览器路径>'`。浏览器保留自身沙箱，不使用 `--no-sandbox`。

自检使用基础参考夹具、暂停功能参考夹具、护盾参考夹具和故意损坏的重开夹具，验证判定器既能通过正常流程，也能发现不抛错的行为缺陷。它不使用模型，报告的真实任务次数为 0，成功率和费用保持未知。

## 真实模型任务与知识开/关对照

支持 `--execution-mode auto` 与默认 `team` 做执行路径对照，并通过 `--model-price` 记录不同模型的费用；具体参数和边界见 [自动安排与评测](automatic-routing.md#调用记录与评测)。

通过运行环境提供 `RJ_TEST_URL`、`RJ_TEST_MODEL`、`RJ_TEST_KEY`，再执行：

```powershell
python -B scripts/benchmark_web.py --mode live --output ../.validation/web-live-new --max-requests 90 --timeout 900
```

支持通过 `--knowledge off|on|compare` 控制知识库注入：
- `off`（默认）：不写入知识库，测试无参考资料时的基准表现。
- `on`：写入套件定义的项目级常驻约定、按需查阅的《星格寻路 · 护盾补给与裂隙机关规范》及无关领域/引擎干扰项。
- `compare`：对选定题目依次在 `off` 与 `on` 两个独立隔离工程中运行，并在 `report.json` / `report.md` 的 `knowledge_comparison` 中汇总成功率变化、请求数变化、输入/输出/总 Token 变化及 `read_knowledge` 实际查阅次数：

```powershell
python -B scripts/benchmark_web.py --mode live --knowledge compare --case add-shield-hazard --output ../.validation/web-knowledge-compare
```

执行器不读取或改写用户保存的服务密钥。新建隔离的 Services、工程、团队运行和证据目录；调用生产 Team、工程师、体验官、视觉模型及 QA 流程。选定的模型须支持工具调用和图像输入，视觉请求也经过同一个请求账本。

### Cassette 录制与回放

可以把一次 live 运行的模型响应录成 JSONL，之后在没有 API Key 的情况下回放。录制：

```powershell
python -B scripts/benchmark_web.py --mode live --case add-pause \
  --record-cassette ../.validation/cassettes/add-pause.jsonl --output ../.validation/record-add-pause
```

回放：

```powershell
python -B scripts/benchmark_web.py --mode live --case add-pause \
  --replay-cassette ../.validation/cassettes/add-pause.jsonl --output ../.validation/replay-add-pause
```

- 录制文件包含元数据和成功响应；请求只保存哈希，不保存完整提示词或 API Key。视觉模型的响应也会被录制。
- 新录制使用 v2 格式，按规范化后的“消息、工具定义、模型名、输出上限、采样参数”哈希匹配；v1 文件继续使用原始哈希。协议 JSON 的键序和空白、调用 ID、工具结果中的运行/资产/试玩标识及顶层元数据时间不影响匹配；benchmark 显式绑定输出目录、项目和运行 ID。响应引用映射到本次运行后才交给 Agent 和流式回调，不会拿旧证据 ID 执行工具。并发的不同请求可换序，相同请求按发起顺序取响应，不按返回先后排序。
- 规范化不会忽略文件内容哈希 `revision`、源码、工具定义、业务状态或采样参数。任一项变化仍报告 cassette mismatch；未知目录、未声明的临时数据及真实浏览器随机状态不会被自动抹平。确定性测试需固定工具适配器、时钟和任务调度；仅有模型 cassette 不能保证真实浏览器逐帧重现。
- 工具副作用不会录制，回放时仍会真实执行工具、浏览器和工程操作；回放结果适合做流程回归，不计入真实模型成功率和费用汇总。
- 录制不会覆盖已有文件。一个 cassette 只对应一个 `--case`、`--repeat 1` 和单一 `--knowledge off|on`；回放应复用录制时的 case、执行方式、知识设置、角色模型与任务模型参数，否则请求哈希可能不同。回放不读取 `RJ_TEST_*`。
- JSONL 可读，删除或手工修改前请保留备份；不要把含敏感生成内容的 cassette 提交到公共仓库。

运行时另有可读的协议快照：`core/tests/snapshots/` 保存网页工程师完整 system prompt、关键工具 schema、写入/回读事件及模型消息。`python -m pytest tests/test_runtime_snapshots.py tests/test_cassette.py -q` 离线验证这些契约和真实 Agent 往返。快照测试固定事件时钟并只归零真实耗时；默认不更新文件。确定修改契约后可临时设置 `RUOJING_UPDATE_SNAPSHOTS=1` 重新生成，检查快照 diff 后移除环境变量。

默认每题最多 90 次模型请求、生成阶段 900 秒，三题共最多 270 次。禁用传输自动重试，失败和中断请求也计入上限。`--case add-pause` 可单独运行一题；`--repeat 3` 对每题重复三次，每次都使用独立工程。修改类任务先验证基准输入，输入或浏览器异常时不调用模型。

`--input-price`、`--output-price` 分别是每百万输入/输出 token 的单价，`--currency` 默认为 CNY。请按实际服务价格填写；未填写、服务未返回完整 token 用量、请求中断时，费用记为未知。估算不等于账单，不包含缓存折扣或其他服务费用。

## 独立验收与统计

模型结束后，执行器从工程外运行固定浏览器场景，不以模型自述“完成”判断成功。

- 桌面通过原生键盘与鼠标操作，手机通过实际 CDP 触屏输入；CSS 选择器只用于定位屏幕坐标，不调用游戏处理函数。
- 检查开始、边界约束、目标进展、胜利、失败、结算后冻结、两种结算后的重开与清零；追加任务还检查暂停阻止输入、恢复后保持进度并获胜。
- 检查页面可见的胜利状态、只读状态快照、运行错误、横向溢出、按钮最小尺寸与是否位于视口；保存实际截图和逐步观测。
- 所有预定断言均进入分母；浏览器崩溃、步骤缺失或字段不存在记为失败。
- 成功要求团队状态为 completed、独立静态检查通过、全部独立玩法断言通过。
- 修改退化率按“修改前通过的断言，修改后是否失败或缺失”计算；汇总报告同时记录有基准的修改任务数。新增断言不混入退化率分母。
- 记录模型请求、已知 token、用量是否完整、生成耗时、总耗时、估算费用与本次记录的人工补充指令次数。入口无人值守，不接收人工工程修改；这不是对一切可能人工介入的自动检测。

`report.json` / `report.md` 按题增量保存，失败题仍在分母内；每题目录保留 `result.json`、`run.json`、`before/`、`after/`、独立工程和截图。报告包含套件、夹具、判定器的 SHA-256、模型名、请求与时间上限及运行环境。JSON 是完整统计来源。

固定状态协议是可复现测试接口，结合输入、可见文本和截图使用；它不是对恶意游戏伪造状态的证明。截图供人工复核，首版独立判定器不对美术质量或真人手感评分。

## 手动预览隔离

创作后台的 `/play/{pid}/...` 只重定向，不再执行游戏 HTML。`GET /api/projects/{pid}/preview` 发放一小时有效的随机预览地址；独立 loopback 只读服务仅提供获准工程的普通文件，拒绝目录越界、隐藏文件、符号链接、目录联接、未知和过期地址、非本机 Host 与写请求。

试玩 iframe 同时带 sandbox，允许脚本、独立来源存储与鼠标锁定。响应 CSP 禁止访问其他来源、嵌套页面、插件、Worker 和表单提交。ES modules 和当前预览来源的 localStorage 可用；外部 CDN、联网游戏及依赖 Worker 的引擎导出不在这版策略支持范围，资源需本地化。

游戏通过 `postMessage` 发送受限日志，界面核对窗口、来源、类型、长度及条数后转交当前项目；游戏拿不到通用创作 API 权限。新窗口也执行同一响应策略，QA 冒烟直接使用隔离地址。`/files/` 的 HTML/SVG 等工程产物带禁止脚本的 sandbox，防止通过文件链接重新进入创作来源。

创作 API 和 WebSocket 拒绝非受信 Origin，并检查无 Origin 请求的 Fetch Metadata / Referer。默认只信任自身来源及 localhost / 127.0.0.1 的 5173 开发界面。可用 `RUOJING_CREATOR_ORIGINS` 指定逗号分隔的精确界面来源；`RUOJING_CREATOR_HOSTS` 指定允许的 Host，默认包含 loopback、localhost 和测试客户端的 testserver。

这版面向本机桌面/浏览器使用。预览服务绑定 127.0.0.1，远程访问和 HTTPS 反向代理部署需要独立预览域名方案；来源校验不是用户身份认证，不应据此开放多用户公网服务。浏览器预览存储随临时来源生命周期存在，核心重启后不保证沿用同一来源。过期预览可点击“重新加载”续期。

复验生产界面隔离（先在 `web` 中执行 `npm run build`，再在 `core` 中执行）：

```powershell
node scripts/verify_preview_isolation.mjs --browser '<Chromium 路径>' --output ../.validation/preview-isolation-new
```

该脚本启动独立本地后端，通过实际生产界面验证嵌入与新窗口、模块和存储、父页面隔离、日志转发、API/WebSocket 边界、产物链接及 QA 冒烟，不调用模型。

本轮结果见 [基准与隔离验收记录](evidence/web-benchmark-isolation-validation.md)。
