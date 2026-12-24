# 若境云模型与积分

若境创作端通过独立网关使用 ModelArts MaaS。默认模型为 `deepseek-v4.1-flash-1017`。创作端连接网关后，用户在首次创作或「设置 → 大语言模型 → 若境云模型」登录，可在工作台顶部或模型设置中切换已开通的云模型。模型菜单显示图片能力与积分单价，设置页可查看余额、预留积分和近期账单。打开项目中的创作任务，展开「若境云模型扣费」可查看每次调用使用的模型与积分。[华为云对话接口](https://support.huaweicloud.com/model-call-maas/model-call-019.html)

## 启动网关

在华为云开通模型的在线推理服务。将 MaaS Key 和支付宝凭据设置为网关进程的环境变量。运行网关的机器安装 `core` 的 Python 依赖，在 `core` 目录执行下面的命令。对外使用 HTTPS，反向代理应允许 12 MiB 的请求体、关闭 SSE 响应缓冲，读取超时应覆盖网关最长 270 秒的模型请求。[华为云开通指南](https://support.huaweicloud.com/qs-maas/qs-maas-0001.html)

| 环境变量 | 用途 |
| --- | --- |
| `RUOJING_CLOUD_DB` | 持久化 SQLite 文件的绝对路径，存储账号、订单和积分账本 |
| `RUOJING_MAAS_API_KEY` | MaaS API Key |
| `RUOJING_MAAS_MEDIA_ACCOUNTS` | 允许使用千问图片及 Vidu、PixVerse 视频的现有若境云账号，用英文逗号分隔。网关启动时读取。媒体费用由该网关的华为云账号承担 |
| `RUOJING_MAAS_MODELS` | 多模型 JSON 列表，填写已在华为云开通且已确定积分单价的模型 |
| `RUOJING_MAAS_MODEL` | 默认模型，须在列表中。省略时优先选 DeepSeek，其次选列表首项 |
| `RUOJING_MAAS_MAX_OUTPUT_TOKENS` | 默认单次输出上限，默认 8192。列表内可用 `max_output_tokens` 单独设置 |
| `RUOJING_MAAS_INPUT_POINTS_PER_1K` | 单模型配置的普通输入单价。每千 Token 计价，使用整数 |
| `RUOJING_MAAS_CACHED_POINTS_PER_1K` | 单模型配置的缓存命中单价。每千 Token 计价，可设为 0 |
| `RUOJING_MAAS_OUTPUT_POINTS_PER_1K` | 单模型配置的输出单价。每千 Token 计价，使用整数 |
| `RUOJING_MAAS_RUN_LIMIT_POINTS` | 每个完整创作任务的积分上限，同一任务内所有模型的调用合计 |

在西南-贵阳一开通所需的预置服务并设置 `RUOJING_MAAS_MODELS`。下方八款模型均支持流式工具调用，DeepSeek V4.1 Flash 和 GLM-5.4 也接受图片输入。示例单价用于本地联调，部署时填写运营方确定的单价。留空 `RUOJING_MAAS_MODELS` 会沿用单模型环境变量。[华为云 V2 支持模型](https://support.huaweicloud.com/model-call-maas/model-call-019.html)

```powershell
# 沙箱联调用的单任务积分上限，正式环境按运营设置填写。
$env:RUOJING_MAAS_RUN_LIMIT_POINTS = '1000'
$env:RUOJING_MAAS_MODELS = @'
[
  {"model":"deepseek-v4.1-flash-1017","input_points_per_1k":10,"cached_points_per_1k":2,"output_points_per_1k":20},
  {"model":"glm-5.4","input_points_per_1k":28,"cached_points_per_1k":6,"output_points_per_1k":52},
  {"model":"glm-5.3","input_points_per_1k":20,"cached_points_per_1k":4,"output_points_per_1k":40},
  {"model":"glm-5.2","input_points_per_1k":16,"cached_points_per_1k":4,"output_points_per_1k":32},
  {"model":"glm.5.2-arkts-spark","input_points_per_1k":16,"cached_points_per_1k":4,"output_points_per_1k":32},
  {"model":"openpangu-2.1-pro","input_points_per_1k":18,"cached_points_per_1k":4,"output_points_per_1k":36},
  {"model":"openpangu-2.0-pro","input_points_per_1k":14,"cached_points_per_1k":4,"output_points_per_1k":28},
  {"model":"openpangu-2.0-flash","input_points_per_1k":8,"cached_points_per_1k":2,"output_points_per_1k":16}
]
'@
```

```powershell
python -m uvicorn ruojing.cloud_model.gateway:from_env --factory --host 127.0.0.1 --port 8082
```

在 Windows 源码工作区，也可将上述网关变量按每行 `名称=值` 保存在仓库根目录的 `.env.maas.local`，将文件读取权限限于本机操作账号。该文件已由 Git 忽略。未指定 `RUOJING_CLOUD_URL` 时，`start-dev.bat` 会用这份配置启动本机网关，并让创作端连接 `http://127.0.0.1:8082`。只有网关进程加载这份文件。网关的工作目录为 `core`，本机账本可设为 `RUOJING_CLOUD_DB=../storage/cloud-gateway/ledger.sqlite3`。

用同一个 `RUOJING_CLOUD_DB` 创建试用账号并发放积分。命令会交互读取密码。同一入账编号可重试，重复执行只入账一次。这里的 1000 是试用发放量。

```powershell
python -m ruojing.cloud_model.manage create-account trial001
python -m ruojing.cloud_model.manage grant trial001 1000 trial-001
```

备份账本时使用 SQLite 备份工具或 API。单独复制正在写入的 `.sqlite3` 文件可能遗漏 WAL 中的提交。

## 启用创作端入口

给运行若境 Core 的环境设置 `RUOJING_CLOUD_URL`。本机联调可填 `http://127.0.0.1:8082`，分发时填网关的 HTTPS 地址。用同一个公开地址作为桌面打包环境变量，再执行 `npm --prefix desktop run dist`，安装后的用户可直接看到登录入口。为文本、图片与工具调用准备的集成测试使用模拟的 MaaS 响应。[桌面打包说明](development.md#打包桌面应用)

### 图片和视频生成

网关管理员可为指定账号配置 `RUOJING_MAAS_MEDIA_ACCOUNTS`。登录后在「设置 → 大语言模型 → 若境云模型」刷新余额以同步权限。进入画布的图片或视频节点，在「生成服务」中选择华为云服务。图片和视频由华为云按其服务用量计费，若境对话积分仅用于对话模型。

| 服务 | 文本输入 | 图片输入 |
| --- | --- | --- |
| 千问图片 | `qwen-image` 每次生成一张图片 | 选择项目参考图或连接图片节点。在「设置 → 图片生成」选择 `qwen-image-edit-2509` 或 `qwen_image_edit` |
| Vidu Q3 | Turbo、Pro 均支持 720p 文生视频 | 选择项目首帧图片，或连接一个图片节点。Turbo、Pro 在「设置 → 视频生成」中选择 |
| PixVerse V6 | 720p 文生视频 | 在节点中填写云端可访问的 HTTPS 首帧图片链接 |

画布将结果保存为项目资产。视频按 720p 档位请求，首帧图生视频的实际宽高可能随输入图片调整。Vidu、PixVerse 提交后会保存任务号，中断后可接回原任务。千问图片在同一请求中返回成品。

## 结算与查单

每轮发起前按输入上界和最大输出预留积分。普通输入按总输入减去缓存命中量计价，三项合计向上取整。余额无法覆盖预留时，原生创作任务在检查点暂停，余额补足后可以继续。实际结算以 MaaS 回传的 Token 为准，每轮最多扣对应的预留积分。网关会在接收端断开后继续读取用量。未取得用量的请求释放预留，网关异常退出的预留到期后由下次读取账本或新请求释放。[华为云文本模型计费](https://support.huaweicloud.com/price-maas/price-maas-0002.html)

单次网关请求最多接受 12 张静态图片，单边最长 4096 像素。GLM-5.4 接受 JPEG 和 PNG，单张最多 5 MB。选择仅文本模型时，含图请求使用列表中排在最前的图片模型，并按该模型的单价结算。切换模型应用到之后发出的调用。真实 MaaS 联调时记录几次完整创作的华为云实际成本、预留额与扣费额，再确定积分定价。

带图评审工具在自动模式下使用 `deepseek-v4.1-flash-1017` 时，会请求关闭思考，为评审正文留出输出空间。网关只在该模型的含图请求中转发精确的 `thinking={"type":"disabled"}`，其他思考参数不透传。输出上限、积分预留和结算方法不变。客户端和网关都要更新才能生效。

## 支付宝积分充值

### 取得网关网址

没有域名和服务器时，可以先用个人实名支付宝扫码查询签约状态。部署时可选支持 Python、持久化磁盘和固定公网 HTTPS 地址的云托管服务。在平台创建 Web 服务，工作目录选 `core`，安装命令填 `python -m pip install -r requirements.txt`。将 `RUOJING_CLOUD_DB` 指向挂载磁盘上的文件，填写上文的 MaaS 配置。启动命令如下，若平台指定了监听端口，将 `8082` 改为该端口。

```text
python -m uvicorn ruojing.cloud_model.gateway:from_env --factory --host 0.0.0.0 --port 8082
```

部署成功后，从平台控制台复制该服务的公网 HTTPS 地址，用于验证网关。若签约页面要求自有域名，可在域名注册商注册一个域名，并按云托管平台给出的 DNS 记录绑定子域名。使用自有服务器时，可用 A 记录指向服务器的公网 IP。中国内地部署按接入商要求办理备案。

为该主机名启用有效的 HTTPS 证书。自有服务器用 Caddy 或 Nginx 把 HTTPS 请求转发至 `127.0.0.1:8082`。从外网访问 `https://你的网关域名/health` 应返回 `{"ok":true}`。把这个 HTTPS 根地址分别填入网关的 `RUOJING_PUBLIC_URL` 和创作端的 `RUOJING_CLOUD_URL`，两个值都省略 `/health`。支付宝异步通知走网关的 `POST /recharge/notify`，反向代理需允许该路径接受公网表单请求。

### 设置积分包

若境首档充值 **0.10 元买 1 积分**，在项目的 [积分包配置](../core/cloud-model-packages.json) 中维护。每档填写唯一编号 `id`、到账积分 `points` 和人民币分价 `price_cents`，其中 `10` 表示人民币一角。在云托管平台把这个 JSON 文件的内容填到 `RUOJING_CLOUD_POINT_PACKAGES`，沙箱和正式环境可以使用同一组商品。在 `core` 目录用 PowerShell 启动沙箱时可直接读取此文件。

```powershell
$env:RUOJING_CLOUD_POINT_PACKAGES = Get-Content -Raw -Encoding UTF8 -LiteralPath '.\cloud-model-packages.json'
$env:RUOJING_PAY_MODE = 'sandbox'
$env:RUOJING_PUBLIC_URL = 'http://127.0.0.1:8082'
$env:RUOJING_SANDBOX_CONFIG = (Resolve-Path '..\.alipay-sandbox.json').Path
```

调整积分包时，可对照典型创作任务的华为云实际费用与若境积分明细。模型单价、输入输出占比和缓存命中率都会影响成本。购买的积分累计入账，每次模型调用的扣分单独按用量计算。[华为云模型计费](https://support.huaweicloud.com/price-maas/price-maas-0002.html)

### 个人商户开通与正式配置

1. 用准备收款的支付宝个人实名账号登录 **AI 网页应用收款** 的办理页。已通过 Skill 接入代码的用户，可选「通过页面引导接入」继续签约。按页面填写实际经营场景「若境云模型积分充值」。准备网站首页、展示积分和价格的商品页、展示支付宝付款方式的支付页截图。可申请的类目、补充资质、域名要求和审核结果以该账号的办理页面为准。[支付宝官方网页收款办理页](https://aipay.alipay.com/open-flow/products?product=web&accessMode=guided)
2. 按办理页创建或关联自己的正式网页应用。在支付宝密钥工具中为此应用生成 RSA2 密钥对，将**应用公钥**配置到开放平台，取得该应用对应的**支付宝公钥**用于验签。完成页面要求的签约、应用上线与能力绑定，记录正式 APPID 和收款账户 PID。[支付宝开放平台](https://open.alipay.com/)
3. 在网关服务进程内设置 `RUOJING_PAY_MODE=production`、真实的 `RUOJING_PUBLIC_URL`、`ALIPAY_APP_ID` 和 `ALIPAY_SELLER_ID`。将 `ALIPAY_PRIVATE_KEY_FILE`、`ALIPAY_PUBLIC_KEY_FILE` 分别指向服务器上的应用私钥和支付宝公钥文件。移除沙箱专用的 `RUOJING_SANDBOX_CONFIG`，沙箱和正式环境使用各自的 `RUOJING_CLOUD_DB`，避免测试积分计入正式余额。网关默认按自己的根地址生成通知 URL，如配置过 `ALIPAY_NOTIFY_URL`，请核对其指向本服务的充值通知路由。
4. 在同一服务环境执行 `python -m ruojing.cloud_model.manage check-payment` 查看模式、收银台网关和套餐，重启网关。登录若境后，打开「设置 → 大语言模型 → 若境云模型」，选择套餐并前往支付宝。沙箱可选收银台账号登录或 Android 沙箱支付宝扫码。正式开通后，由买家完成一笔小额充值，核对支付宝商家账单金额、若境订单号和钱包只入账一次。[网页收款接入指南](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/ai-web-app-payment-integration-guide.html)

填写「AI 付接入凭证」时，在积分充值记录复制该笔若境订单号，在网关运行 `python -m ruojing.cloud_model.manage show-recharge 若境订单号`。该命令显示当前商户账本最近一次验签确认的结果。选用正式环境中已到账的订单，在支付宝商家账单确认交易成功且未退款，将对应的「支付宝交易号」和实际收款的支付宝登录手机号或邮箱填入凭证表。

浏览器回到 `/recharge/return/{订单号}` 时，网关通过原支付浏览器的 Cookie 识别订单并查询到账结果。旧链接 `/recharge/return` 仍可访问。网关也会在后台补查待支付订单，重启后从账本继续。通知和查单共用同一个积分入账事务。

需要全额退款时，在网关服务器执行 `python -m ruojing.cloud_model.manage refund-recharge 订单号`。受理结果为 `pending` 时，使用 `python -m ruojing.cloud_model.manage refund-query 订单号` 查证，重复提交仍复用原退款单号。确认全额退款后账本扣回该笔积分。通过商家后台办理的部分退款需人工核对。
