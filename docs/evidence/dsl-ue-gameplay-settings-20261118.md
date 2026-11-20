# UE 玩法参数与蓝图读取验收（2026-11-18）

使用 [TuningDemo 源码](../../dsl/test-data/unreal-settings/main.rj) 和本机 UE 5.8.4（Win64 Development Editor），分别运行同一工程的默认配置和覆盖配置。两次 NullRHI 运行都完成启动、步进和退出。没有以渲染结果作为本项验收依据。

| 检查 | 观察结果 |
| --- | --- |
| 不覆盖 `Player.speed` | 两个实例各打印 `Runner speed=8 stride=16`，随后各自加速到 `9` |
| `DefaultGame.ini` 覆盖 `Rj_Player_speed=13.5` | 两个实例各打印 `Runner speed=13.5 stride=27`，随后各自加速到 `14.5` |
| 蓝图读值 | `RuoJing.GameplayDefaults.Blueprint` 创建临时蓝图，连接 `Get Class Defaults` 引脚，编译并实际调用函数，返回 `13.5`；1 项成功，0 错误、0 警告 |

本地原始记录在 `.validation/ue-tuning/`：`default/smoke.log`、`override/smoke.log`、`blueprint-report/index.json`。蓝图与配置探针不随用户的导出包分发。

## 复验

1. 在仓库根目录执行 `node dsl/src/cli.ts build dsl/test-data/unreal-settings --target unreal --out .validation/ue-tuning/project`。在 `core/` 下运行 `scripts/verify_dsl_unreal.py`，参数为 `--project ../.validation/ue-tuning/project --out ../.validation/ue-tuning/default --editor <本机 UnrealEditor-Cmd.exe>`，核对日志中的默认值。
2. 打开测试工程，在「编辑 → 项目设置 → 游戏 → RuoJing Gameplay」把 `Player.speed` 改为 `13.5`，或在测试工程 `Config/DefaultGame.ini` 的 `[/Script/TuningDemo.RjGameplaySettings]` 中加入 `Rj_Player_speed=13.5`。再次运行上一步的验证脚本，改用 `--out ../.validation/ue-tuning/override`；只改配置时可加 `--skip-build`。
3. 仅在测试工程中，将 [BlueprintProbe.cpp](../../dsl/test-data/unreal-settings/BlueprintProbe.cpp) 放入 `Source/TuningDemo/`，并在 `TuningDemo.Build.cs` 构造函数中加入 `if (Target.bBuildEditor) PrivateDependencyModuleNames.AddRange(new[] { "BlueprintGraph", "UnrealEd" });`。重新编译测试工程的 Editor 目标。
4. 在 UE 的「Session Frontend → Automation」运行 `RuoJing.GameplayDefaults.Blueprint`；或在仓库根目录使用以下 PowerShell 命令（`UE_EDITOR` 指向本机 `UnrealEditor-Cmd.exe`）：

```powershell
$project = (Resolve-Path '.validation/ue-tuning/project/TuningDemo.uproject').Path
$report = Join-Path (Resolve-Path '.validation/ue-tuning').Path 'blueprint-report'
& $env:UE_EDITOR $project /Engine/Maps/Entry -unattended -nullrhi -nosound -nosplash -nop4 '-ExecCmds=Automation RunTests RuoJing.GameplayDefaults.Blueprint' '-TestExit=Automation Test Queue Empty' "-ReportExportPath=$report"
```

不需要 UE 的生成、映射、命名与配置保留测试：在 `dsl/` 下执行 `node --test tests/unreal-settings.test.ts`。
