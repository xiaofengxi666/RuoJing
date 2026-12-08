# 若境云模型与积分

若境创作端通过独立网关使用 ModelArts MaaS。默认模型为 `deepseek-v4.1-flash-1017`。创作端连接网关后，用户在首次创作或「设置 → 大语言模型 → 若境云模型」登录，可在工作台顶部或模型设置中切换已开通的云模型。模型菜单显示图片能力与积分单价，设置页可查看余额、预留积分和近期账单。打开项目中的创作任务，展开「若境云模型扣费」可查看每次调用使用的模型与积分。[华为云对话接口](https://support.huaweicloud.com/model-call-maas/model-call-019.html)

## 启动网关

在华为云开通模型的在线推理服务。将 MaaS Key 和支付宝凭据设置为网关进程的环境变量。运行网关的机器安装 `core` 的 Python 依赖，在 `core` 目录执行下面的命令。对外使用 HTTPS，反向代理应允许 12 MiB 的请求体、关闭 SSE 响应缓冲，读取超时应覆盖网关最长 270 秒的模型请求。[华为云开通指南](https://support.huaweicloud.com/qs-maas/qs-maas-0001.html)

| 环境变量 | 用途 |
| --- | --- |
| `RUOJING_CLOUD_DB` | 持久化 SQLite 文件的绝对路径，存储账号、订单和积分账本 |
| `RUOJING_MAAS_API_KEY` | MaaS API Key |
| `RUOJING_MAAS_MODELS` | 多模型 JSON 列表，填写已在华为云开通且已确定积分单价的模型 |
| `RUOJING_MAAS_MODEL` | 默认模型，须在列表中。省略时优先选 DeepSeek，其次选列表首项 |
| `RUOJING_MAAS_MAX_OUTPUT_TOKENS` | 默认单次输出上限，默认 8192。列表内可用 `max_output_tokens` 单独设置 |
| `RUOJING_MAAS_INPUT_POINTS_PER_1K` | 单模型配置的普通输入单价。每千 Token 计价，使用整数 |
| `RUOJING_MAAS_CACHED_POINTS_PER_1K` | 单模型配置的缓存命中单价。每千 Token 计价，可设为 0 |
| `RUOJING_MAAS_OUTPUT_POINTS_PER_1K` | 单模型配置的输出单价。每千 Token 计价，使用整数 |
| `RUOJING_MAAS_RUN_LIMIT_POINTS` | 每个完整创作任务的积分上限，同一任务内所有模型的调用合计 |

在西南-贵阳一开通所需的预置服务并设置 `RUOJING_MAAS_MODELS`。下方八款模型均支持流式工具调用，DeepSeek V4.1 Flash 和 GLM-5.4 也接受图片输入。示例单价用于本地联调，部署时填写运营方确定的单价。留空 `RUOJING_MAAS_MODELS` 会沿用单模型环境变量。[华为云 V2 支持模型](https://support.huaweicloud.com/model-call-maas/model-call-019.html)

```powershell
$env:RUOJING_MAAS_MODELS = @'
[
  {"model":"deepseek-v4.1-flash-1017","input_points_per_1k":10,"cached_points_per_1k":2,"output_points_per_1k":20},
  {"model":"glm-5.4","input_points_per_1k":28,"cached_points_per_1k":6,"output_points_per_1k":52},
  {"model":"glm-5.3","input_points_per_1k":20,"cached_points_per_1k":4,"output_points_per_1k":40},
  {"model":"glm-5.2","input_points_per_1k":16,"cached_points_per_1k":4,"output_points_per_1k":32},
  {"model":"glm-5.2-arkts-spark","input_points_per_1k":16,"cached_points_per_1k":4,"output_points_per_1k":32},
  {"model":"openpangu-2.1-pro","input_points_per_1k":18,"cached_points_per_1k":4,"output_points_per_1k":36},
  {"model":"openpangu-2.0-pro","input_points_per_1k":14,"cached_points_per_1k":4,"output_points_per_1k":28},
  {"model":"openpangu-2.0-flash","input_points_per_1k":8,"cached_points_per_1k":2,"output_points_per_1k":16}
]
'@
```

```powershell
python -m uvicorn ruojing.cloud_model.gateway:from_env --factory --host 127.0.0.1 --port 8082
```

用同一个 `RUOJING_CLOUD_DB` 创建试用账号并发放积分。命令会交互读取密码。同一入账编号可重试，重复执行只入账一次。这里的 1000 是试用发放量。

```powershell
python -m ruojing.cloud_model.manage create-account trial001
python -m ruojing.cloud_model.manage grant trial001 1000 trial-001
```

备份账本时使用 SQLite 备份工具或 API。单独复制正在写入的 `.sqlite3` 文件可能遗漏 WAL 中的提交。

## 启用创作端入口

给运行若境 Core 的环境设置 `RUOJING_CLOUD_URL`。本机联调可填 `http://127.0.0.1:8082`，分发时填网关的 HTTPS 地址。用同一个公开地址作为桌面打包环境变量，再执行 `npm --prefix desktop run dist`，安装后的用户可直接看到登录入口。为文本、图片与工具调用准备的集成测试使用模拟的 MaaS 响应。[桌面打包说明](development.md#打包桌面应用)

## 结算与查单

每轮发起前按输入上界和最大输出预留积分。普通输入按总输入减去缓存命中量计价，三项合计向上取整。余额无法覆盖预留时，原生创作任务在检查点暂停，余额补足后可以继续。实际结算以 MaaS 回传的 Token 为准，每轮最多扣对应的预留积分。网关会在接收端断开后继续读取用量。未取得用量的请求释放预留，网关异常退出的预留到期后由下次读取账本或新请求释放。[华为云文本模型计费](https://support.huaweicloud.com/price-maas/price-maas-0002.html)

单次网关请求最多接受 12 张静态图片，单边最长 4096 像素。GLM-5.4 接受 JPEG 和 PNG，单张最多 5 MB。选择仅文本模型时，含图请求使用列表中排在最前的图片模型，并按该模型的单价结算。切换模型应用到之后发出的调用。真实 MaaS 联调时记录几次完整创作的华为云实际成本、预留额与扣费额，再确定积分定价。

## 支付宝积分充值

将 `RUOJING_CLOUD_POINT_PACKAGES` 设为 JSON 商品列表即可启用充值入口，例如 `[{"id":"trial-pack","points":1000,"price_cents":100}]`。其中 `price_cents` 以人民币分为单位。这个金额用于沙箱联调示例。按现有 Vibe Pay 方式设置 `RUOJING_PAY_MODE`、`RUOJING_PUBLIC_URL` 及对应的支付宝配置。回调路径为 `/recharge/notify`，浏览器回到 `/recharge/return`。同一机器部署游戏商店时，为云模型网关单独设置回调环境变量。[现有支付宝凭据配置](../core/ruojing/payments/DEPLOY.md)

领取试用账号后，在积分设置选择套餐并前往支付宝。沙箱买家可在收银台登录，也可使用 Android 沙箱支付宝扫码。完成付款后回到若境点「刷新订单」。到账只依据验签通过的通知或服务端查单。订单与积分在同一数据库事务提交，重复到达的通知只入账一次。支付宝报告全额关闭时冲回该笔充值积分，部分退款需运营方核对。[支付宝 Vibe Pay 网页收款](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/ai-web-app-payment-integration-guide.html)
