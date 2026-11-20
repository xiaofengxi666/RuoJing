# 原生扩展示例

运行游戏后，按 action 键（默认 E）增加得分并调用目标平台的手写 reportScore。
main.rj 负责玩法，native/<target>/ 负责原生功能；修改这些原始文件，再编译即可。

在仓库根目录使用 PowerShell：

```powershell
node dsl/src/cli.ts build dsl/examples/native-extension --target web
node dsl/src/cli.ts build dsl/examples/native-extension --target godot
node dsl/src/cli.ts build dsl/examples/native-extension --target cocos
node dsl/src/cli.ts build dsl/examples/native-extension --target unreal
```

需要支持直接运行 TypeScript 的 Node 22.18+；也可先在 dsl/ 执行 npm run build，
将命令入口换成 dsl/dist/rjc.mjs。输出位于本示例目录的 export/<target>/。

Web/Cocos 导出同名函数；Godot 使用同名 static func；UE 使用
RJValue n_reportScore(ARjRuntime* R, const TArray<RJValue>& Args)，返回 RJNull() 表示无返回值。
UE 示例的相对 include 对应导出后的目录结构，不用于直接编译原始 native/ 目录。

重新编译会更新扩展的导出副本，并保留原始 native/ 文件和导出工程中新增的手写文件。
请在原始 native/ 中改扩展；直接修改导出副本会触发 RJD4002 改动保护。
独立交接给引擎开发者时，可复制整个导出工程继续维护；DSL 不会反向同步引擎侧修改。
