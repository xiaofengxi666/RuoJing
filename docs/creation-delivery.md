# 从模板试玩到独立作品发布

本轮围绕轻量 Web 游戏完善首次使用、连续修改和交付。源码与 Web 构建更新不自动更新已安装的桌面客户端。

## 简洁首页与模板

首页默认展示需求输入、当前引擎/维度、已有协作与计划选项，以及可玩模板。高级设置可以展开引擎、制作方式、流程、阶段、质量、验证卡和专业工具，展开偏好保存在当前浏览器。收起选项不会重置原有配置或计划确认。

现有三个模板使用真实浏览器截图作为封面。点击「立即试玩」在弹窗中运行示例，不创建项目、不调用模型；点击「复制改造」才创建独立工程，并保留原有试玩版、商品配置和初始快照。灵感模板仍只填入创意和设置，位于高级区域。

## 独立的创作与试玩页

项目使用独立的「专家团」和「试玩」标签页，桌面与手机都只显示当前页。专家团恢复完整的创作区域与制作面板，试玩页独立展示游戏。降低难度、优化触屏等快捷操作会返回专家团并填写需求，用户发送后才启动修改。切换标签页会重新挂载对应页面，返回试玩页时重新加载预览。

预览接口支持 `GET /api/projects/{pid}/preview?snapshot=true`，返回 `url`、`revision`、`accepted`、`snapshot`。此模式冻结文件字节，后续工程修改不影响已加载资源。原有不带参数的实时预览继续供引擎检查使用。

快照按工程内容版本复用，单份上限 64 MiB，总缓存上限 256 MiB，地址有效期一小时；过期或缓存被回收后需重新加载。缓存仅保存在当前核心进程中，关闭核心后清空。它不新增工程历史记录，也不等于公开发布或持久存档。

停留在试玩页时，制作或文件变更不会替换已加载的预览；结束后提示「试玩新版本」，由用户选择切换。只有对应内容版本存在已通过的历史验收记录时显示「已验收版本」，其余显示「可玩草稿」。外部文件编辑同样会使内容版本变化。

「撤销本轮修改」比较最近一轮开始和结束时的源码快照，列出本轮新增、删除和修改的文件。若后来手工改了同一文件，可以逐项选择保留当前内容或恢复到运行前。确认时 Core 再次校验清单，备份当前工程，再应用所选文件。其他路径的编辑可以继续保留。没有对应运行快照时可在版本历史中选择整版恢复。

## 收尾与消耗

团队交付说明直接汇总已有任务、QA、试玩结果和未验证事项，不再单独调用模型重写总结。已完成制作与验收的运行不会仅因总结请求的预算不足而中断；完成状态继续由原有交付判定决定，收尾时工程版本改变仍使旧验收失效。

运行详情增加按规划、制作、试玩与验收、交付总结汇总的请求数、已知 Token 和累计模型等待时间。历史记录缺少用量时明确标注不完整；累计等待包含并行请求，不等于墙钟耗时，也不代表模型账单或素材服务费用。新运行通常没有交付总结模型请求，历史调用保留。

本轮没有重新执行真实付费模型基准，因此不宣称端到端生成成功率或费用改善比例。

## 独立发布包

Web 项目顶部「发布作品」检查当前工程，再选择独立试玩版或完整游戏免费公开。已有试玩目录时默认选择试玩版。确认公开范围后下载 ZIP；「付费发布」进入原有商业化配置。

- `site/index.html`：作品介绍、嵌入试玩、全屏入口和浏览器分享。选了封面时先显示封面，点击后才加载游戏。
- `site/cover.jpg`：选了封面时才有，见下文「作品封面与宣传图」。
- `site/play/`：所选游戏版本的静态文件。
- `release.json`：导出时间、工程版本、内容范围和资源校验值。
- `README.md`：本机检查、静态托管、Docker 部署、版本更新及撤下说明。
- `Dockerfile`：将作品部署到独立 Nginx 静态站点。

接口：`GET /api/projects/{pid}/publication` 返回当前版本与准备状态；`POST /api/projects/{pid}/publication/download` 接收 `scope: full|trial`、`expected_revision`、`public_content_confirmed: true`，可选 `cover: {source_id, file}`。导出使用项目锁，并在前后核对工程版本，变更时要求重新检查。静态资源总量上限 128 MiB。

仅导出不代表上线。当前没有服务器配置、上传服务或远端版本切换；部署后由使用者核验公网地址，再进行分享。导出包自带固定版本，不随本地修改变化。trial 只打包独立试玩目录；静态公开完整版没有付费保护。需要在线收款时可使用社区付费下载或导出独立商店。

## 社区作品链接与玩家服务

在「社区」创建作品资料，发布 Web 或 DSL 的试玩版或完整版，然后复制分享链接。玩家打开链接会进入最新发布版本，也可通过版本链接游玩指定版本。

「社区 → 浏览公开作品」打开当前 Core 的玩家目录 `/community/play/`。访客可以按名称、简介和公开范围找游戏。每个作品显示最近一次发布时确认的标题、简介和封面。只保存作品资料时，访客仍看到上次发布的内容。发布新版本后目录更新，撤下作品后移除。玩家也可以从游戏页返回目录。

桌面端默认链接仅在本机可用。对外分享时，让 Core 持续运行，将域名上的 `/community/play/` 路径及其子路径通过 HTTPS 代理到 Core，并把 `RUOJING_COMMUNITY_PUBLIC_URL` 设为玩家能访问的根地址，例如 `https://games.example.com`。代理需转发玩家请求的方法、正文和 Authorization 头。创作接口继续在内网访问。更新或迁移服务时保留数据目录里的 `community.json` 和 `community_releases/`，其中 `{post_id}/players.sqlite3` 位于对应作品的发布目录内。[Core 部署与访问边界](creator-security.md)

托管作品页的「玩家中心」提供注册和登录。账号按作品隔离。玩家会话令牌由分享页持有，游戏在隔离的 iframe 中通过 SDK 请求当前作品的玩家操作。游戏可在社区分享路径下加载 SDK，独立部署时仍可继续游玩。下面的游戏示例在玩家解锁关卡时保存最高进度。两台设备同时写入时，它会读取最新进度，合并后再尝试一次。

```html
<script>
  const playerSdk = new Promise(resolve => {
    if (!location.pathname.startsWith("/community/play/")) return resolve(null)
    const script = document.createElement("script")
    script.src = "/community/play/sdk/player.js"
    script.onload = () => resolve(window.RuoJingPlayer)
    script.onerror = () => resolve(null)
    document.head.append(script)
  })

  async function saveUnlockedLevel(level) {
    const player = await playerSdk
    if (!player?.hosted || !(await player.me())) return
    for (let attempt = 0; attempt < 2; attempt++) {
      const { data, revision } = await player.saves.get("progress")
      const unlockedLevel = Math.max(data?.unlockedLevel ?? 0, level)
      try {
        return await player.saves.put("progress", { unlockedLevel }, revision)
      } catch (error) {
        if (error.status !== 409 || attempt === 1) throw error
      }
    }
  }
</script>
```

| 游戏操作 | SDK 用法 |
| --- | --- |
| 查询玩家和存档 | `me()` 返回当前玩家，未登录时为 `null`。`saves.list()` 列出自己的存档槽。`saves.get(slot)` 返回 `{data, revision}`，空槽的版本为 0。`saves.put(slot, data, revision)` 成功后返回新版本。每人最多 32 个槽，每槽最多 64 KiB JSON。 |
| 提交和查询成绩 | 登录后调用 `scores.submit(score, board)`，每人每榜保留最高整数分。访客可用 `scores.list(board)` 查询前 50 名。默认榜单名为 `main`。 |
| 加入和离开房间 | `rooms.create(capacity)` 创建 2–8 人的房间，默认 4 人。将返回的 `code` 发给其他玩家，对方登录后调用 `rooms.join(code)`。每位玩家可加入一个房间，调用 `rooms.leave(code)` 离开，最后一人离开时房间关闭。 |
| 同步状态 | 成员用 `rooms.current()` 轮询 `{code, capacity, members, revision, data}`，用 `rooms.update(code, data, revision)` 写入最多 64 KiB 的共享 JSON。加入、离开和写入都会推进版本。收到 409 后应重读房间，按游戏规则决定是否重做这步操作。 |

轮询适合轮流行动、房间准备等低频同步。游戏自行定义回合规则和计分逻辑，Core 负责成员资格、版本检查和持久化。更新同一作品的版本或重启 Core 后，账号、存档、成绩和房间可继续使用。撤下作品会使所有版本的分享链接和玩家 API 失效，并删除该作品的玩家数据。

### 发布后匿名统计

玩家可以在托管页的「玩家中心」勾选「同意发送匿名统计」。同意默认关闭，按作品保存在当前浏览器，取消勾选后停止后续上报。游戏也可调用 `await telemetry.setConsent(true)` 请求托管页显示确认框，或调用 `await telemetry.setConsent(false)` 撤回。`await telemetry.getConsent()` 返回当前浏览器的同意状态。

游戏在对应的玩法事件发生时调用 `window.RuoJingPlayer.telemetry.record(event)`。`event_type` 可为 `stage_reach`、`stage_exit`、`death` 或 `session_end`。`stage` 使用游戏预先定义的短标识，例如 `level2_boss`。死亡事件可附带成对的 `x`、`y`，服务端将位置折算为 64 × 64 游戏坐标单位的网格。`stage_exit` 和 `session_end` 可附带 `duration_seconds`，可选的 `outcome` 为 `win`、`lose` 或 `quit`。统计调用失败时，游戏可继续按原流程运行。

部署者可用 `RUOJING_TELEMETRY_RETENTION_DAYS` 配置保留期，默认 30 天，允许 1–90 天。采集与汇总前会清理过期事件。`GET /community/play/{post_id}/player/telemetry/summary` 提供聚合统计，创作端可用 `GET /api/projects/{pid}/canvas/telemetry/{post_id}` 获取本项目作品的同一份报告。`retention_days` 查询参数可缩短汇总窗口。退出率按退出事件数除以到达事件数计算。单局时长有至少两条测量时提供均值及线性插值的 P50、P90。

独立发布 ZIP 和下载的玩家包提供静态文件。游戏如需同时支持静态部署，可用 `window.RuoJingPlayer?.hosted` 判断玩家服务是否可用，未载入 SDK 时也能继续单机游玩。账号、云存档、房间和排行榜通过 Core 托管的分享页使用。

### 社区付费下载

一套自托管的玩家站可用同一支付宝商户给多款作品收款。在「社区」发布免费试玩版，再打开该作品详情的「社区付费下载」，选择试玩版本、设置一次性售价，上传含 Windows EXE 的完整版 ZIP。每个包最大为 512 MiB。玩家可以直接试玩，登录该作品的玩家账号后即可购买和下载。更换售卖版本后，老订单仍交付成交时的文件。

在启动 Core 的环境中设置 `RUOJING_COMMUNITY_PAY_MODE=sandbox` 和 `RUOJING_COMMUNITY_PUBLIC_URL`。本机沙箱可用实际监听的回环 HTTP 地址，公网玩家站使用 HTTPS。用 `RUOJING_SANDBOX_CONFIG` 指定支付宝 AI 付 CLI 生成的沙箱配置。切换到 `production` 时，移除沙箱配置变量，并设置 `ALIPAY_APP_ID`、`ALIPAY_SELLER_ID`、`ALIPAY_PRIVATE_KEY_FILE` 和 `ALIPAY_PUBLIC_KEY_FILE`。重启 Core 后，作品详情会显示收款配置状态。

公网代理继续转发 `/community/play/`，其中 `POST /community/play/pay/notify` 接收支付宝异步通知。本机沙箱用回跳后的主动查单确认订单。上传付费包的创作端也经代理时，将请求体上限设到 512 MiB。备份 Core 数据目录的 `community.json`、`community_releases/` 和 `community_commerce/`，这三处保存作品、玩家账号、订单和付费包。

作品详情的「订单管理」提供查单、关单、全额退款和退款查询。「停售」关闭新订单，保留已购文件和玩家登录。全额退款确认后撤销后续下载权。有待付款或已付款订单时，Core 会保留作品和玩家账号以供对账和交付。

## 独立作品画廊

在「我的项目」点击「导出作品画廊」，选择 1–12 个 Web 项目，并填写画廊名称和介绍。选择作品后才检查其当前版本；已有独立试玩目录的作品默认选用试玩版，也可逐个改为完整游戏免费公开。每个作品的公开简介单独填写，不直接使用项目内部需求描述。修改选择、公开范围或简介后，需要重新确认公开内容。

下载 ZIP 后按照 README 部署整个 `site/` 目录。首页提供名称/简介搜索、试玩版/完整版筛选、空结果提示和浏览器分享；搜索条件写入地址，刷新后保留。列表不启动游戏，点击作品卡片才进入独立游戏页，支持返回画廊和全屏玩。画廊、资源和作品页使用相对链接，可以部署到域名根目录或子目录；游戏本身的绝对资源路径仍需自行适配。

`POST /api/publications/gallery/download` 接收 `title`、`description`、`games` 和 `public_content_confirmed: true`。每个 `games` 条目包含 `project_id`、`expected_revision`、`scope: full|trial`、`description`，可选 `cover`。导出持有所有选中项目的锁，并前后检查各项目版本；任何作品正在制作或版本改变时，整包停止导出。单作品资源上限 128 MiB，整站上限 256 MiB。

包内的 `release.json` 记录各作品版本、公开范围，以及所有站点文件的大小和 SHA-256；同时提供 Dockerfile 和部署说明。移除作品后需整体替换部署目录或停用旧版本目录，不能只覆盖同名文件，否则旧作品可能仍通过原地址被访问。

画廊是创作者选定作品的静态站点，不包含账号、在线投稿、在线排行榜或多人联机服务；下载包不会自动上传或创建公网地址。

## 作品封面与宣传图

发布对话框和画廊的每个作品都可以选一张封面。候选画面只来自**当前版本**的真实游戏画面：

- **首屏拍摄**：点「拍摄当前版本首屏」的桌面或手机，在隔离浏览器里打开当前版本，拍下开场和 1.5 秒后的两帧。结果存在 `runtime/promo/pc_*/`，与 Agent 的试玩证据（`runtime/playtests/`）分开，不会被当作验收证据。每个项目保留最近 12 次拍摄。
- **试玩截图**：验证或制作中实际试玩留下的截图。「操作失败」时的画面不列入；未通过的试玩截图会标注来源。

每张截图都按 `game_revision` 绑定，工程一改，旧画面就不再出现在候选里；导出时也会再核对一次，所选画面不属于本次导出的版本时返回 409。封面由 Pillow 合成为 1200×630 JPEG：完整保留原画面，空白处用同一画面的模糊放大版补满，横屏、竖屏截图都适用。选了封面后：

- 画廊卡片显示真实画面，不再只显示标题前两个字；
- 落地页先显示压暗的封面和「▶ 开始游戏」，点击后才加载游戏并把焦点交给游戏，声音和输入都从这次点击开始；
- `release.json` 写入 `cover` 路径，文件清单含封面的大小与 SHA-256。

不选封面（「不使用封面」）时，导出内容与原来一致。新项目没有任何画面时默认不使用封面。

「制作宣传图」用所选封面画面和内置模板生成 PNG：竖版海报 1080×1920、链接分享卡 1200×630、方形配图 1080×1080。可改标题、一句话介绍和模板声明的参数（主题色、按钮文字等）。宣传图只下载到本机，不写入工程，也不放进部署包。介绍语默认留空：项目描述是内部创作需求，不默认公开。

模板做法借鉴 Pixelle-Video（Apache-2.0）：HTML 模板加无头浏览器截图合成画面，模板用 `{{参数:类型=默认值}}` 声明可调参数（类型 `text`、`color`、`number`、`bool`）。模板和代码均为若境自行编写，未复制上游代码。与上游不同：文字一律做 HTML 转义，颜色、数字和开关按类型校验，未声明的参数拒绝；模板只读随包的 `core/ruojing/promo_templates/*.html`，不含脚本；渲染页禁止访问外部网络。

接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/projects/{pid}/promo` | `{revision, candidates, templates}`。候选按「首屏拍摄 → 通过的试玩 → 未通过的试玩」、同类按新到旧排列，最多 24 张；每项含 `source_id`、`file`、`source: capture\|playtest`、`label`、`device`、`note` 和带票据访问的 `url` |
| POST | `/api/projects/{pid}/promo/captures` | `{device: desktop\|mobile, expected_revision}`，拍摄首屏并返回 `{capture, ...promo}`。版本不符、缺少入口、找不到浏览器或拍摄期间工程变化返回 409；占用 `engine` 资源通道 |
| POST | `/api/projects/{pid}/promo/poster` | `{expected_revision, cover, template, title, tagline?, params?}`，返回 `image/png`。参数不合法 422；模板不存在 404；版本或封面不符 409；渲染失败 502 |

## 本地验证

```powershell
python -m pytest core/tests/test_gallery_publication.py core/tests/test_creation_delivery.py core/tests/test_promo.py -q
npm --prefix web test
npm --prefix web run build
node core/scripts/verify_creation_delivery_ui.mjs '<Edge/Chrome 可执行文件>'
node core/scripts/verify_promo_ui.mjs '<Edge/Chrome 可执行文件>'
```

`test_promo.py` 的真实浏览器用例在找不到 Edge/Chrome 时跳过。`verify_promo_ui.mjs` 用隔离数据目录启动 Core，在真实界面中拍摄首屏、生成竖版海报、下载带封面的部署包；随后关闭 Core，检查落地页封面、点击开始和 390px 布局。证据见 [promo-covers-20261120.md](evidence/promo-covers-20261120.md)。

浏览器脚本使用隔离工程和真实生产界面，任务停在队列，不调用模型或支付网关；另外解压单作品包和界面实际下载的画廊包，关闭创作后台后检查画廊搜索、键盘导航、子目录部署、返回画廊和手机开始游戏。Windows 如遇默认 pytest 临时目录权限问题，可用 `--basetemp` 指定工作区内新的临时目录。封面重拍：`node core/scripts/capture_example_covers.mjs '<Edge/Chrome 可执行文件>'`，之后重新构建前端。
