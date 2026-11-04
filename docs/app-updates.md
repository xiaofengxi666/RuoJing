# 桌面应用更新

左侧导航的「更新」页面提供当前版本、新版本、发布时间、更新说明，以及「检查更新 → 下载更新 → 安装并重启」。这一功能需要包含更新模块的 Tauri 桌面安装版；既有的旧安装包需要手动升级一次，浏览器版不能安装桌面更新。

检查和下载只在点击按钮后进行。下载经 Tauri 官方更新插件校验签名，成功后才能安装。安装前确认会提醒保存编辑内容、结束任务；安装时停止桌面壳启动的 Core 和 Blender 通道后端，更新整个安装目录（包括 Web、Core 和内置运行时），由 NSIS 重启若境。用户项目、设置和 API 配置仍保留在 `%APPDATA%\若境`。

下载在桌面进程中执行，切换页面后继续；本次下载保存在内存中，退出程序后需重新下载，不支持断点续传。开发构建可以检查和下载，但不允许覆盖安装。Release 元数据和更新清单每次请求超时为 30 秒，下载超时为 30 分钟；网络、清单或签名错误显示为失败，可重试，不会被当成「已是最新版」。Tauri 按语义化版本比较，仅接受更高版本；同版本重建不会触发升级。

## 默认发布渠道：AtomGit

默认使用 [xiaofengxi/RuoJing 的 Release 页面](https://atomgit.com/xiaofengxi/RuoJing/releases)，地址集中维护在 `desktop/update-channel.json`。客户端将发布页解析为官方 `https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing/releases/latest`，从最新 Release 的 `assets` 中查找名为 **`latest.json`** 的附件，再按 Tauri 标准清单检查和下载签名安装包。

当前仓库尚未公开，匿名 API 访问返回 403。开发期间保留此默认配置即可，客户端会显示访问失败，不会误判为最新版本。后续公开仓库后，需要同时满足：

1. 最新 Release、`latest.json` 及安装包附件可免登录读取。
2. Release 附带签名安装包、对应的 `.exe.sig` 和 `latest.json`；清单指向同一版本的安装包。
3. 客户端内置对应签名公钥，新版本号高于已安装版本；旧客户端需要先手动安装一次支持在线更新的版本。

更新页面的「打开发行页面」可随时打开上述仓库。若公开后平台仍限制匿名 API，可继续在 AtomGit 发布安装包，将更新地址改为可公开访问的 HTTPS `latest.json` 直链。无需向用户分发个人访问令牌。

## 首次启用

当前已经预设 AtomGit 发布源，但还没有发布签名公钥，因此未配置公钥的 `npm run dist` 构建会显示尚未启用在线更新。AtomGit 发布页及上述官方 API 由内置适配器处理；其他更新源仍需提供标准 Tauri HTTPS JSON 清单。

1. 为若境生成并安全保存一对 Tauri 签名密钥。私钥保存在仓库之外，备份并长期复用；只将公钥编入客户端。
2. 在 AtomGit 创建 Release，后续公开时让元数据和附件可免登录访问；每次发布使用固定版本标签和安装包地址。
3. 首次向用户分发的安装包和后续更新包都应使用同一公钥构建；首次安装的客户端就需要知道此公钥。

在 `desktop/` 下生成密钥（只在首次执行；不要覆盖现有发布密钥）：

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.tauri" | Out-Null
npx tauri signer generate -w "$env:USERPROFILE\.tauri\ruojing.key"
```

按 CLI 提示设置密钥密码。发布构建前配置以下变量；更新地址可省略，默认就是当前 AtomGit 仓库：

```powershell
$env:RUOJING_UPDATE_ENDPOINT = 'https://atomgit.com/xiaofengxi/RuoJing/releases'
$env:RUOJING_UPDATE_PUBLIC_KEY = (Get-Content "$env:USERPROFILE\.tauri\ruojing.key.pub" -Raw).Trim()
$env:TAURI_SIGNING_PRIVATE_KEY = "$env:USERPROFILE\.tauri\ruojing.key"
# 通过本机凭据管理或 CI secret 注入 TAURI_SIGNING_PRIVATE_KEY_PASSWORD，不写进源码或日志。
npm run dist:update
```

`RUOJING_UPDATE_ENDPOINT` 和 `RUOJING_UPDATE_PUBLIC_KEY` 是编译时配置，修改后必须重新构建桌面壳。私钥仅由 Tauri 打包签名命令读取，不编入应用。`dist:update` 沿用完整资源暂存、构建和 Core 冒烟流程，在 Tauri 构建前检查必要配置，将公钥和地址写入被 Git 忽略的 `.stage/updater-config.json`，用此合并配置启用 `createUpdaterArtifacts`，生成安装包及相邻的 `.exe.sig` 文件。合并配置不含私钥或密码。

用户可在更新页面更改清单地址，或恢复构建时的默认值；覆盖设置保存在 `%APPDATA%\若境\update-source.json`。保存更新源会清除旧的检查结果和下载包，运行中的更新操作不允许换源。页面不提供更改签名公钥的入口。

## 发布新版本

先按 [桌面打包说明](development.md#打包桌面应用) 同步各包版本，然后运行 `npm run dist:update`。为本次发布单独准备 UTF-8 更新说明，例如 `release-notes.txt`。

在 `desktop/` 下生成 Tauri 标准清单，默认使用当前包版本对应的 AtomGit `v<版本>` 标签附件地址：

```powershell
npm run update:manifest -- --notes release-notes.txt
```

默认读取当前包版本及 `src-tauri/target/release/bundle/nsis/若境_<版本>_x64-setup.exe` 与对应 `.sig`，在同目录写入 `latest.json`。默认下载地址遵循官方附件 API：`https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing/releases/v<版本>/attach_files/<编码后的安装包名>/download`。发布时须使用同名附件；标签不带 `v` 或另有命名时，用 `--tag <实际标签>` 指定，也可以用 `--url <实际 HTTPS 下载地址>` 覆盖。

可用 `--installer`、`--output`、`--pub-date` 指定路径与发布时间。命令检查文件、版本和下载文件名的一致性；它不执行安装，也不上传文件或独立验证密码学签名。

清单包含 `version`、`notes`、RFC 3339 `pub_date` 和 `platforms.windows-x86_64` 下的 `url`、`signature`。先上传安装包及签名，再将 `latest.json` 作为同一个 Release 的附件发布。后续公开时核对免登录下载；不要只上传 EXE，也不要将最新 Release 的更新清单遗漏。

协议参考：[获取最新 Release](https://docs.atomgit.com/docs/apis/get-api-v-5-repos-owner-repo-releases-latest) · [下载 Release 附件](https://docs.atomgit.com/docs/apis/get-api-v-5-repos-owner-repo-releases-attach-files-file-name-download)。

## 验证

```powershell
npm --prefix web run build
npm --prefix web test
npm --prefix desktop run test:updates
cargo test --manifest-path desktop/src-tauri/Cargo.toml --lib update
```

上线前还需用自己的签名和 HTTPS 更新源，在隔离的 Windows 环境中完成一次旧版本到新版本的安装升级，核对重启后的版本、Core 健康状态和数据保留。单元测试、合成界面状态或编译成功不能替代真实跨版本升级验证。本次源码接入没有生成生产密钥、部署更新源或公开发布安装包。
