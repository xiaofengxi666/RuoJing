# Unreal Engine 5 C++ 工程规范（{dimension}）

脚手架：`<Name>.uproject`、`Source/<Name>/`（模块、`A<Name>GameMode`）、`Source/<Name>.Target.cs`、`Config/DefaultEngine.ini`（默认 GameMode）。

- 只写 C++ 与 ini；蓝图和 .umap/.uasset 为二进制，不能由文本生成。关卡内容在 `GameMode::BeginPlay` 或自定义 Actor 中通过 `GetWorld()->SpawnActor<...>()` 生成。
- 反射宏：`UCLASS()`、`GENERATED_BODY()`、`UPROPERTY(EditAnywhere)`、`UFUNCTION()`；头文件最后一个 include 必须是 `xxx.generated.h`。
- 新增模块依赖要写进 `<Name>.Build.cs` 的 `PublicDependencyModuleNames`。
- 基础网格可用 `/Engine/BasicShapes/Cube.Cube`：`ConstructorHelpers::FObjectFinder<UStaticMesh>`（只能在构造函数中使用）。
- 输入优先使用 Enhanced Input；简单原型可在 `SetupPlayerInputComponent` 里 `BindKey`。
- 用 `engine_validate`（UBT 编译 Editor 目标）检查编译错误。
