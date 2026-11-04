# 3D 模型交付校验报告

工程级尺寸、材质、碰撞代理、动画要求和实际 Web 引用见[模型资产交付契约](asset-delivery-contracts.md)。本页的结构报告与该契约互补；结构报告本身不代表工程级交付通过。

Blender 实时导出也会保存下述结构检查报告。模型导入后的源文件/副本关系、版本失效与动作前置检查见 [建模与游戏制作动作契约](creation-actions.md)。

参数化建模和生成式 3D 会在项目资产目录中，随 GLB 保存 `<模型文件名>_validation.json`。工具结果提供 `validation_report_url`，资产元数据提供报告路径、地址和已记录错误数。读取报告沿用项目文件鉴权。

## Schema 2

新生成报告使用 `schema: 2`；已有 schema 1 报告不会被改写。Schema 1 的布尔检查值和固定外部资源数不能当作 schema 2 的检测证据。

每项检查使用 `checks.<名称>.status`：

| 状态 | 含义 |
| --- | --- |
| `passed` | 该项已执行，并满足该项的检查范围。 |
| `failed` | 已发现该项错误，或检查操作失败。 |
| `not_run` | 未执行，例如未配置 Blender，或前置检查失败。 |
| `unknown` | 信息不足，无法确认，例如未验证扩展或未返回统计数据。 |

- `geometry`：参数化几何报告含硬性问题时为 `failed`，不能因为已执行检查就记为通过。
- `inspect`：生成式模型的 Blender 检查；未安装 Blender 为 `not_run`，执行异常为 `failed`，没有统计结果为 `unknown`。
- `preview`：是否生成预览文件，不代表外观质量合格。预览失败不丢弃已经生成的模型。
- `glb_container`：检查 GLB 标识、版本、文件与块长度、JSON 块及基础 asset 元数据。不是完整的 glTF schema、网格或纹理内容验证。
- `external_assets`：检查标准 `buffers[*].uri` 和 `images[*].uri`。存在外部引用时为 `failed`，表示不能确认单文件交付完整；不读取本地引用、不下载远端资源，也不判断引用目标是否实际可用。

`errors: []` 只表示没有已记录错误，不能单独推导全部检查通过；应逐项查看 `checks` 和 `warnings`。最终外观仍需 `review_model`。

## 外部依赖与复现

- `external_assets` 是检测到的不同外部 URI 字符串数；内嵌 BIN 和 `data:` URI 不计入。`external_asset_uris` 列出检测到的引用。
- 文件无法读取、容器损坏、依赖字段无效时，依赖数为 `null`，不会填零。报告保存错误原因。
- 当前未实现扩展专用依赖扫描。存在声明或实际使用的扩展时，`external_assets: null`，并记录 `unverified_extensions`；标准字段中已发现的引用仍列出并计入 `detected_count`，不能因扩展未知而隐藏已知问题。
- `asset_sha256` 绑定实际读取的 GLB 字节。文件无法读取时为空；文件后续修改后，旧报告不再证明新文件。
- 两条生成链路当前都没有可注入的随机种子，所以 `seed: null`。参数化报告为 `seed_status: not_applicable`，生成式报告为 `not_exposed`，不会补写示例种子。
- 参数化的 `deterministic_spec` 表示按相同 ModelSpec 和 Blender 版本重建；保存 `spec_sha256`、实际 Blender 版本和结构统计。不保证 GLB 或渲染结果逐字节一致。生成式服务不承诺可复现。

## 运行记录入口

任务卡上的「运行记录」打开该次运行的只读回放，可查看已保存的对话、工具参数和输出，也可以点击回放中的任务卡筛选动态。入口打开整次运行，暂不自动定位到点击的任务。

回放不能重新执行建模、恢复文件或代表当前模型状态；保存范围与播放方式见 [运行回放](run-replay.md)。

本轮回归、真实浏览器验收和本地重建记录见 [交付验收证据](evidence/model-delivery-validation.md)。
