# 模型资产交付验证（2026-11-03）

对应实现：[模型资产交付契约](../asset-delivery-contracts.md)。本轮使用隔离测试工程，没有调用模型、生成服务或付费 API，也没有修改用户正在制作的 Blender 场景。

## 真实 Blender → GLB → Web

最终命令，在 `core/` 执行：

```text
python scripts/verify_model_delivery.py --output ../.validation/model-delivery-20261103-final-v2 --blender D:/Blender5/blender.exe
```

结果为 `ok: true`。完整本机记录位于 [result.json](../../.validation/model-delivery-20261103-final-v2/result.json)，可随仓库保存的摘要为 [asset-delivery-results.json](asset-delivery-results.json)。

实际 Blender 版本为 **5.2.0 LTS**。脚本通过真实 Blender 后台创建并导出测试模型，然后通过若境工具导入工程。`check_model_delivery` 在另一个隔离 Blender 后台进程中重新读取导入字节，实测：

| 项目 | 实际值 |
| --- | --- |
| glTF 世界轴尺寸 X/Y/Z | 2 / 1 / 3 米 |
| 最低点 Y | 0 米 |
| 三角形 | 24（主体 12，碰撞代理 12） |
| 已使用材质 | `wood`，共 1 个 |
| 正面标记 | `Front`，位置 `[0, 0, 2]`，与 +Z 一致 |
| 碰撞代理 | `Collider`，12 个三角形 |
| 动画剪辑 | `Open`，导入动作时长 1 秒 |

真实浏览器验证使用工程本地 three.js r180 与 `loadModel`，对实际响应字节计算 SHA-256。正常场景中网格进入场景树并发生默认渲染目标的绘制回调，交付检查通过；鼠标点击旋转按钮，`turns` 从 0 变为 1。

随后修改测试工程：模型加载完成后、绘制前从场景移除。浏览器仍能完成加载与按钮操作，但模型交付检查为 `failed`，本次试玩 `ok: false`。恢复正常接线、重新测量并试玩后为 `passed`。再把要求宽度从 2 改成 1，测量准确报告 `actual: [2,1,3]`、`expected: [1,1,3]`、`tolerance: 0.005`，尺寸项失败。恢复清单后最终交付状态为 `passed`。

![真实浏览器中的隔离模型测试](asset-delivery-web.png)

截图只用于确认真实测试画面，不作为资产美术质量通过结论。脚本没有运行物理碰撞行为，也没有验证动画播放和变形质量。

## 回归

以下批次存在重叠，不相加统计：

| 范围 | 结果 |
| --- | --- |
| 模型交付、动作契约、结构校验、工具快照、Agent、验收、权限及路由 | 135 passed |
| 真实浏览器既有测试及一次来源导入复查 | 33 passed |
| 补齐单场景、游离节点、零厚度和清单缺失边界后的模型专项 | 63 passed |

对应命令：

```text
python -m pytest tests/test_asset_delivery.py tests/test_creation_actions.py tests/test_model_validation.py tests/test_runtime_snapshots.py tests/test_agent.py tests/test_acceptance.py tests/test_composer_permissions.py tests/test_auto_routing.py tests/test_model_routing.py -q -p no:cacheprovider --basetemp=.validation-model-delivery-final
python -m pytest tests/test_playtesting.py "tests/test_scene_observer.py::test_gui_change_is_seen_before_reusing_an_export[change0]" -q -p no:cacheprovider --basetemp=.validation-model-delivery-browser-a
python -m pytest tests/test_asset_delivery.py tests/test_creation_actions.py tests/test_model_validation.py -q -p no:cacheprovider --basetemp=.validation-model-delivery-boundaries
```

单元测试中的 worker 测量值与运行样本明确标记为合成夹具，不能作为真实浏览器或 Blender 的证明。真实链路证据单独由上述集成脚本产生。Python 编译、JavaScript 语法及差异空白检查通过。

首轮沙箱执行出现 Windows 测试账户 1909 错误与浏览器 CDP 连接中断，相关批次没有记为通过；改用可正常启动进程的本机环境后重跑。另一次来源回归发生导入回执写入失败，单项复查通过，没有放宽断言或修改既有导入保护。

## 边界

- 测量支持单场景、无游离节点的 GLB；多场景和未验证扩展保持未确认。
- 尺寸来自导入第 0 帧，不代表整个动画包络；单位与轴是 glTF 坐标约定。
- 正面标记、材质、碰撞代理和动画剪辑的检查范围均为文档所述结构事实。
- 运行钩子属于合作式观测，不能对抗游戏代码篡改；绘制提交不证明像素可见或外观合格。
- 新增证据绑定当前工程版本，清单、源码、模型或来源状态改变后需重验；已有报告但清单丢失时不会退回免检旧工程。
- 本轮交付为代码、工具与文档，不含工作台新界面或可恢复制作任务图。
