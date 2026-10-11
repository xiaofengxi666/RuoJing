# 若境独立游戏商店 · Vibe Pay

此包是当前 Web 游戏与商品配置的快照，可独立部署；不依赖若境创作后台。每位创作者使用自己的支付宝应用和收款账户，款项直接进入该账户。使用 Vibe Pay 基础网页收款接口，自建订单与购买权益；没有接入 NowPay 平台分账。

## 本地验证（不扣费）

安装 Python 3.11+，解压后在本目录执行：

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
$env:RUOJING_PAY_MODE='demo'
.venv/Scripts/python -m uvicorn payments.public_app:from_env --factory --host 127.0.0.1 --port 8080
```

Linux/macOS 使用 `.venv/bin/python`，通过 `RUOJING_PAY_MODE=demo .venv/bin/python -m uvicorn ...` 设置环境。打开 `http://127.0.0.1:8080`，依次创建订单、保存恢复码、模拟付款、进入游戏。再用无痕浏览器输入恢复码。演示完成接口只接受本机请求，页面明确标注不扣费。演示数据库不会授予沙箱或正式购买权益。

## 沙箱 / 正式部署

1. 按[支付宝官方 Vibe Pay 指南](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/ai-web-app-payment-integration-guide.html)开通网页支付，获取对应环境的应用 ID、收款账户 PID、应用私钥、支付宝公钥（不是应用公钥）。仅支持公钥 RSA2 模式；证书模式需要另行适配。
2. 将 `.env.example` 复制为 `.env` 并填入服务器配置。私钥、公钥使用 PEM 格式。`RUOJING_PUBLIC_URL` 必须是此商店的独立 HTTPS 根域名。`sandbox` 测试通过后改为 `production`，同时更换正式凭证。不要混用环境。
3. 启动：`python -m uvicorn payments.public_app:from_env --factory --env-file .env --host 127.0.0.1 --port 8080 --no-proxy-headers`。通过 HTTPS 反向代理把整个域名转发到该服务；不要配置公开的 `game/`、`data/`、`.env` 或包目录静态映射。按实际支付渠道需要可配置收银台域名 / 回跳域名。
4. 让公网能 POST `/api/pay/notify`；它验签并校验应用、收款人、金额和订单后才发放权益。回跳地址 `/?payment_return=1` 本身不代表支付成功。查单验签也可以补发权益。
5. 持久化并备份 `RUOJING_ORDERS_DIR`，订单、会话与恢复码哈希保存在 SQLite。升级包时保留 `product.json` 中的 `id`、支付宝账户和数据库目录，停止服务后替换文件再启动。更改环境、应用、收款账户或商品 ID 会使用独立数据库。

使用一个服务进程；多实例部署需共享订单库与集中限流。当前应用内限流仅是基本保护，公网入口应配置按来源 IP 的限流（尤其恢复接口）。反向代理下应用可能看到同一个来源 IP，可在代理层实施更精细规则。生产环境必须保持 `production`，不要将演示模式置于代理后公开。

## 游戏与售后

- `game/full/index.html` 是完整游戏入口，所有文件均需已付款的服务端会话才能访问。游戏资源使用相对路径（例如 `./assets/hero.png`），不使用根路径 `/assets/...`。导出后请在商店中复测音频、图片和关卡。
- 若原项目有 `game/trial/index.html`，会导出到 `game/trial/` 供匿名试玩。试玩所需文件全部放在 trial 内，且不包含付费关卡或完整资源。不要通过复制完整游戏再加前端遮罩来做试玩。
- 导出只包括允许的 Web 资源类型，跳过隐藏文件、密钥扩展名、构建缓存、已知私有配置和链接目录。发布前仍需确认游戏脚本、JSON、资源及远程 URL 中没有密钥或未授权内容。
- 玩家持有恢复码即可在其他浏览器访问。重新生成会使旧码失效；恢复码不是实名账号，分享它相当于分享购买。遗失恢复码及原浏览器数据时，请联系商品页面的售后渠道，当前没有仅凭订单号自助恢复。
- 未付款重复点击会复用已有订单及其原价；已支付不会重新下单。收银台过期后先查询，支付宝确认关闭后方可新建订单。网络失败时不要反复付款。
- 全额退款或关闭通知 `TRADE_CLOSED` 撤销权益，迟到的成功通知不会重新解锁。退款由创作者在支付宝商家后台处理；本包不提供退款发起界面、订阅、平台分账或商户财务后台。部分退款继续保留完整游戏权益。
- Web 游戏付费访问无法阻止已购买玩家保存已下载资源。商品文案中的永久解锁指购买权益无到期时间，实际游玩依赖创作者持续提供游戏服务。

## 验收清单

本地演示不等于支付宝联调成功。开通后请用真实沙箱网关检查：付款完成→异步通知→解锁、通知丢失→查单补发、支付取消、订单关闭、金额不符、全额退款撤权、进程重启、跨浏览器恢复，再用正式小额订单验证。支付状态只接受验签结果，不能通过回跳参数或浏览器标记修改。

官方参考：[page.pay](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/alipay-trade-page-pay.md)、[查单](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/alipay-trade-query.md)、[通知验签](https://aipay.alipay.com/docs/vibe-pay/ai-web-app-payment-qianyi/api-list/async-notify-verify.md)。
