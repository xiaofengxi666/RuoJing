# DSL 生成代码可读性验收（2026-11-17）

四个后端的事件函数使用 `Player_OnUpdate`、`Player_OnCollide_Coin`、`Player_OnInput_jump` 等名称；重复事件和转写后的名称冲突会分配独立名称。原生 `extern fn` 接口保持兼容。

生成代码标注原始文件、行、列，并在插入注释后重新计算 Source Map。UE 补齐嵌套语句、用户函数、按钮和胜负条件的映射；数据块也映射到对应声明。后端同时识别逻辑与数据文件的 MSVC 行列格式，无法映射的位置保留原文。

UE 的 `RjGame.cpp` 保存玩法，`RjGameData.cpp` 保存初始化数据，`RjGameLogic.h` 提供共用声明；已简化当前实体指针和数值字面量的冗余包装。各目标均附带 `README.md`，导出 ZIP 包含交接说明。

## 验证结果

| 检查 | 结果 |
| --- | --- |
| DSL TypeScript 类型检查与编译器打包 | 通过 |
| DSL 完整测试，设置 GODOT 并启用真实引擎用例 | 105 通过，0 跳过 |
| 后端 DSL 映射、导出与 HTTP 工作流测试 | 47 通过，1 个可选 Godot 导出用例跳过 |
| Godot 4.7.2 轨迹与 Web 对比 | 2D、3D、边界语义、层级、动画共五例，各 500 帧一致 |
| UE 5.8 Development Editor 构建 | 金币示例与原生扩展示例均成功编译、链接 |
| 原生扩展的重新生成与改动保护 | 四个平台均验证原始扩展修改可更新导出副本，新增手写文件保留；手改导出副本仍报 RJD4002 |

编译器测试在 `dsl/` 执行 `node --test tests/*.test.ts`，GODOT 指向本机 Godot 4.7.2 console 可执行文件。后端测试在 `core/` 执行：

```powershell
python -m pytest tests/test_dsl_sourcemap.py tests/test_dsl_engine.py tests/test_dsl_workflow.py -q --basetemp E:\2\RuoJing-main\.pdr2 -p no:cacheprovider
```

UE 使用本机 `E:\UE\UE5.8\UE_5.8\Engine\Build\BatchFiles\Build.bat` 编译 `RuoJingGameEditor` 和 `NativeExtensionEditor`。示例工程及原始日志位于仓库的 `.tmp-dsl-readable/`；编译器回归日志为 `compiler-tests.log`，UE 日志为 `ue-build.log`、`ue-native-build.log`。

## 交付入口与范围

- [原生扩展示例](../../dsl/examples/native-extension/README.md)：同一份 DSL、一个自定义函数及四个平台的手写扩展。
- [使用说明](../dsl.md#生成代码阅读与原生扩展)：生成文件结构、来源注释、扩展与独立接手流程。

本次保留统一运行时、动态属性和跨引擎运算语义。UE 属性尚未自动暴露为 UPROPERTY / Blueprint。本次没有执行 Creator 构建，Cocos 验证覆盖代码生成、来源映射、扩展重建和源码打包；UE 验证为编译与链接，未把它等同于玩法或画面验收。
